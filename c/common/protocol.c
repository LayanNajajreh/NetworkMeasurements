/* protocol.c - field-by-field (de)serialization of the NetMetrics header. */
#include "protocol.h"

#include <string.h>

static void put16(uint8_t *p, uint16_t v) { p[0] = (uint8_t)(v >> 8); p[1] = (uint8_t)v; }

static void put32(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v >> 24); p[1] = (uint8_t)(v >> 16);
    p[2] = (uint8_t)(v >> 8);  p[3] = (uint8_t)v;
}

static void put64(uint8_t *p, uint64_t v)
{
    put32(p, (uint32_t)(v >> 32));
    put32(p + 4, (uint32_t)v);
}

static uint16_t get16(const uint8_t *p) { return (uint16_t)((p[0] << 8) | p[1]); }

static uint32_t get32(const uint8_t *p)
{
    return ((uint32_t)p[0] << 24) | ((uint32_t)p[1] << 16) | ((uint32_t)p[2] << 8) | (uint32_t)p[3];
}

static uint64_t get64(const uint8_t *p) { return ((uint64_t)get32(p) << 32) | get32(p + 4); }

void nm_encode_header(const nm_header *h, uint8_t *buf)
{
    put16(buf + 0, h->magic);
    buf[2] = h->version;
    buf[3] = h->type;
    put32(buf + 4, h->test_id);
    put32(buf + 8, h->seq);
    put64(buf + 12, h->send_ts_us);
    put16(buf + 20, h->payload_len);
    put16(buf + 22, h->reserved);
}

int nm_decode_header(const uint8_t *buf, size_t len, nm_header *h)
{
    if (len < NM_HEADER_LEN) return NM_ERR_SHORT;

    h->magic       = get16(buf + 0);
    h->version     = buf[2];
    h->type        = buf[3];
    h->test_id     = get32(buf + 4);
    h->seq         = get32(buf + 8);
    h->send_ts_us  = get64(buf + 12);
    h->payload_len = get16(buf + 20);
    h->reserved    = get16(buf + 22);

    if (h->magic != NM_MAGIC) return NM_ERR_MAGIC;
    if (h->version != NM_VERSION) return NM_ERR_VERSION;

    uint8_t base = (uint8_t)(h->type & (uint8_t)~NM_REPLY_BIT);
    if (base < NM_PROBE || base > NM_END) return NM_ERR_TYPE;

    if (len > NM_MAX_PACKET || (size_t)h->payload_len != len - NM_HEADER_LEN) return NM_ERR_LENGTH;
    return NM_OK;
}

int nm_valid(const uint8_t *buf, size_t len)
{
    nm_header h;
    return nm_decode_header(buf, len, &h) == NM_OK;
}

size_t nm_build(uint8_t *buf, uint8_t type, uint32_t test_id, uint32_t seq,
                uint64_t send_ts_us, size_t total_len)
{
    if (total_len < NM_HEADER_LEN || total_len > NM_MAX_PACKET) return 0;

    nm_header h;
    h.magic       = NM_MAGIC;
    h.version     = NM_VERSION;
    h.type        = type;
    h.test_id     = test_id;
    h.seq         = seq;
    h.send_ts_us  = send_ts_us;
    h.payload_len = (uint16_t)(total_len - NM_HEADER_LEN);
    h.reserved    = 0;
    nm_encode_header(&h, buf);

    /* Filler payload: a simple repeating pattern that is easy to recognize in Wireshark. */
    for (size_t i = NM_HEADER_LEN; i < total_len; i++) buf[i] = (uint8_t)(i & 0xFF);
    return total_len;
}

void nm_encode_report(const nm_report *r, uint8_t *payload)
{
    put32(payload + 0, r->server_rx);
    put32(payload + 4, r->server_dup);
    put32(payload + 8, r->server_ooo);
}

void nm_decode_report(const uint8_t *payload, nm_report *r)
{
    r->server_rx  = get32(payload + 0);
    r->server_dup = get32(payload + 4);
    r->server_ooo = get32(payload + 8);
}

const char *nm_strerror(int code)
{
    switch (code) {
    case NM_OK:          return "ok";
    case NM_ERR_SHORT:   return "datagram shorter than header";
    case NM_ERR_MAGIC:   return "bad magic";
    case NM_ERR_VERSION: return "unsupported version";
    case NM_ERR_TYPE:    return "unknown packet type";
    case NM_ERR_LENGTH:  return "length mismatch";
    default:             return "unknown error";
    }
}
