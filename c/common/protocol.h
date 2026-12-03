/* protocol.h - NetMetrics UDP echo protocol, shared by client and server.
 *
 * Every packet starts with a 24-byte header in network byte order (big-endian):
 *
 *   bytes  field        meaning
 *   0-1    magic        0x4E4D ("NM"), rejects foreign packets
 *   2      version      1
 *   3      type         PROBE=1 START=2 DATA=3 END=4; replies set bit 0x80
 *   4-7    test_id      session id from the GUI / SQLite
 *   8-11   seq          0, 1, 2 ... per test
 *   12-19  send_ts_us   client monotonic clock in microseconds
 *   20-21  payload_len  bytes after the header
 *   22-23  reserved     0
 *
 * The header is serialized field by field, never by copying the struct, so
 * struct padding and host byte order can never leak onto the wire.
 */
#ifndef NM_PROTOCOL_H
#define NM_PROTOCOL_H

#include <stddef.h>
#include <stdint.h>

#define NM_MAGIC        0x4E4D
#define NM_VERSION      1
#define NM_HEADER_LEN   24
#define NM_MIN_PACKET   64
#define NM_MAX_PACKET   1472   /* 1500 MTU - 20 IP - 8 UDP: no fragmentation */
#define NM_REPLY_BIT    0x80
#define NM_DEFAULT_PORT 5005
#define NM_REPORT_LEN   12     /* REPORT payload: server_rx, server_dup, server_ooo */

enum nm_type { NM_PROBE = 1, NM_START = 2, NM_DATA = 3, NM_END = 4 };

enum nm_error {
    NM_OK          = 0,
    NM_ERR_SHORT   = -1,  /* shorter than the header                  */
    NM_ERR_MAGIC   = -2,  /* not a NetMetrics packet                  */
    NM_ERR_VERSION = -3,  /* unknown protocol version                 */
    NM_ERR_TYPE    = -4,  /* unknown packet type                      */
    NM_ERR_LENGTH  = -5   /* payload_len does not match the datagram  */
};

typedef struct {
    uint16_t magic;
    uint8_t  version;
    uint8_t  type;
    uint32_t test_id;
    uint32_t seq;
    uint64_t send_ts_us;
    uint16_t payload_len;
    uint16_t reserved;
} nm_header;

typedef struct {
    uint32_t server_rx;   /* unique DATA packets the server received          */
    uint32_t server_dup;  /* DATA packets the server saw more than once       */
    uint32_t server_ooo;  /* DATA packets that arrived after a higher seq     */
} nm_report;

/* Write h into buf[0..23] in network byte order. */
void nm_encode_header(const nm_header *h, uint8_t *buf);

/* Parse and validate a received datagram of len bytes. Returns NM_OK or an nm_error. */
int nm_decode_header(const uint8_t *buf, size_t len, nm_header *h);

/* 1 if buf holds a valid NetMetrics packet, otherwise 0. */
int nm_valid(const uint8_t *buf, size_t len);

/* Build a complete packet of total_len bytes (header + filler payload).
 * Returns total_len, or 0 if total_len is outside [NM_HEADER_LEN, NM_MAX_PACKET]. */
size_t nm_build(uint8_t *buf, uint8_t type, uint32_t test_id, uint32_t seq,
                uint64_t send_ts_us, size_t total_len);

void nm_encode_report(const nm_report *r, uint8_t *payload);
void nm_decode_report(const uint8_t *payload, nm_report *r);

const char *nm_strerror(int code);

#endif /* NM_PROTOCOL_H */
