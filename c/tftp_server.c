#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>

#ifdef _WIN32
#  include <winsock2.h>
#  include <ws2tcpip.h>
#  include <direct.h>
#  include <windows.h>
   typedef int socklen_t;
#  define make_dir(d) _mkdir(d)
#else
#  include <arpa/inet.h>
#  include <dirent.h>
#  include <netinet/in.h>
#  include <sys/select.h>
#  include <sys/socket.h>
#  include <sys/stat.h>
#  include <sys/time.h>
#  include <unistd.h>
   typedef int SOCKET;
#  define closesocket close
#  define make_dir(d) mkdir(d, 0755)
#endif

#define TFTP_PORT    69
#define LIST_PORT    5006
#define BLOCK        512
#define FOLDER       "shared"

enum { RRQ = 1, WRQ = 2, DATA = 3, ACK = 4, ERR = 5 };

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

static SOCKET open_udp(int port)
{
    SOCKET s = socket(AF_INET, SOCK_DGRAM, 0);
    struct sockaddr_in me;
    memset(&me, 0, sizeof me);
    me.sin_family = AF_INET;
    me.sin_addr.s_addr = htonl(INADDR_ANY);
    me.sin_port = htons((uint16_t)port);
    if (bind(s, (struct sockaddr *)&me, sizeof me) != 0) {
        printf("bind() to UDP port %d failed (already in use?)\n", port);
        exit(1);
    }
    return s;
}

static struct {
    int active, upload;
    struct sockaddr_in peer;
    FILE *f;
    char name[256];
    uint16_t block;
    uint8_t last[4 + BLOCK];
    int last_len, tries;
    uint64_t last_sent_us;
} t;

static SOCKET s69, smon;

static int list_files(char *out, int cap)
{
    int n = snprintf(out, cap, "FILES");
#ifdef _WIN32
    WIN32_FIND_DATAA d;
    HANDLE h = FindFirstFileA(FOLDER "\\*", &d);
    if (h != INVALID_HANDLE_VALUE) {
        do {
            if (!(d.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) && n < cap - 260)
                n += snprintf(out + n, cap - n, "\n%s|%llu", d.cFileName,
                              ((unsigned long long)d.nFileSizeHigh << 32) | d.nFileSizeLow);
        } while (FindNextFileA(h, &d));
        FindClose(h);
    }
#else
    DIR *dir = opendir(FOLDER);
    struct dirent *e;
    while (dir && (e = readdir(dir)) != NULL) {
        char p[600];
        struct stat st;
        snprintf(p, sizeof p, FOLDER "/%s", e->d_name);
        if (e->d_name[0] != '.' && stat(p, &st) == 0 && S_ISREG(st.st_mode) && n < cap - 260)
            n += snprintf(out + n, cap - n, "\n%s|%llu", e->d_name, (unsigned long long)st.st_size);
    }
    if (dir) closedir(dir);
#endif
    return n;
}

static void send_last(void)
{
    t.last_sent_us = now_us();
    sendto(s69, (const char *)t.last, t.last_len, 0, (struct sockaddr *)&t.peer, sizeof t.peer);
}

static void send_ack(uint16_t block)
{
    t.last[0] = 0; t.last[1] = ACK; t.last[2] = block >> 8; t.last[3] = block & 0xFF;
    t.last_len = 4;
    send_last();
}

static void send_error(struct sockaddr_in *to, const char *msg)
{
    uint8_t p[128] = { 0, ERR, 0, 0 };
    int n = snprintf((char *)p + 4, sizeof p - 4, "%s", msg) + 5;
    sendto(s69, (const char *)p, n, 0, (struct sockaddr *)to, sizeof *to);
}

static void send_block(void)
{
    t.block++;
    int n = (int)fread(t.last + 4, 1, BLOCK, t.f);
    t.last[0] = 0; t.last[1] = DATA; t.last[2] = t.block >> 8; t.last[3] = t.block & 0xFF;
    t.last_len = 4 + n;
    send_last();
}

static void finish(const char *how)
{
    if (t.f) fclose(t.f);
    t.f = NULL;
    printf("%s '%s'\n", how, t.name);
    fflush(stdout);
    t.active = 0;
}

static void start(int op, const uint8_t *p, int n, struct sockaddr_in *from)
{
    const char *name = (const char *)p + 2;
    if (n < 4 || !memchr(name, 0, n - 2)) return;
    if (t.active) { send_error(from, "server busy, try again"); return; }
    const char *base = name;
    for (const char *c = name; *c; c++) if (*c == '/' || *c == '\\' || *c == ':') base = c + 1;
    if (!*base || base[0] == '.' || strlen(base) > 200) { send_error(from, "bad file name"); return; }

    char path[300];
    snprintf(path, sizeof path, FOLDER "/%s", base);
    memset(&t, 0, sizeof t);
    t.f = fopen(path, op == WRQ ? "wb" : "rb");
    if (!t.f) { send_error(from, op == WRQ ? "cannot create file" : "file not found"); return; }
    t.active = 1;
    t.upload = op == WRQ;
    t.peer = *from;
    snprintf(t.name, sizeof t.name, "%s", base);
    printf("%s %s '%s'\n", inet_ntoa(from->sin_addr), t.upload ? "uploads" : "downloads", base);
    if (t.upload) send_ack(0); else send_block();
}

static void on_packet(const uint8_t *p, int n, struct sockaddr_in *from)
{
    int op = n >= 2 ? p[1] : 0;
    if (op == WRQ || op == RRQ) { start(op, p, n, from); return; }
    if (!t.active || from->sin_addr.s_addr != t.peer.sin_addr.s_addr || from->sin_port != t.peer.sin_port) return;
    uint16_t block = n >= 4 ? (uint16_t)(p[2] << 8 | p[3]) : 0;

    if (op == DATA && t.upload) {
        if (block == (uint16_t)(t.block + 1)) {
            fwrite(p + 4, 1, n - 4, t.f);
            t.block = block;
            t.tries = 0;
            send_ack(block);
            if (n - 4 < BLOCK) finish("done");
        } else if (block == t.block) {
            send_last();
        }
    } else if (op == ACK && !t.upload && block == t.block) {
        t.tries = 0;
        if (t.last_len - 4 < BLOCK) finish("done"); else send_block();
    } else if (op == ERR) {
        finish("failed");
    }
}

int main(void)
{
#ifdef _WIN32
    WSADATA w;
    WSAStartup(MAKEWORD(2, 2), &w);
#endif
    make_dir(FOLDER);
    s69 = open_udp(TFTP_PORT);
    smon = open_udp(LIST_PORT);
    printf("TFTP server on UDP %d, files in ./%s/, file list on UDP %d\n", TFTP_PORT, FOLDER, LIST_PORT);
    fflush(stdout);

    uint8_t buf[1024];
    for (;;) {

        fd_set set;
        FD_ZERO(&set);
        FD_SET(s69, &set);
        FD_SET(smon, &set);
        struct timeval tv = { 0, 100000 };
        int maxfd = (int)(s69 > smon ? s69 : smon);
        if (select(maxfd + 1, &set, NULL, NULL, &tv) > 0) {
            struct sockaddr_in from;
            socklen_t flen = sizeof from;
            if (FD_ISSET(s69, &set)) {
                int n = (int)recvfrom(s69, (char *)buf, sizeof buf, 0, (struct sockaddr *)&from, &flen);
                if (n > 0) on_packet(buf, n, &from);
            }
            if (FD_ISSET(smon, &set)) {
                flen = sizeof from;
                int n = (int)recvfrom(smon, (char *)buf, sizeof buf, 0, (struct sockaddr *)&from, &flen);
                if (n == 4 && memcmp(buf, "LIST", 4) == 0) {
                    char list[1400];
                    int len = list_files(list, sizeof list);
                    sendto(smon, list, len, 0, (struct sockaddr *)&from, flen);
                }
            }
        }
        uint64_t now = now_us();
        if (t.active && now - t.last_sent_us > 1000000) {
            if (++t.tries > 5) { printf("client stopped answering\n"); finish("failed"); }
            else send_last();
        }
    }
}
