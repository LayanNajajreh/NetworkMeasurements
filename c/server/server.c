/* server.c - NetMetrics UDP echo server.
 *
 * Binds 0.0.0.0:<port> and loops on recvfrom(). UDP is connectionless, so the
 * server never calls listen() or accept(): one socket serves every client.
 *
 *   PROBE -> PROBE_ACK   reachability check
 *   START -> START_ACK   resets the counters for a new test_id
 *   DATA  -> ECHO        counted, then sent back unchanged except the reply bit
 *   END   -> REPORT      returns server_rx / server_dup / server_ooo
 *
 * Builds on Linux (the VM) and on Windows (for loopback tests on one machine).
 */
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "../common/net_compat.h"
#include "../common/protocol.h"
#include "../common/timeutil.h"

#define MAX_TRACKED_SEQ (1u << 21)   /* 2,097,152 seqs; matches the client's packet limit */

typedef struct {
    int      active;
    uint32_t test_id;
    uint32_t rx, dup, ooo;
    int64_t  highest;
    int      reported;
    uint64_t started_us;
} test_state;

/* A client retries START at most 3 x 500 ms, so a START for the same test_id that comes
 * later than this (or after END) belongs to a new run and must reset the counters. */
#define START_RETRY_WINDOW_US 2000000ULL

static uint8_t g_seen[MAX_TRACKED_SEQ / 8];   /* one bit per seq of the current test */
static volatile sig_atomic_t g_running = 1;
static int g_quiet = 0;

static void on_signal(int sig) { (void)sig; g_running = 0; }

static void reset_test(test_state *t, uint32_t test_id)
{
    memset(g_seen, 0, sizeof g_seen);
    t->active = 1;
    t->test_id = test_id;
    t->rx = t->dup = t->ooo = 0;
    t->highest = -1;
    t->reported = 0;
    t->started_us = nm_now_us();
}

static void count_data(test_state *t, uint32_t seq)
{
    if (seq < MAX_TRACKED_SEQ) {
        uint8_t mask = (uint8_t)(1u << (seq & 7));
        if (g_seen[seq >> 3] & mask) { t->dup++; return; }
        g_seen[seq >> 3] |= mask;
    }
    t->rx++;
    if ((int64_t)seq < t->highest) t->ooo++;
    else t->highest = seq;
}

static void peer_name(const struct sockaddr_in *peer, char *out, size_t cap)
{
    char ip[INET_ADDRSTRLEN] = "?";
    inet_ntop(AF_INET, (void *)&peer->sin_addr, ip, sizeof ip);
    snprintf(out, cap, "%s:%u", ip, (unsigned)ntohs(peer->sin_port));
}

static void usage(const char *prog)
{
    fprintf(stderr, "usage: %s [--port N] [--quiet]\n", prog);
}

int main(int argc, char **argv)
{
    int port = NM_DEFAULT_PORT;
    for (int i = 1; i < argc; i++) {
        if (strcmp(argv[i], "--port") == 0 && i + 1 < argc) {
            port = atoi(argv[++i]);
            if (port < 1 || port > 65535) { usage(argv[0]); return 3; }
        } else if (strcmp(argv[i], "--quiet") == 0) {
            g_quiet = 1;
        } else {
            usage(argv[0]);
            return 3;
        }
    }

    if (nm_net_init() != 0) { fprintf(stderr, "network init failed\n"); return 1; }
    nm_timer_init();
    signal(SIGINT, on_signal);
    signal(SIGTERM, on_signal);

    nm_socket s = socket(AF_INET, SOCK_DGRAM, 0);                       /* 1. socket() */
    if (s == NM_INVALID_SOCKET) { fprintf(stderr, "socket() failed: %d\n", nm_errno()); return 1; }
    nm_disable_connreset(s);
    nm_set_buffers(s, 4 * 1024 * 1024);

    struct sockaddr_in me;
    memset(&me, 0, sizeof me);
    me.sin_family = AF_INET;
    me.sin_port = htons((uint16_t)port);
    me.sin_addr.s_addr = htonl(INADDR_ANY);
    if (bind(s, (struct sockaddr *)&me, sizeof me) != 0) {              /* 2. bind() */
        fprintf(stderr, "bind() to port %d failed: %d\n", port, nm_errno());
        nm_close(s);
        return 1;
    }

    printf("netmetrics_server listening on 0.0.0.0:%d/udp\n", port);
    fflush(stdout);

    test_state st;
    memset(&st, 0, sizeof st);
    uint8_t buf[2048];
    unsigned long rejected = 0;

    while (g_running) {
        /* Wait at most 500 ms so Ctrl+C is noticed even when no traffic arrives. */
        fd_set rf;
        FD_ZERO(&rf);
        FD_SET(s, &rf);
        struct timeval tv = { 0, 500000 };
        if (select((int)(s + 1), &rf, NULL, NULL, &tv) <= 0) continue;

        struct sockaddr_in peer;
        nm_socklen plen = sizeof peer;
        int n = (int)recvfrom(s, (char *)buf, sizeof buf, 0,                /* 3. recvfrom() */
                              (struct sockaddr *)&peer, &plen);
        if (n <= 0) continue;

        nm_header h;
        if (nm_decode_header(buf, (size_t)n, &h) != NM_OK || (h.type & NM_REPLY_BIT)) {
            rejected++;
            continue;   /* foreign, malformed or reply packet: ignore */
        }

        int send_len = n;
        char who[64];

        switch (h.type) {
        case NM_PROBE:
            break;   /* echo as PROBE_ACK */

        case NM_START:
            /* A retried START of the running test must not wipe counters once data arrived;
             * anything else (new id, finished test, stale test) starts fresh. */
            if (!st.active || st.test_id != h.test_id || st.rx == 0 || st.reported ||
                nm_now_us() - st.started_us > START_RETRY_WINDOW_US) {
                reset_test(&st, h.test_id);
                if (!g_quiet) {
                    peer_name(&peer, who, sizeof who);
                    printf("test %u started by %s\n", (unsigned)h.test_id, who);
                    fflush(stdout);
                }
            }
            break;

        case NM_DATA:
            if (!st.active || h.test_id != st.test_id) { rejected++; continue; }
            count_data(&st, h.seq);
            break;

        case NM_END: {
            if (!st.active || h.test_id != st.test_id) { rejected++; continue; }
            nm_report r = { st.rx, st.dup, st.ooo };
            nm_build(buf, NM_END, h.test_id, h.seq, h.send_ts_us, NM_HEADER_LEN + NM_REPORT_LEN);
            nm_encode_report(&r, buf + NM_HEADER_LEN);
            send_len = NM_HEADER_LEN + NM_REPORT_LEN;
            if (!st.reported && !g_quiet) {
                printf("test %u ended: rx=%u dup=%u ooo=%u (rejected so far: %lu)\n",
                       (unsigned)st.test_id, (unsigned)st.rx, (unsigned)st.dup,
                       (unsigned)st.ooo, rejected);
                fflush(stdout);
            }
            st.reported = 1;
            break;
        }
        }

        buf[3] |= NM_REPLY_BIT;   /* DATA -> ECHO, PROBE -> PROBE_ACK, ... */
        sendto(s, (const char *)buf, send_len, 0, (struct sockaddr *)&peer, plen);   /* 4. sendto() */
    }

    printf("netmetrics_server stopped\n");
    nm_close(s);                                                        /* 5. close() */
    nm_timer_shutdown();
    nm_net_cleanup();
    return 0;
}
