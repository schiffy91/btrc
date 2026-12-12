/* RealtimeKit over the D-Bus wire protocol: EXTERNAL authentication, Hello,
 * two property reads and one MakeThreadRealtime call per thread. Each call
 * waits at most a second for its reply. The messages are written and read in
 * the machine's byte order; a reply in the other order fails the request. */

#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include "RealtimeKit.h"

#include <errno.h>
#include <poll.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#define MESSAGE_LIMIT 65536u
#define REPLY_MILLISECONDS 1000

typedef struct WireBuffer {
    unsigned char data[1024];
    size_t length;
    int failed;
} WireBuffer;

static void putByte(WireBuffer *buffer, unsigned int value) {
    if (buffer->length >= sizeof buffer->data) {
        buffer->failed = 1;
        return;
    }
    buffer->data[buffer->length++] = (unsigned char)value;
}

static void putAlign(WireBuffer *buffer, size_t alignment) {
    while (buffer->length % alignment != 0u) { putByte(buffer, 0u); }
}

static void putBytes(WireBuffer *buffer, const void *bytes, size_t length) {
    if (length > sizeof buffer->data - buffer->length) {
        buffer->failed = 1;
        return;
    }
    memcpy(buffer->data + buffer->length, bytes, length);
    buffer->length += length;
}

static void putU32(WireBuffer *buffer, uint32_t value) {
    putAlign(buffer, 4u);
    putBytes(buffer, &value, sizeof value);
}

static void putU64(WireBuffer *buffer, uint64_t value) {
    putAlign(buffer, 8u);
    putBytes(buffer, &value, sizeof value);
}

/* 's' and 'o': a 32-bit length, the bytes and a nul. */
static void putString(WireBuffer *buffer, const char *text) {
    size_t length = strlen(text);
    putU32(buffer, (uint32_t)length);
    putBytes(buffer, text, length + 1u);
}

/* 'g': an 8-bit length, the bytes and a nul. */
static void putSignature(WireBuffer *buffer, const char *signature) {
    size_t length = strlen(signature);
    putByte(buffer, (unsigned int)length);
    putBytes(buffer, signature, length + 1u);
}

static void putField(WireBuffer *buffer, unsigned int code, const char *type, const char *value) {
    putAlign(buffer, 8u);
    putByte(buffer, code);
    putSignature(buffer, type);
    if (type[0] == 'g') {
        putSignature(buffer, value);
    } else {
        putString(buffer, value);
    }
}

static int machineLittleEndian(void) {
    uint32_t probe = 1u;
    unsigned char first;
    memcpy(&first, &probe, 1u);
    return first == 1u;
}

static int writeAll(int socketDescriptor, const void *bytes, size_t length) {
    const unsigned char *cursor = bytes;
    while (length > 0u) {
        ssize_t wrote = send(socketDescriptor, cursor, length, MSG_NOSIGNAL);
        if (wrote < 0 && errno == EINTR) { continue; }
        if (wrote <= 0) { return -1; }
        cursor += wrote;
        length -= (size_t)wrote;
    }
    return 0;
}

static int readAll(int socketDescriptor, void *bytes, size_t length) {
    unsigned char *cursor = bytes;
    while (length > 0u) {
        struct pollfd wait = {socketDescriptor, POLLIN, 0};
        int ready = poll(&wait, 1, REPLY_MILLISECONDS);
        if (ready < 0 && errno == EINTR) { continue; }
        if (ready <= 0) { return -1; }
        ssize_t got = recv(socketDescriptor, cursor, length, 0);
        if (got < 0 && errno == EINTR) { continue; }
        if (got <= 0) { return -1; }
        cursor += got;
        length -= (size_t)got;
    }
    return 0;
}

/* Sends a method call; `body` holds its arguments, already marshalled. */
static int sendCall(int socketDescriptor, uint32_t serial, const char *destination, const char *path, const char *interface,
                    const char *member, const char *signature, const WireBuffer *body) {
    WireBuffer message = {{0}, 0u, 0};
    putByte(&message, machineLittleEndian() ? (unsigned int)'l' : (unsigned int)'B');
    putByte(&message, 1u);
    putByte(&message, 0u);
    putByte(&message, 1u);
    putU32(&message, body != NULL ? (uint32_t)body->length : 0u);
    putU32(&message, serial);
    size_t fieldsAt = message.length;
    putU32(&message, 0u);
    size_t fieldsStart = message.length;
    putField(&message, 1u, "o", path);
    putField(&message, 2u, "s", interface);
    putField(&message, 3u, "s", member);
    putField(&message, 6u, "s", destination);
    if (signature != NULL) { putField(&message, 8u, "g", signature); }
    uint32_t fieldsLength = (uint32_t)(message.length - fieldsStart);
    memcpy(message.data + fieldsAt, &fieldsLength, sizeof fieldsLength);
    putAlign(&message, 8u);
    if (body != NULL) { putBytes(&message, body->data, body->length); }
    if (message.failed || (body != NULL && body->failed)) { return -1; }
    return writeAll(socketDescriptor, message.data, message.length);
}

static size_t alignedTo(size_t offset, size_t alignment) { return (offset + alignment - 1u) / alignment * alignment; }

/* Reads messages until the reply to `serial`. Returns 0 for a method return,
 * with its body copied to `body` (at most `capacity` bytes) and its length in
 * `bodyLength`, or -1 for an error reply or a failure. */
static int awaitReply(int socketDescriptor, uint32_t serial, unsigned char *body, size_t capacity, size_t *bodyLength) {
    unsigned char *message = malloc(MESSAGE_LIMIT);
    if (message == NULL) { return -1; }
    int result = -1;
    for (int attempts = 0; attempts < 64; attempts++) {
        if (readAll(socketDescriptor, message, 16u) != 0) { break; }
        if (message[0] != (machineLittleEndian() ? 'l' : 'B')) { break; }
        uint32_t messageBody;
        uint32_t fieldsLength;
        memcpy(&messageBody, message + 4, sizeof messageBody);
        memcpy(&fieldsLength, message + 12, sizeof fieldsLength);
        size_t headerEnd = alignedTo(16u + (size_t)fieldsLength, 8u);
        if (fieldsLength > MESSAGE_LIMIT || messageBody > MESSAGE_LIMIT || headerEnd + messageBody > MESSAGE_LIMIT) { break; }
        if (readAll(socketDescriptor, message + 16, headerEnd + messageBody - 16u) != 0) { break; }
        unsigned int type = message[1];
        uint32_t replySerial = 0u;
        size_t at = 16u;
        size_t fieldsEnd = 16u + fieldsLength;
        int malformed = 0;
        while (at < fieldsEnd && !malformed) {
            at = alignedTo(at, 8u);
            if (at + 3u > fieldsEnd) { break; }
            unsigned int code = message[at++];
            unsigned int signatureLength = message[at++];
            if (at + signatureLength + 1u > fieldsEnd) {
                malformed = 1;
                break;
            }
            char kind = (char)message[at];
            at += signatureLength + 1u;
            if (kind == 'u') {
                at = alignedTo(at, 4u);
                if (at + 4u > fieldsEnd) {
                    malformed = 1;
                    break;
                }
                uint32_t value;
                memcpy(&value, message + at, sizeof value);
                if (code == 5u) { replySerial = value; }
                at += 4u;
            } else if (kind == 's' || kind == 'o') {
                at = alignedTo(at, 4u);
                if (at + 4u > fieldsEnd) {
                    malformed = 1;
                    break;
                }
                uint32_t length;
                memcpy(&length, message + at, sizeof length);
                at += 4u + (size_t)length + 1u;
            } else if (kind == 'g') {
                at += (size_t)message[at] + 2u;
            } else {
                malformed = 1;
            }
        }
        if (malformed) { break; }
        if ((type != 2u && type != 3u) || replySerial != serial) { continue; }
        if (type == 3u) { break; }
        size_t copy = messageBody < capacity ? messageBody : capacity;
        if (body != NULL) { memcpy(body, message + headerEnd, copy); }
        if (bodyLength != NULL) { *bodyLength = copy; }
        result = 0;
        break;
    }
    free(message);
    return result;
}

static int busSocket(void) {
    char path[108] = "/run/dbus/system_bus_socket";
    const char *address = getenv("DBUS_SYSTEM_BUS_ADDRESS");
    if (address != NULL && strncmp(address, "unix:path=", 10) == 0) {
        size_t length = strcspn(address + 10, ",;");
        if (length > 0u && length < sizeof path) {
            memcpy(path, address + 10, length);
            path[length] = '\0';
        }
    }
    int socketDescriptor = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (socketDescriptor < 0) { return -1; }
    struct sockaddr_un target;
    memset(&target, 0, sizeof target);
    target.sun_family = AF_UNIX;
    memcpy(target.sun_path, path, strlen(path) + 1u);
    if (connect(socketDescriptor, (const struct sockaddr *)&target, sizeof target) != 0) {
        close(socketDescriptor);
        return -1;
    }
    /* EXTERNAL: the user id in decimal, hex-encoded. */
    char uid[32];
    char line[128];
    snprintf(uid, sizeof uid, "%lu", (unsigned long)getuid());
    size_t length = 0u;
    line[length++] = '\0';
    length += (size_t)snprintf(line + length, sizeof line - length, "AUTH EXTERNAL ");
    for (const char *c = uid; *c != '\0' && length + 4u < sizeof line; c++) {
        length += (size_t)snprintf(line + length, sizeof line - length, "%02x", (unsigned int)(unsigned char)*c);
    }
    length += (size_t)snprintf(line + length, sizeof line - length, "\r\n");
    char reply[256];
    size_t got = 0u;
    if (writeAll(socketDescriptor, line, length) != 0) {
        close(socketDescriptor);
        return -1;
    }
    while (got + 1u < sizeof reply) {
        if (readAll(socketDescriptor, reply + got, 1u) != 0) { break; }
        got++;
        if (got >= 2u && reply[got - 2u] == '\r' && reply[got - 1u] == '\n') { break; }
    }
    reply[got] = '\0';
    if (strncmp(reply, "OK ", 3) != 0 || writeAll(socketDescriptor, "BEGIN\r\n", 7u) != 0) {
        close(socketDescriptor);
        return -1;
    }
    return socketDescriptor;
}

static const char *const KIT = "org.freedesktop.RealtimeKit1";
static const char *const KIT_PATH = "/org/freedesktop/RealtimeKit1";

/* Reads one integer property of RealtimeKit ('i' or 'x' in a variant). */
static int readProperty(int socketDescriptor, uint32_t serial, const char *name, long long *value) {
    WireBuffer body = {{0}, 0u, 0};
    putString(&body, KIT);
    putString(&body, name);
    if (sendCall(socketDescriptor, serial, KIT, KIT_PATH, "org.freedesktop.DBus.Properties", "Get", "ss", &body) != 0) { return -1; }
    unsigned char reply[64];
    size_t length = 0u;
    if (awaitReply(socketDescriptor, serial, reply, sizeof reply, &length) != 0 || length < 4u) { return -1; }
    unsigned int signatureLength = reply[0];
    if (signatureLength != 1u) { return -1; }
    char kind = (char)reply[1];
    size_t at = 3u;
    if (kind == 'i') {
        at = alignedTo(at, 4u);
        if (at + 4u > length) { return -1; }
        int32_t number;
        memcpy(&number, reply + at, sizeof number);
        *value = number;
        return 0;
    }
    if (kind == 'x') {
        at = alignedTo(at, 8u);
        if (at + 8u > length) { return -1; }
        int64_t number;
        memcpy(&number, reply + at, sizeof number);
        *value = (long long)number;
        return 0;
    }
    return -1;
}

int btrcRealtimeKitPromote(const int *threadIds, int count, int priority, int *promoted) {
    if (threadIds == NULL || promoted == NULL || count <= 0) { return 0; }
    /* Threads that already have realtime scheduling need nothing, and asking
     * would lower the process's RLIMIT_RTTIME for no reason. */
    int wanted = 0;
    for (int i = 0; i < count; i++) {
        if (!promoted[i] && threadIds[i] > 0) { wanted++; }
    }
    if (wanted == 0) { return 0; }
    int socketDescriptor = busSocket();
    if (socketDescriptor < 0) { return 0; }
    uint32_t serial = 1u;
    int granted = 0;
    if (sendCall(socketDescriptor, serial, "org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus", "Hello", NULL,
                 NULL) != 0 ||
        awaitReply(socketDescriptor, serial, NULL, 0u, NULL) != 0) {
        close(socketDescriptor);
        return 0;
    }
    long long maximumPriority = 0;
    long long rttimeMaximum = 0;
    if (readProperty(socketDescriptor, ++serial, "MaxRealtimePriority", &maximumPriority) != 0 ||
        readProperty(socketDescriptor, ++serial, "RTTimeUSecMax", &rttimeMaximum) != 0 || maximumPriority <= 0 ||
        rttimeMaximum <= 0) {
        close(socketDescriptor);
        return 0;
    }
    struct rlimit limit;
    if (getrlimit(RLIMIT_RTTIME, &limit) != 0) {
        close(socketDescriptor);
        return 0;
    }
    if (limit.rlim_max == RLIM_INFINITY || limit.rlim_max > (rlim_t)rttimeMaximum) {
        /* The soft limit stays below the hard one, so a thread that overruns
         * gets SIGXCPU, which the pool handles by demoting it, before the
         * kernel kills the process at the hard limit. */
        limit.rlim_max = (rlim_t)rttimeMaximum;
        if (limit.rlim_cur == RLIM_INFINITY || limit.rlim_cur > limit.rlim_max / 2u) { limit.rlim_cur = limit.rlim_max / 2u; }
        if (setrlimit(RLIMIT_RTTIME, &limit) != 0) {
            close(socketDescriptor);
            return 0;
        }
    }
    uint32_t level = (uint32_t)(priority < (int)maximumPriority ? priority : (int)maximumPriority);
    if (level < 1u) { level = 1u; }
    for (int i = 0; i < count; i++) {
        if (promoted[i] || threadIds[i] <= 0) { continue; }
        WireBuffer body = {{0}, 0u, 0};
        putU64(&body, (uint64_t)threadIds[i]);
        putU32(&body, level);
        serial++;
        if (sendCall(socketDescriptor, serial, KIT, KIT_PATH, KIT, "MakeThreadRealtime", "tu", &body) != 0) { break; }
        if (awaitReply(socketDescriptor, serial, NULL, 0u, NULL) == 0) {
            promoted[i] = 1;
            granted++;
        }
    }
    close(socketDescriptor);
    return granted;
}
