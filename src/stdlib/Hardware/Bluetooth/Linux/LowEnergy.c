#include "../LE.h"
#include "../Posix/LEPoll.h"
#include "BluetoothSockets.h"
#include <endian.h>
#include <stdio.h>
#include <stdlib.h>

typedef struct {
    int fd;
    unsigned char *received;
    size_t offset, length;
} Endpoint;

static long long take(int fd) {
    if (fd < 0) return -1;
    Endpoint *entry = calloc(1, sizeof(*entry));
    if (!entry) { close(fd); return -1; }
    entry->fd = fd;
    return (long long)(intptr_t)entry;
}

void btrcLEClose(long long handle) {
    Endpoint *entry = (Endpoint *)(intptr_t)handle;
    close(entry->fd); free(entry->received); free(entry);
}

static int bound(int encryption, int psm) {
    int fd = btrcL2CAPSocket();
    if (fd < 0) return -1;
    struct BtrcBluetoothSecurity security = {.level = encryption ? 2 : 1};
    struct BtrcL2CAPAddress local = {.family = AF_BLUETOOTH, .addressType = 1, .psm = htole16((uint16_t)psm)};
    if (setsockopt(fd, BTRC_SOL_BLUETOOTH, BTRC_BT_SECURITY, &security, sizeof(security)) ||
        bind(fd, (struct sockaddr *)&local, sizeof(local))) { close(fd); return -1; }
    return fd;
}

int btrcLEAvailable(void) {
    int fd = bound(0, 0);
    if (fd < 0) return 0;
    close(fd); return 1;
}

long long btrcLEConnect(const char *peer, int psm, int encryption, int timeout) {
    struct BtrcL2CAPAddress remote = {.family = AF_BLUETOOTH, .psm = htole16((uint16_t)psm)};
    if (!strncmp(peer, "public/", 7)) remote.addressType = 1;
    else if (!strncmp(peer, "random/", 7)) remote.addressType = 2;
    else return -1;
    const char *text = peer + 7;
    if (strlen(text) != 17) return -1;
    for (int n = 0; n < 6; ++n) {
        char hex[] = {text[n * 3], text[n * 3 + 1], 0};
        if (strspn(hex, "0123456789abcdefABCDEF") != 2 || (n < 5 && text[n * 3 + 2] != ':')) return -1;
        remote.address[5 - n] = (uint8_t)strtoul(hex, NULL, 16);
    }
    int fd = bound(encryption, 0);
    if (fd < 0) return -1;
    if (connect(fd, (struct sockaddr *)&remote, sizeof(remote)) < 0) {
        if (errno != EINPROGRESS || leWait(fd, POLLOUT, timeout) <= 0 || btrcL2CAPError(fd)) { close(fd); return -1; }
    }
    return take(fd);
}

long long btrcLEListen(int encryption, int timeout, int *assigned) {
    (void)timeout;
    int fd = bound(encryption, 0);
    if (fd < 0) return -1;
    struct BtrcL2CAPAddress address = {0};
    socklen_t length = sizeof(address);
    if (listen(fd, 4) || getsockname(fd, (struct sockaddr *)&address, &length)) { close(fd); return -1; }
    *assigned = le16toh(address.psm);
    return take(fd);
}

long long btrcLEAccept(long long handle, int timeout) {
    Endpoint *entry = (Endpoint *)(intptr_t)handle;
    if (leWait(entry->fd, POLLIN, timeout) <= 0) return -1;
    return take(accept4(entry->fd, NULL, NULL, SOCK_NONBLOCK | SOCK_CLOEXEC));
}

char *btrcLEPeer(long long handle) {
    Endpoint *entry = (Endpoint *)(intptr_t)handle;
    struct BtrcL2CAPAddress address = {0};
    socklen_t length = sizeof(address);
    if (getpeername(entry->fd, (struct sockaddr *)&address, &length)) return NULL;
    char *name = malloc(25);
    uint8_t *b = address.address;
    if (name) snprintf(name, 25, "%s/%02X:%02X:%02X:%02X:%02X:%02X", address.addressType == 2 ? "random" : "public",
                       b[5], b[4], b[3], b[2], b[1], b[0]);
    return name;
}

int btrcLERead(long long handle, unsigned char *data, int capacity, int timeout) {
    Endpoint *entry = (Endpoint *)(intptr_t)handle;
    if (entry->offset == entry->length) {
        int ready = leWait(entry->fd, POLLIN, timeout);
        if (ready <= 0) return ready == 0 ? -1 : -2;
        if (!entry->received) entry->received = malloc(65535);
        if (!entry->received) return -2;
        ssize_t n = recv(entry->fd, entry->received, 65535, 0);
        if (n < 0) return errno == EAGAIN || errno == EINTR ? -1 : -2;
        if (n == 0) return 0;
        entry->length = (size_t)n; entry->offset = 0;
    }
    size_t n = entry->length - entry->offset;
    if (n > (size_t)capacity) n = (size_t)capacity;
    memcpy(data, entry->received + entry->offset, n);
    entry->offset += n;
    return (int)n;
}

int btrcLEWrite(long long handle, unsigned char *data, int length, int timeout) {
    Endpoint *entry = (Endpoint *)(intptr_t)handle;
    int ready = leWait(entry->fd, POLLOUT, timeout);
    if (ready <= 0) return ready == 0 ? -1 : -2;
    /* BT_SNDMTU is the negotiated outgoing LE SDU size. */
    uint16_t mtu = 0;
    socklen_t size = sizeof(mtu);
    if (!getsockopt(entry->fd, BTRC_SOL_BLUETOOTH, 12, &mtu, &size) && mtu && length > mtu) length = mtu;
    ssize_t n = send(entry->fd, data, (size_t)length, MSG_NOSIGNAL);
    return n >= 0 ? (int)n : errno == EAGAIN || errno == EINTR ? -1 : -2;
}
