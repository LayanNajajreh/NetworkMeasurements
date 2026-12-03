#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#ifdef _WIN32
#  include <winsock2.h>
#  include <ws2tcpip.h>
#  include <windows.h>
   typedef int socklen_t;
#else
#  include <arpa/inet.h>
#  include <netinet/in.h>
#  include <sys/select.h>
#  include <sys/socket.h>
#  include <sys/time.h>
#  include <unistd.h>
   typedef int SOCKET;
#  define closesocket close
#endif

#define WINDOW_PORT 5006
#define MAX_PACKET  65536
#define IDLE_END_US 1500000

static uint64_t now_us(void)
{
#ifdef _WIN32
    static LARGE_INTEGER f;
    LARGE_INTEGER c;
    if (!f.QuadPart) QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&c);
    return (uint64_t)(c.QuadPart * 1000000.0 / f.QuadPart);
#else
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return (uint64_t)tv.tv_sec * 1000000 + tv.tv_usec;
#endif
}

static struct { uint64_t up, down, rt_sum, rt_min, rt_max, jit_sum; uint32_t req, resp, rt_n, jit_n, resent; } sec, all;

static struct {
    int active, tftp;
    char name[128], dir[10];
    uint64_t start, last, up, down, data, rt_sum;
    uint32_t req, resp, rt_n, resent;
} ses;

static SOCKET s;
static struct sockaddr_in client, window;

static int same_as_last(uint8_t *last, int *last_len, const uint8_t *p, int n)
{
    int same = n == *last_len && memcmp(last, p, n) == 0;
    if (n <= 1500) { memcpy(last, p, n); *last_len = n; }
    return same;
}

static void add_response_time(uint64_t rt)
{
    static uint64_t prev;
    if (sec.rt_n == 0 || rt < sec.rt_min) sec.rt_min = rt;
    if (rt > sec.rt_max) sec.rt_max = rt;
    if (all.rt_n == 0 || rt < all.rt_min) all.rt_min = rt;
    if (rt > all.rt_max) all.rt_max = rt;
    if (all.rt_n > 0) { uint64_t j = rt > prev ? rt - prev : prev - rt; sec.jit_sum += j; sec.jit_n++; all.jit_sum += j; all.jit_n++; }
    prev = rt;
    sec.rt_sum += rt; sec.rt_n++;
    all.rt_sum += rt; all.rt_n++;
    ses.rt_sum += rt; ses.rt_n++;
}

static int is_tftp_request(const uint8_t *p, int n)
{
    return n >= 4 && p[0] == 0 && (p[1] == 1 || p[1] == 2) && memchr(p + 2, 0, n - 2) != NULL;
}

static int is_tftp_data(const uint8_t *p, int n)
{
    return ses.tftp && n >= 4 && p[0] == 0 && p[1] == 3;
}

static void send_window(const char *line)
{
    sendto(s, line, (int)strlen(line), 0, (struct sockaddr *)&window, sizeof window);
}

static void report_transfer(const char *ev)
{
    char line[700];
    double secs = (ses.last - ses.start) / 1e6;
    uint64_t size = ses.tftp ? ses.data : ses.up + ses.down;
    snprintf(line, sizeof line,
             "{\"ev\":\"%s\",\"name\":\"%s\",\"dir\":\"%s\",\"client\":\"%s:%d\",\"size\":%llu,\"secs\":%.3f,"
             "\"up\":%llu,\"down\":%llu,\"req\":%u,\"resp\":%u,\"resent\":%u,\"rt_ms\":%.3f,\"mbps\":%.3f}",
             ev, ses.name, ses.dir, inet_ntoa(client.sin_addr), ntohs(client.sin_port),
             (unsigned long long)size, secs, (unsigned long long)ses.up, (unsigned long long)ses.down,
             ses.req, ses.resp, ses.resent, ses.rt_n ? ses.rt_sum / 1000.0 / ses.rt_n : 0,
             secs > 0 ? size * 8 / secs / 1e6 : 0);
    send_window(line);
    if (strcmp(ev, "done") == 0)
        printf("finished %s '%s': %llu bytes in %.2f s = %.2f Mbit/s, response time %.3f ms, %u resent\n",
               ses.dir, ses.name, (unsigned long long)size, secs, secs > 0 ? size * 8 / secs / 1e6 : 0,
               ses.rt_n ? ses.rt_sum / 1000.0 / ses.rt_n : 0, ses.resent);
    else
        printf("started %s '%s' from %s\n", ses.dir, ses.name, inet_ntoa(client.sin_addr));
    fflush(stdout);
}

static void transfer_start(uint64_t t, const uint8_t *p, int n)
{
    memset(&ses, 0, sizeof ses);
    ses.active = 1;
    ses.start = ses.last = t;
    if (is_tftp_request(p, n)) {
        const char *name = (const char *)p + 2, *base = name;
        for (const char *c = name; *c; c++) if (*c == '/' || *c == '\\' || *c == ':') base = c + 1;
        int i = 0;
        for (; base[i] && i < (int)sizeof ses.name - 1; i++)
            ses.name[i] = (base[i] == '"' || (unsigned char)base[i] < 32) ? '_' : base[i];
        ses.tftp = 1;
        strcpy(ses.dir, p[1] == 2 ? "upload" : "download");
    } else {
        strcpy(ses.name, "UDP traffic");
        strcpy(ses.dir, "-");
    }
    report_transfer("start");
}

static void transfer_end(void)
{
    report_transfer("done");
    ses.active = 0;
}

int main(int argc, char **argv)
{
    if (argc != 4) {
        printf("usage: network_measurements <listen port> <server ip> <server port>\n"
               "   e.g. network_measurements 69 192.168.56.20 69   then point the client at this PC\n");
        return 1;
    }
#ifdef _WIN32
    WSADATA w;
    WSAStartup(MAKEWORD(2, 2), &w);
#endif
    struct sockaddr_in me = { 0 }, server = { 0 };
    me.sin_family = AF_INET;
    me.sin_addr.s_addr = htonl(INADDR_ANY);
    me.sin_port = htons((uint16_t)atoi(argv[1]));
    server.sin_family = AF_INET;
    server.sin_addr.s_addr = inet_addr(argv[2]);
    server.sin_port = htons((uint16_t)atoi(argv[3]));
    window.sin_family = AF_INET;
    window.sin_addr.s_addr = inet_addr("127.0.0.1");
    window.sin_port = htons(WINDOW_PORT);

    s = socket(AF_INET, SOCK_DGRAM, 0);
    if (bind(s, (struct sockaddr *)&me, sizeof me) != 0) {
        printf("bind() to UDP port %s failed (already in use?)\n", argv[1]);
        return 1;
    }
    printf("Network Measurements: clients -> UDP %s on this PC -> server %s:%s\n", argv[1], argv[2], argv[3]);
    fflush(stdout);

    static uint8_t buf[MAX_PACKET], last_up[1500], last_down[1500];
    int last_up_len = 0, last_down_len = 0, have_client = 0;
    int waiting = 0, request_resent = 0;
    uint64_t request_us = 0, next_report = now_us() + 1000000;

    for (;;) {
        fd_set set;
        FD_ZERO(&set);
        FD_SET(s, &set);
        struct timeval tv = { 0, 100000 };
        if (select((int)s + 1, &set, NULL, NULL, &tv) > 0) {
            struct sockaddr_in from;
            socklen_t flen = sizeof from;
            int n = (int)recvfrom(s, (char *)buf, sizeof buf, 0, (struct sockaddr *)&from, &flen);
            uint64_t t = now_us();
            int from_server = from.sin_addr.s_addr == server.sin_addr.s_addr && from.sin_port == server.sin_port;

            if (n > 0 && !from_server) {
                client = from;
                have_client = 1;
                if (!ses.active || is_tftp_request(buf, n)) {
                    if (ses.active) transfer_end();
                    transfer_start(t, buf, n);
                }
                int again = same_as_last(last_up, &last_up_len, buf, n);
                if (again) { sec.resent++; all.resent++; ses.resent++; }
                else if (is_tftp_data(buf, n)) ses.data += n - 4;
                request_resent = waiting && again;
                waiting = 1;
                request_us = t;
                sec.req++; all.req++; ses.req++;
                sec.up += n; all.up += n; ses.up += n;
                ses.last = t;
                sendto(s, (const char *)buf, n, 0, (struct sockaddr *)&server, sizeof server);
            } else if (n > 0 && have_client) {
                if (same_as_last(last_down, &last_down_len, buf, n)) { sec.resent++; all.resent++; ses.resent++; }
                else if (is_tftp_data(buf, n)) ses.data += n - 4;
                if (waiting && !request_resent) add_response_time(t - request_us);
                waiting = 0;
                sec.resp++; all.resp++; ses.resp++;
                sec.down += n; all.down += n; ses.down += n;
                ses.last = t;
                sendto(s, (const char *)buf, n, 0, (struct sockaddr *)&client, sizeof client);
            }
        }

        uint64_t t = now_us();
        if (waiting && t - request_us > 3000000) waiting = 0;
        if (ses.active && t - ses.last > IDLE_END_US) transfer_end();
        if (t >= next_report) {
            char line[900];
            snprintf(line, sizeof line,
                     "{\"ev\":\"tick\",\"file\":\"%s\",\"dir\":\"%s\",\"file_bytes\":%llu,"
                     "\"client\":\"%s:%d\",\"up\":%llu,\"down\":%llu,\"req\":%u,\"resp\":%u,\"resent\":%u,"
                     "\"rt_ms\":%.3f,\"rt_min_ms\":%.3f,\"rt_max_ms\":%.3f,\"jitter_ms\":%.3f,"
                     "\"all_up\":%llu,\"all_down\":%llu,\"all_req\":%u,\"all_resp\":%u,\"all_resent\":%u,"
                     "\"all_rt_ms\":%.3f,\"all_rt_min_ms\":%.3f,\"all_rt_max_ms\":%.3f,\"all_jitter_ms\":%.3f}",
                     ses.active ? ses.name : "", ses.active ? ses.dir : "",
                     (unsigned long long)(ses.tftp ? ses.data : ses.up + ses.down),
                     have_client ? inet_ntoa(client.sin_addr) : "-", have_client ? ntohs(client.sin_port) : 0,
                     (unsigned long long)sec.up, (unsigned long long)sec.down, sec.req, sec.resp, sec.resent,
                     sec.rt_n ? sec.rt_sum / 1000.0 / sec.rt_n : 0, sec.rt_min / 1000.0, sec.rt_max / 1000.0,
                     sec.jit_n ? sec.jit_sum / 1000.0 / sec.jit_n : 0,
                     (unsigned long long)all.up, (unsigned long long)all.down, all.req, all.resp, all.resent,
                     all.rt_n ? all.rt_sum / 1000.0 / all.rt_n : 0, all.rt_min / 1000.0, all.rt_max / 1000.0,
                     all.jit_n ? all.jit_sum / 1000.0 / all.jit_n : 0);
            if (sec.req || sec.resp)
                printf("%u requests, %u answers, response time %.3f ms, %.2f Mbit/s, %u resent\n",
                       sec.req, sec.resp, sec.rt_n ? sec.rt_sum / 1000.0 / sec.rt_n : 0,
                       (sec.up + sec.down) * 8 / 1e6, sec.resent);
            fflush(stdout);
            send_window(line);
            memset(&sec, 0, sizeof sec);
            next_report = t + 1000000;
        }
    }
}
