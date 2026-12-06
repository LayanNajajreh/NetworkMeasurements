#ifndef NET_COMMON_H
#define NET_COMMON_H
#ifndef _WIN32
#define _POSIX_C_SOURCE 200809L
#endif
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <errno.h>
#ifdef _WIN32
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
typedef int socklen_t;
#else
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/select.h>
#include <sys/socket.h>
#include <time.h>
#include <unistd.h>
typedef int SOCKET;
#define INVALID_SOCKET (-1)
#define SOCKET_ERROR (-1)
#define closesocket close
#endif
static uint64_t now_us(void) {
#ifdef _WIN32
    static LARGE_INTEGER f; LARGE_INTEGER c;
    if (!f.QuadPart) QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&c);
    return (uint64_t)(c.QuadPart / f.QuadPart) * 1000000 +
           (uint64_t)((c.QuadPart % f.QuadPart) * 1000000 / f.QuadPart);
#else
    struct timespec ts; clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000000 + (uint64_t)ts.tv_nsec / 1000;
#endif
}
static int parse_port(const char *text) {
    char *end; errno = 0; long n = strtol(text, &end, 10);
    if (errno || !*text || *end || n < 1 || n > 65535) return -1;
    return (int)n;
}
static int same_peer(const struct sockaddr_in *a, const struct sockaddr_in *b) {
    return a->sin_addr.s_addr == b->sin_addr.s_addr && a->sin_port == b->sin_port;
}
static SOCKET open_udp(int port) {
    SOCKET fd = socket(AF_INET, SOCK_DGRAM, 0);
    if (fd == INVALID_SOCKET) { fprintf(stderr, "socket() failed\n"); exit(1); }
#ifdef _WIN32
    BOOL yes = TRUE;
    if (setsockopt(fd, SOL_SOCKET, SO_EXCLUSIVEADDRUSE, (const char *)&yes, sizeof yes) == SOCKET_ERROR) {
        fprintf(stderr, "exclusive UDP bind setup failed\n"); closesocket(fd); exit(1);
    }
#endif
    struct sockaddr_in me = {0}; me.sin_family = AF_INET;
    me.sin_addr.s_addr = htonl(INADDR_ANY); me.sin_port = htons((uint16_t)port);
    if (bind(fd, (struct sockaddr *)&me, sizeof me) == SOCKET_ERROR) {
        fprintf(stderr, "bind() to UDP port %d failed; check for another listener (including WDSServer)\n", port);
        closesocket(fd); exit(1);
    }
    return fd;
}
static int net_init(void) {
#ifdef _WIN32
    WSADATA w; return WSAStartup(MAKEWORD(2,2), &w) == 0;
#else
    return 1;
#endif
}
#endif
