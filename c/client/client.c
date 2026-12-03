/* client.c - NetMetrics UDP measuring client.
 *
 * Sends numbered, timestamped UDP packets at a fixed rate to the echo server and
 * prints one JSON object per line on stdout for every event:
 *
 *   {"ev":"probe","ok":true,"rtt_us":612}
 *   {"ev":"start","test_id":17,"rate":100,"size":512,"duration":30,"timeout_ms":1000,"packets":3000}
 *   {"ev":"pkt","seq":41,"send_us":4100233,"recv_us":4100851,"rtt_us":618,"bytes":512,"flag":"ok"}
 *   {"ev":"dup","seq":43}
 *   {"ev":"late","seq":44,"rtt_us":1200345}
 *   {"ev":"lost","seq":44,"send_us":4400201}
 *   {"ev":"tick","t":5,"sent":500,"pps_tx":100}
 *   {"ev":"report","available":true,"server_rx":2994,"server_dup":0,"server_ooo":1}
 *   {"ev":"done","sent":3000,"received":2981,...}
 *
 * send_us / recv_us are relative to the start of the DATA phase. All timing uses the
 * client's monotonic clock; the server only copies send_ts back, so RTT needs no
 * clock synchronization.
 *
 * Exit codes: 0 ok, 1 runtime error, 2 server unreachable, 3 bad arguments.
 */
#include <inttypes.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../common/net_compat.h"
#include "../common/protocol.h"
#include "../common/timeutil.h"

#define EXIT_RUNTIME     1
#define EXIT_UNREACHABLE 2
#define EXIT_BADARGS     3

#define CTRL_TIMEOUT_US  500000   /* wait per PROBE/START/END attempt */
#define CTRL_RETRIES     3
#define MAX_PACKETS      2000000u

enum { ST_PENDING = 0, ST_RECEIVED = 1, ST_LOST = 2 };

typedef struct {
    const char *server;
    int port, duration, size, rate, timeout_ms, probe_only;
    uint32_t test_id;
} options;

static volatile sig_atomic_t g_stop = 0;
static nm_socket g_sock = NM_INVALID_SOCKET;
static struct sockaddr_in g_srv;

static void on_signal(int sig) { (void)sig; g_stop = 1; }

/* ------------------------------------------------------------------ output */

static void emit_error(const char *msg)
{
    /* msg is always one of our own literals, so it needs no JSON escaping */
    printf("{\"ev\":\"error\",\"msg\":\"%s\"}\n", msg);
    fflush(stdout);
}

/* --------------------------------------------------------------- arguments */

static void usage(void)
{
    fprintf(stderr,
        "usage: client --server IP [--port 5005] [--duration 10] [--size 512]\n"
        "              [--rate 100] [--test-id 0] [--timeout-ms 1000] [--probe-only]\n"
        "  duration 1-3600 s, size %d-%d bytes, rate 1-10000 pps, rate*duration <= %u\n",
        NM_MIN_PACKET, NM_MAX_PACKET, MAX_PACKETS);
}

static int parse_long(const char *s, long lo, long hi, long *out)
{
    char *end;
    long v = strtol(s, &end, 10);
    if (*s == '\0' || *end != '\0' || v < lo || v > hi) return -1;
    *out = v;
    return 0;
}

static int parse_args(int argc, char **argv, options *o)
{
    o->server = NULL; o->port = NM_DEFAULT_PORT; o->duration = 10; o->size = 512;
    o->rate = 100; o->timeout_ms = 1000; o->probe_only = 0; o->test_id = 0;

    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        long v;
        if (strcmp(a, "--probe-only") == 0) { o->probe_only = 1; continue; }
        if (strcmp(a, "--help") == 0) return -1;
        if (i + 1 >= argc) { emit_error("missing value for option"); return -1; }
        const char *val = argv[++i];
        if (strcmp(a, "--server") == 0) { o->server = val; continue; }
        if (strcmp(a, "--port") == 0 && parse_long(val, 1, 65535, &v) == 0) { o->port = (int)v; continue; }
        if (strcmp(a, "--duration") == 0 && parse_long(val, 1, 3600, &v) == 0) { o->duration = (int)v; continue; }
        if (strcmp(a, "--size") == 0 && parse_long(val, NM_MIN_PACKET, NM_MAX_PACKET, &v) == 0) { o->size = (int)v; continue; }
        if (strcmp(a, "--rate") == 0 && parse_long(val, 1, 10000, &v) == 0) { o->rate = (int)v; continue; }
        if (strcmp(a, "--timeout-ms") == 0 && parse_long(val, 50, 10000, &v) == 0) { o->timeout_ms = (int)v; continue; }
        if (strcmp(a, "--test-id") == 0 && parse_long(val, 0, 2147483647L, &v) == 0) { o->test_id = (uint32_t)v; continue; }
        emit_error("invalid option or value out of range");
        return -1;
    }
    if (!o->server) { emit_error("--server is required"); return -1; }
    if ((uint64_t)o->rate * (uint64_t)o->duration > MAX_PACKETS) { emit_error("rate * duration too large"); return -1; }
    return 0;
}

/* ------------------------------------------------------------ socket helpers */

static int resolve_server(const char *host, int port)
{
    struct addrinfo hints, *res = NULL;
    memset(&hints, 0, sizeof hints);
    hints.ai_family = AF_INET;
    hints.ai_socktype = SOCK_DGRAM;
    if (getaddrinfo(host, NULL, &hints, &res) != 0 || !res) return -1;
    memcpy(&g_srv, res->ai_addr, sizeof g_srv);
    g_srv.sin_port = htons((uint16_t)port);
    freeaddrinfo(res);
    return 0;
}

static int send_packet(const uint8_t *buf, int len)
{
    int r = (int)sendto(g_sock, (const char *)buf, len, 0, (const struct sockaddr *)&g_srv, sizeof g_srv);
    return r == len ? 0 : -1;
}

/* Wait until the socket is readable or timeout_us passes. 1 readable, 0 timeout/interrupted. */
static int wait_readable(int64_t timeout_us)
{
    if (timeout_us < 0) timeout_us = 0;
    fd_set rf;
    FD_ZERO(&rf);
    FD_SET(g_sock, &rf);
    struct timeval tv;
    tv.tv_sec = (long)(timeout_us / 1000000);
    tv.tv_usec = (long)(timeout_us % 1000000);
    return select((int)(g_sock + 1), &rf, NULL, NULL, &tv) > 0;
}

/* Non-blocking receive of one datagram from the server.
 * Returns its length (>0), 0 when nothing is left, -1 for a datagram to skip.
 * *recv_us is read immediately after recvfrom() returns. */
static int try_recv(uint8_t *buf, int cap, uint64_t *recv_us)
{
    struct sockaddr_in from;
    nm_socklen flen = sizeof from;
    int n = (int)recvfrom(g_sock, (char *)buf, cap, 0, (struct sockaddr *)&from, &flen);
    *recv_us = nm_now_us();
    if (n < 0) return nm_errno() == NM_ECONNRESET ? -1 : 0;
    if (n == 0) return -1;
    if (from.sin_addr.s_addr != g_srv.sin_addr.s_addr || from.sin_port != g_srv.sin_port) return -1;
    return n;
}

/* Send a control packet and wait for the matching reply, retrying CTRL_RETRIES times.
 * Returns the reply length (and its RTT in *rtt_us), or 0 if no reply came. */
static int control_exchange(uint8_t type, uint32_t test_id, uint32_t seq,
                            uint8_t *reply, int cap, uint64_t *rtt_us)
{
    uint8_t req[NM_HEADER_LEN];
    for (int attempt = 0; attempt < CTRL_RETRIES; attempt++) {
        uint64_t t = nm_now_us();
        nm_build(req, type, test_id, seq + (uint32_t)attempt, t, NM_HEADER_LEN);
        send_packet(req, NM_HEADER_LEN);
        uint64_t deadline = t + CTRL_TIMEOUT_US, now;
        while ((now = nm_now_us()) < deadline) {
            if (!wait_readable((int64_t)(deadline - now))) continue;
            int n;
            uint64_t recv_us;
            while ((n = try_recv(reply, cap, &recv_us)) != 0) {
                nm_header h;
                if (n < 0 || nm_decode_header(reply, (size_t)n, &h) != NM_OK) continue;
                if (h.type == (uint8_t)(type | NM_REPLY_BIT) && h.test_id == test_id) {
                    if (rtt_us) *rtt_us = recv_us - h.send_ts_us;
                    return n;
                }
            }
        }
    }
    return 0;
}

/* ------------------------------------------------------------ measurement */

typedef struct {
    uint32_t test_id;
    uint64_t t0, timeout_us, total;
    uint64_t *send_us;      /* per seq: absolute send time          */
    uint8_t  *status;       /* per seq: ST_PENDING/RECEIVED/LOST    */
    uint32_t next_seq;      /* = packets sent so far                */
    uint32_t expire_idx;    /* lowest seq that may still be pending */
    int64_t  highest_rx;
    uint64_t pending, received, lost, dup, ooo, late, bytes_tx, bytes_rx;
} run_state;

static void handle_echo(run_state *r, const uint8_t *buf, int n, uint64_t recv_us)
{
    nm_header h;
    if (nm_decode_header(buf, (size_t)n, &h) != NM_OK) return;
    if (h.type != (NM_DATA | NM_REPLY_BIT) || h.test_id != r->test_id) return;
    if (h.seq >= r->next_seq) return;                          /* never sent: forged/stale */
    if (h.send_ts_us != r->send_us[h.seq]) return;             /* corrupted timestamp      */

    uint32_t seq = h.seq;
    uint64_t rtt = recv_us - h.send_ts_us;                     /* RTT = t_recv - t_send    */

    if (r->status[seq] == ST_RECEIVED) {
        r->dup++;
        printf("{\"ev\":\"dup\",\"seq\":%" PRIu32 "}\n", seq);
    } else if (r->status[seq] == ST_LOST) {
        r->late++;   /* already counted as lost after the timeout; not used for RTT */
        printf("{\"ev\":\"late\",\"seq\":%" PRIu32 ",\"rtt_us\":%" PRIu64 "}\n", seq, rtt);
    } else {
        r->status[seq] = ST_RECEIVED;
        r->pending--;
        r->received++;
        r->bytes_rx += (uint64_t)n;
        const char *flag = "ok";
        if ((int64_t)seq < r->highest_rx) { flag = "ooo"; r->ooo++; }
        else r->highest_rx = seq;
        printf("{\"ev\":\"pkt\",\"seq\":%" PRIu32 ",\"send_us\":%" PRIu64 ",\"recv_us\":%" PRIu64
               ",\"rtt_us\":%" PRIu64 ",\"bytes\":%d,\"flag\":\"%s\"}\n",
               seq, h.send_ts_us - r->t0, recv_us - r->t0, rtt, n, flag);
    }
    fflush(stdout);
}

static void expire_lost(run_state *r, uint64_t now)
{
    while (r->expire_idx < r->next_seq) {
        uint32_t i = r->expire_idx;
        if (r->status[i] != ST_PENDING) { r->expire_idx++; continue; }
        if (r->send_us[i] + r->timeout_us > now) break;        /* oldest pending not yet due */
        r->status[i] = ST_LOST;
        r->pending--;
        r->lost++;
        printf("{\"ev\":\"lost\",\"seq\":%" PRIu32 ",\"send_us\":%" PRIu64 "}\n", i, r->send_us[i] - r->t0);
        fflush(stdout);
        r->expire_idx++;
    }
}

static int run_test(const options *o, run_state *r)
{
    uint8_t *buf = malloc((size_t)o->size);
    uint8_t rbuf[2048];
    if (!buf) return -1;

    uint64_t t0 = nm_now_us();
    r->t0 = t0;
    uint64_t next_tick = t0 + 1000000ULL;
    uint32_t tick_no = 0, sent_at_last_tick = 0;

    for (;;) {
        uint64_t now = nm_now_us();

        /* 1. send every packet whose scheduled time has passed (seq i is due at t0 + i/rate) */
        while (!g_stop && r->next_seq < r->total) {
            uint64_t due = t0 + (uint64_t)r->next_seq * 1000000ULL / (uint64_t)o->rate;
            if (due > now) break;
            uint64_t ts = nm_now_us();
            nm_build(buf, NM_DATA, r->test_id, r->next_seq, ts, (size_t)o->size);
            if (send_packet(buf, o->size) == 0) r->bytes_tx += (uint64_t)o->size;
            r->send_us[r->next_seq] = ts;
            r->status[r->next_seq] = ST_PENDING;
            r->next_seq++;
            r->pending++;
            now = ts;
        }
        int sending_done = g_stop || r->next_seq >= r->total;

        /* 2. finished once nothing is in flight any more */
        if (sending_done && r->pending == 0) break;

        /* 3. sleep until the next send, loss deadline or tick - or until an echo arrives */
        uint64_t wake = next_tick;
        if (!sending_done) {
            uint64_t due = t0 + (uint64_t)r->next_seq * 1000000ULL / (uint64_t)o->rate;
            if (due < wake) wake = due;
        }
        while (r->expire_idx < r->next_seq && r->status[r->expire_idx] != ST_PENDING) r->expire_idx++;
        if (r->expire_idx < r->next_seq) {
            uint64_t deadline = r->send_us[r->expire_idx] + r->timeout_us;
            if (deadline < wake) wake = deadline;
        }
        now = nm_now_us();
        if (wake > now) wait_readable((int64_t)(wake - now));

        /* 4. read every echo that is waiting */
        int n;
        uint64_t recv_us;
        while ((n = try_recv(rbuf, sizeof rbuf, &recv_us)) != 0)
            if (n > 0) handle_echo(r, rbuf, n, recv_us);

        /* 5. packets without an echo after timeout_ms are lost */
        now = nm_now_us();
        expire_lost(r, now);

        /* 6. one tick per elapsed second closes a 1-second sample in the GUI */
        while (now >= next_tick) {
            tick_no++;
            printf("{\"ev\":\"tick\",\"t\":%" PRIu32 ",\"sent\":%" PRIu32 ",\"pps_tx\":%" PRIu32 "}\n",
                   tick_no, r->next_seq, r->next_seq - sent_at_last_tick);
            fflush(stdout);
            sent_at_last_tick = r->next_seq;
            next_tick += 1000000ULL;
        }
    }
    free(buf);
    return 0;
}

/* ------------------------------------------------------------------ main */

int main(int argc, char **argv)
{
    options o;
    if (parse_args(argc, argv, &o) != 0) { usage(); return EXIT_BADARGS; }

    if (nm_net_init() != 0) { emit_error("network init failed"); return EXIT_RUNTIME; }
    nm_timer_init();
    signal(SIGINT, on_signal);
#ifdef SIGTERM
    signal(SIGTERM, on_signal);
#endif

    if (resolve_server(o.server, o.port) != 0) { emit_error("cannot resolve server address"); return EXIT_BADARGS; }

    g_sock = socket(AF_INET, SOCK_DGRAM, 0);   /* no bind(): the OS picks an ephemeral port */
    if (g_sock == NM_INVALID_SOCKET) { emit_error("socket() failed"); return EXIT_RUNTIME; }
    nm_disable_connreset(g_sock);
    nm_set_nonblocking(g_sock);
    nm_set_buffers(g_sock, 4 * 1024 * 1024);

    uint8_t reply[2048];
    int rc = 0;

    /* PROBE: UDP has no handshake, so reachability can only be tested with an exchange */
    uint64_t probe_rtt = 0;
    if (!control_exchange(NM_PROBE, o.test_id, 0, reply, sizeof reply, &probe_rtt)) {
        printf("{\"ev\":\"probe\",\"ok\":false}\n");
        emit_error("server unreachable");
        rc = EXIT_UNREACHABLE;
        goto out;
    }
    printf("{\"ev\":\"probe\",\"ok\":true,\"rtt_us\":%" PRIu64 "}\n", probe_rtt);
    fflush(stdout);
    if (o.probe_only) goto out;

    /* START: the server resets its counters for this test_id */
    if (!control_exchange(NM_START, o.test_id, 0, reply, sizeof reply, NULL)) {
        emit_error("no START_ACK from server");
        rc = EXIT_UNREACHABLE;
        goto out;
    }

    run_state r;
    memset(&r, 0, sizeof r);
    r.test_id = o.test_id;
    r.timeout_us = (uint64_t)o.timeout_ms * 1000ULL;
    r.total = (uint64_t)o.rate * (uint64_t)o.duration;
    r.highest_rx = -1;
    r.send_us = calloc((size_t)r.total, sizeof *r.send_us);
    r.status = calloc((size_t)r.total, 1);
    if (!r.send_us || !r.status) { emit_error("out of memory"); rc = EXIT_RUNTIME; goto out_free; }

    printf("{\"ev\":\"start\",\"test_id\":%" PRIu32 ",\"rate\":%d,\"size\":%d,\"duration\":%d,"
           "\"timeout_ms\":%d,\"packets\":%" PRIu64 "}\n",
           o.test_id, o.rate, o.size, o.duration, o.timeout_ms, r.total);
    fflush(stdout);

    uint64_t started = nm_now_us();
    if (run_test(&o, &r) != 0) { emit_error("out of memory"); rc = EXIT_RUNTIME; goto out_free; }
    uint64_t elapsed = nm_now_us() - started;

    /* END: ask for the server's counters to split loss into upstream/downstream */
    int n = control_exchange(NM_END, o.test_id, r.next_seq, reply, sizeof reply, NULL);
    if (n >= NM_HEADER_LEN + NM_REPORT_LEN) {
        nm_report rep;
        nm_decode_report(reply + NM_HEADER_LEN, &rep);
        printf("{\"ev\":\"report\",\"available\":true,\"server_rx\":%" PRIu32 ",\"server_dup\":%" PRIu32
               ",\"server_ooo\":%" PRIu32 "}\n", rep.server_rx, rep.server_dup, rep.server_ooo);
    } else {
        printf("{\"ev\":\"report\",\"available\":false}\n");
    }

    printf("{\"ev\":\"done\",\"sent\":%" PRIu32 ",\"received\":%" PRIu64 ",\"lost\":%" PRIu64
           ",\"duplicates\":%" PRIu64 ",\"out_of_order\":%" PRIu64 ",\"late\":%" PRIu64
           ",\"bytes_tx\":%" PRIu64 ",\"bytes_rx\":%" PRIu64 ",\"elapsed_us\":%" PRIu64
           ",\"stopped\":%s}\n",
           r.next_seq, r.received, r.lost, r.dup, r.ooo, r.late, r.bytes_tx, r.bytes_rx,
           elapsed, g_stop ? "true" : "false");
    fflush(stdout);

out_free:
    free(r.send_us);
    free(r.status);
out:
    fflush(stdout);
    nm_close(g_sock);
    nm_timer_shutdown();
    nm_net_cleanup();
    return rc;
}
