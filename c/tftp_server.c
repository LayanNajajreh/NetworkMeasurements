#include "net_common.h"
#ifdef _WIN32
#include <direct.h>
#define make_dir(d) _mkdir(d)
#else
#include <dirent.h>
#include <sys/stat.h>
#define make_dir(d) mkdir(d,0755)
#endif
#define BLOCK 512
#define FOLDER "shared"
enum { RRQ=1, WRQ=2, DATA=3, ACK=4, ERR=5 };

static struct {
    int active, upload;
    int request_len; uint8_t request[1024];
    struct sockaddr_in peer;
    FILE *f;
    char name[256];
    uint16_t block;
    uint8_t last[4 + BLOCK];
    int last_len, tries;
    uint64_t last_sent_us;
} t;

static SOCKET s69, smon;
static struct { int valid; struct sockaddr_in peer; uint16_t block; uint64_t until; } completed;
static void send_completed_ack(struct sockaddr_in *peer) {
    uint8_t ack[4]={0,ACK,(uint8_t)(completed.block>>8),(uint8_t)completed.block};
    sendto(s69,(const char *)ack,4,0,(struct sockaddr *)peer,sizeof *peer);
}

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
    if (ferror(t.f)) { send_error(&t.peer,"file read failed"); fclose(t.f);t.f=NULL;t.active=0;return; }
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
    const uint8_t *mode=(const uint8_t *)memchr(name,0,n-2)+1;
    const uint8_t *mode_end=mode<p+n?memchr(mode,0,(size_t)(p+n-mode)):NULL;
    if (!mode_end || mode_end!=p+n-1 || mode_end-mode!=5 ||
        !((mode[0]=='o'||mode[0]=='O') && (mode[1]=='c'||mode[1]=='C') &&
          (mode[2]=='t'||mode[2]=='T') && (mode[3]=='e'||mode[3]=='E') &&
          (mode[4]=='t'||mode[4]=='T'))) { send_error(from,"only octet mode without options is supported"); return; }
    if (t.active) {
        if (same_peer(from,&t.peer) && t.block==(uint16_t)(t.upload?0:1) &&
            n==t.request_len && !memcmp(p,t.request,(size_t)n)) send_last();
        else send_error(from,"server busy, try again");
        return;
    }
    const char *base = name;
    for (const char *c = name; *c; c++) if (*c == '/' || *c == '\\' || *c == ':') base = c + 1;
    if (!*base || base[0] == '.' || strlen(base) > 200) { send_error(from, "bad file name"); return; }

    char path[300];
    snprintf(path, sizeof path, FOLDER "/%s", base);
    memset(&t, 0, sizeof t);
    t.f = fopen(path, op == WRQ ? "wb" : "rb");
    if (!t.f) { send_error(from, op == WRQ ? "cannot create file" : "file not found"); return; }
    t.active = 1;
    t.request_len=n; memcpy(t.request,p,(size_t)n);
    t.upload = op == WRQ;
    t.peer = *from;
    snprintf(t.name, sizeof t.name, "%s", base);
    printf("%s %s '%s'\n", inet_ntoa(from->sin_addr), t.upload ? "uploads" : "downloads", base);
    if (t.upload) send_ack(0); else send_block();
}

static void on_packet(const uint8_t *p, int n, struct sockaddr_in *from)
{
    if (n<2 || p[0]!=0) return;
    int op=p[1];
    if ((op==DATA && (n<4 || n>4+BLOCK)) || (op==ACK && n!=4) || (op==ERR && n<5)) return;
    if (op!=RRQ && op!=WRQ && op!=DATA && op!=ACK && op!=ERR) return;
    if (op==DATA && !t.active && completed.valid && now_us()<completed.until &&
        same_peer(from,&completed.peer) && n>=4 && n<4+BLOCK &&
        (uint16_t)(p[2]*256+p[3])==completed.block) { send_completed_ack(from); return; }
    if (op == WRQ || op == RRQ) { start(op, p, n, from); return; }
    if (!t.active || from->sin_addr.s_addr != t.peer.sin_addr.s_addr || from->sin_port != t.peer.sin_port) return;
    uint16_t block = n >= 4 ? (uint16_t)(p[2] << 8 | p[3]) : 0;

    if (op == DATA && t.upload) {
        if (block == (uint16_t)(t.block + 1)) {
            if (fwrite(p+4,1,(size_t)n-4,t.f)!=(size_t)n-4) {
                send_error(from,"file write failed"); finish("failed"); return;
            }
            if (n-4<BLOCK && fflush(t.f)!=0) {
                send_error(from,"file flush failed");finish("failed");return;
            }
            t.block = block;
            t.tries = 0;
            send_ack(block);
            if (n-4<BLOCK) {
                completed.valid=1;completed.peer=*from;completed.block=block;
                completed.until=now_us()+10000000;finish("done");
            }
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

int main(int argc, char **argv)
{
    int port=argc>1?parse_port(argv[1]):69;
    int list_port=argc>2?parse_port(argv[2]):5006;
    if(argc>3 || port<0 || list_port<0 || port==list_port) {
        fprintf(stderr,"usage: tftp_server [transfer port] [list port]\n");return 1;
    }
    if(!net_init())return 1;
    make_dir(FOLDER);
    s69 = open_udp(port);
    smon = open_udp(list_port);
    printf("TFTP server on UDP %d, files in ./%s/, file list on UDP %d\n", port, FOLDER, list_port);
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
