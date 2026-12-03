/* net_compat.h - hides the small differences between Winsock and POSIX sockets.
 *
 *   Topic            Linux (POSIX)          Windows (Winsock)
 *   start-up         none                   WSAStartup / WSACleanup
 *   socket type      int                    SOCKET (unsigned)
 *   close            close()                closesocket()
 *   errors           errno                  WSAGetLastError()
 *   ICMP unreachable ignored (unconnected)  recvfrom() fails with WSAECONNRESET
 */
#ifndef NM_NET_COMPAT_H
#define NM_NET_COMPAT_H

#ifdef _WIN32
#  ifndef _WIN32_WINNT
#    define _WIN32_WINNT 0x0600   /* Vista+: inet_ntop, getaddrinfo */
#  endif
#  include <winsock2.h>
#  include <ws2tcpip.h>
#  include <windows.h>
   typedef SOCKET nm_socket;
   typedef int    nm_socklen;
#  define NM_INVALID_SOCKET INVALID_SOCKET
#  define nm_close          closesocket
#  define nm_errno()        WSAGetLastError()
#  define NM_EWOULDBLOCK    WSAEWOULDBLOCK
#  define NM_ECONNRESET     WSAECONNRESET
#  ifndef SIO_UDP_CONNRESET
#    define SIO_UDP_CONNRESET _WSAIOW(IOC_VENDOR, 12)
#  endif
#else
#  include <sys/types.h>
#  include <sys/socket.h>
#  include <sys/select.h>
#  include <netinet/in.h>
#  include <arpa/inet.h>
#  include <netdb.h>
#  include <unistd.h>
#  include <fcntl.h>
#  include <errno.h>
   typedef int       nm_socket;
   typedef socklen_t nm_socklen;
#  define NM_INVALID_SOCKET (-1)
#  define nm_close          close
#  define nm_errno()        errno
#  define NM_EWOULDBLOCK    EWOULDBLOCK
#  define NM_ECONNRESET     ECONNREFUSED
#endif

/* Call once at start-up. Returns 0 on success. */
static inline int nm_net_init(void)
{
#ifdef _WIN32
    WSADATA wsa;
    return WSAStartup(MAKEWORD(2, 2), &wsa) == 0 ? 0 : -1;
#else
    return 0;
#endif
}

static inline void nm_net_cleanup(void)
{
#ifdef _WIN32
    WSACleanup();
#endif
}

static inline int nm_set_nonblocking(nm_socket s)
{
#ifdef _WIN32
    u_long on = 1;
    return ioctlsocket(s, FIONBIO, &on) == 0 ? 0 : -1;
#else
    int flags = fcntl(s, F_GETFL, 0);
    return (flags >= 0 && fcntl(s, F_SETFL, flags | O_NONBLOCK) == 0) ? 0 : -1;
#endif
}

/* Windows reports an earlier ICMP "port unreachable" as a WSAECONNRESET error on the
 * next recvfrom(). For a UDP echo tool that is noise, so switch it off. No-op on Linux. */
static inline void nm_disable_connreset(nm_socket s)
{
#ifdef _WIN32
    BOOL off = FALSE;
    DWORD ret = 0;
    WSAIoctl(s, SIO_UDP_CONNRESET, &off, sizeof off, NULL, 0, &ret, NULL, NULL);
#else
    (void)s;
#endif
}

/* Larger buffers absorb bursts at high packet rates. */
static inline void nm_set_buffers(nm_socket s, int bytes)
{
    setsockopt(s, SOL_SOCKET, SO_RCVBUF, (const char *)&bytes, sizeof bytes);
    setsockopt(s, SOL_SOCKET, SO_SNDBUF, (const char *)&bytes, sizeof bytes);
}

#endif /* NM_NET_COMPAT_H */
