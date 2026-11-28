#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2bth.h>
#include <stdint.h>
#include <stdlib.h>
#include "RFCOMM.h"

typedef struct { SOCKET socket; } Channel;

static SOCKET createSocket(int secure) {
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa)) return INVALID_SOCKET;
    SOCKET s = socket(AF_BTH, SOCK_STREAM, BTHPROTO_RFCOMM);
    if (s == INVALID_SOCKET) { WSACleanup(); return s; }
    u_long nonblocking = 1;
    BOOL enable = TRUE;
    if (ioctlsocket(s, FIONBIO, &nonblocking) ||
        (secure && (setsockopt(s, SOL_RFCOMM, SO_BTH_AUTHENTICATE, (const char *)&enable, sizeof(enable)) ||
                    setsockopt(s, SOL_RFCOMM, SO_BTH_ENCRYPT, (const char *)&enable, sizeof(enable))))) {
        closesocket(s); WSACleanup(); return INVALID_SOCKET;
    }
    return s;
}

static long long take(SOCKET s) {
    Channel *channel = malloc(sizeof(*channel));
    if (!channel) { closesocket(s); WSACleanup(); return -1; }
    channel->socket = s;
    return (long long)(intptr_t)channel;
}

int btrcRFCOMMAvailable(void) {
    SOCKET s = createSocket(0);
    if (s == INVALID_SOCKET) return 0;
    closesocket(s); WSACleanup(); return 1;
}

static int ready(SOCKET s, int writing, int timeout) {
    ULONGLONG end = GetTickCount64() + (DWORD)timeout;
    for (;;) {
        ULONGLONG now = GetTickCount64();
        int left = end > now ? (int)(end - now) : 0;
        struct timeval tv = {.tv_sec = left / 1000, .tv_usec = (left % 1000) * 1000};
        fd_set wait, failed;
        FD_ZERO(&wait); FD_SET(s, &wait);
        FD_ZERO(&failed); FD_SET(s, &failed);
        int n = select(0, writing ? NULL : &wait, writing ? &wait : NULL, &failed, &tv);
        if (n >= 0) return FD_ISSET(s, &failed) ? -1 : n;
        if (WSAGetLastError() != WSAEINTR) return -1;
    }
}

long long btrcRFCOMMConnect(unsigned char *peer, int port, int secure, int timeout) {
    SOCKET s = createSocket(secure);
    if (s == INVALID_SOCKET) return -1;
    SOCKADDR_BTH remote = {.addressFamily = AF_BTH, .port = (ULONG)port};
    for (int i = 0; i < 6; ++i) remote.btAddr |= (BTH_ADDR)peer[i] << (8 * i);
    if (connect(s, (SOCKADDR *)&remote, sizeof(remote)) == SOCKET_ERROR) {
        int error = WSAGetLastError(), size = sizeof(error);
        if ((error != WSAEWOULDBLOCK && error != WSAEINPROGRESS) || ready(s, 1, timeout) <= 0 ||
            getsockopt(s, SOL_SOCKET, SO_ERROR, (char *)&error, &size) || error) {
            closesocket(s); WSACleanup(); return -1;
        }
    }
    return take(s);
}

long long btrcRFCOMMListen(int port, int secure, int *assigned) {
    SOCKET s = createSocket(secure);
    if (s == INVALID_SOCKET) return -1;
    SOCKADDR_BTH local = {.addressFamily = AF_BTH, .port = port ? (ULONG)port : BT_PORT_ANY};
    int size = sizeof(local);
    if (bind(s, (SOCKADDR *)&local, size) || listen(s, 4) || getsockname(s, (SOCKADDR *)&local, &size)) {
        closesocket(s); WSACleanup(); return -1;
    }
    *assigned = (int)local.port;
    return take(s);
}

long long btrcRFCOMMAccept(long long listener, unsigned char *peer, int timeout) {
    SOCKET server = ((Channel *)(intptr_t)listener)->socket;
    if (ready(server, 0, timeout) <= 0) return -1;
    SOCKADDR_BTH remote = {0};
    int size = sizeof(remote);
    SOCKET s = accept(server, (SOCKADDR *)&remote, &size);
    if (s == INVALID_SOCKET) return -1;
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa)) { closesocket(s); return -1; }
    for (int i = 0; i < 6; ++i) peer[i] = (unsigned char)(remote.btAddr >> (8 * i));
    return take(s);
}

static int transfer(long long handle, unsigned char *data, int size, int timeout, int writing) {
    SOCKET s = ((Channel *)(intptr_t)handle)->socket;
    int n = ready(s, writing, timeout);
    if (n <= 0) return n == 0 ? -1 : -2;
    n = writing ? send(s, (const char *)data, size, 0) : recv(s, (char *)data, size, 0);
    return n >= 0 ? n : WSAGetLastError() == WSAEWOULDBLOCK ? -1 : -2;
}

int btrcRFCOMMRead(long long channel, unsigned char *data, int size, int timeout) {
    return transfer(channel, data, size, timeout, 0);
}
int btrcRFCOMMWrite(long long channel, unsigned char *data, int size, int timeout) {
    return transfer(channel, data, size, timeout, 1);
}
void btrcRFCOMMClose(long long handle) {
    Channel *channel = (Channel *)(intptr_t)handle;
    closesocket(channel->socket); free(channel); WSACleanup();
}
