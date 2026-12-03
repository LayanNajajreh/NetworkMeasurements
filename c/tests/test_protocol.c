/* test_protocol.c - encode/decode round trip and rejection of bad packets. */
#include <stdio.h>
#include <string.h>

#include "../common/protocol.h"

static int failures = 0;
#define CHECK(cond) do { if (!(cond)) { printf("FAIL %s:%d  %s\n", __FILE__, __LINE__, #cond); failures++; } } while (0)

int main(void)
{
    uint8_t buf[NM_MAX_PACKET];
    nm_header h;

    /* Example from the blueprint: DATA, test 17, seq 42, ts 100000000 us, 512 bytes */
    CHECK(nm_build(buf, NM_DATA, 17, 42, 100000000ULL, 512) == 512);
    const uint8_t expect[24] = { 0x4E, 0x4D, 0x01, 0x03, 0, 0, 0, 0x11, 0, 0, 0, 0x2A,
                                 0, 0, 0, 0, 0x05, 0xF5, 0xE1, 0x00, 0x01, 0xE8, 0, 0 };
    CHECK(memcmp(buf, expect, sizeof expect) == 0);

    CHECK(nm_decode_header(buf, 512, &h) == NM_OK);
    CHECK(h.type == NM_DATA && h.test_id == 17 && h.seq == 42);
    CHECK(h.send_ts_us == 100000000ULL && h.payload_len == 488);

    /* Reply bit is accepted and preserved */
    buf[3] |= NM_REPLY_BIT;
    CHECK(nm_decode_header(buf, 512, &h) == NM_OK && h.type == 0x83);

    /* Full 64-bit timestamp survives */
    nm_build(buf, NM_PROBE, 0xFFFFFFFFu, 0xFFFFFFFFu, 0x0123456789ABCDEFULL, NM_HEADER_LEN);
    CHECK(nm_decode_header(buf, NM_HEADER_LEN, &h) == NM_OK);
    CHECK(h.send_ts_us == 0x0123456789ABCDEFULL && h.test_id == 0xFFFFFFFFu);

    /* Rejections */
    nm_build(buf, NM_DATA, 1, 1, 1, 100);
    CHECK(nm_decode_header(buf, 23, &h) == NM_ERR_SHORT);
    CHECK(nm_decode_header(buf, 99, &h) == NM_ERR_LENGTH);   /* payload_len says 76 */
    buf[0] = 0x00;
    CHECK(nm_decode_header(buf, 100, &h) == NM_ERR_MAGIC);
    nm_build(buf, NM_DATA, 1, 1, 1, 100);
    buf[2] = 2;
    CHECK(nm_decode_header(buf, 100, &h) == NM_ERR_VERSION);
    nm_build(buf, 9, 1, 1, 1, 100);
    CHECK(nm_decode_header(buf, 100, &h) == NM_ERR_TYPE);
    CHECK(nm_build(buf, NM_DATA, 1, 1, 1, NM_MAX_PACKET + 1) == 0);
    CHECK(nm_build(buf, NM_DATA, 1, 1, 1, NM_HEADER_LEN - 1) == 0);
    CHECK(!nm_valid((const uint8_t *)"hello world, not a NetMetrics packet", 36));

    /* REPORT payload round trip */
    nm_report a = { 2994, 1, 7 }, b;
    nm_build(buf, NM_END | NM_REPLY_BIT, 17, 3000, 5, NM_HEADER_LEN + NM_REPORT_LEN);
    nm_encode_report(&a, buf + NM_HEADER_LEN);
    CHECK(nm_valid(buf, NM_HEADER_LEN + NM_REPORT_LEN));
    nm_decode_report(buf + NM_HEADER_LEN, &b);
    CHECK(b.server_rx == 2994 && b.server_dup == 1 && b.server_ooo == 7);

    if (failures) { printf("%d check(s) failed\n", failures); return 1; }
    printf("all protocol tests passed\n");
    return 0;
}
