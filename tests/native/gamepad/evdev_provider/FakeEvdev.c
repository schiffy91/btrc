#include "Evdev.h"
#include "FakeEvdev.h"
#include <stdlib.h>
#include <string.h>

#define NODES 8
#define QUEUE 256
#define FIRST_FD 100
#define WATCH_FD 900

typedef struct {
    int type;
    int code;
    int value;
} FakeEvent;

typedef struct {
    int present;
    int denied;
    int readOnly;
    int keyboard;
    char node[24];
    int vendor;
    int product;
    unsigned char keys[96];
    unsigned char held[96];
    int hasAxis[64];
    int value[64];
    int minimum[64];
    int maximum[64];
    int fuzz[64];
    int flat[64];
    int open;
    int writable;
    int opens;
    int grabbed;
    int strong;
    int weak;
    int length;
    int playing;
    int uploads;
    FakeEvent queue[QUEUE];
    int head;
    int count;
} FakeNode;

static FakeNode nodes[NODES];
static int watchWorks;
static int watchOpen;
static int changed;

static FakeNode *named(const char *node) {
    for (int index = 0; index < NODES; index++) {
        if (nodes[index].node[0] && strcmp(nodes[index].node, node) == 0) return &nodes[index];
    }
    return NULL;
}

static FakeNode *opened(int fd) {
    int index = fd - FIRST_FD;
    return index >= 0 && index < NODES && nodes[index].open ? &nodes[index] : NULL;
}

static void setBit(unsigned char *bits, int code, int on) {
    if (on) {
        bits[code / 8] |= (unsigned char)(1 << (code % 8));
    } else {
        bits[code / 8] &= (unsigned char)~(1 << (code % 8));
    }
}

static void axis(FakeNode *node, int code, int minimum, int maximum, int fuzz, int flat) {
    node->hasAxis[code] = 1;
    node->minimum[code] = minimum;
    node->maximum[code] = maximum;
    node->fuzz[code] = fuzz;
    node->flat[code] = flat;
    node->value[code] = 0;
}

void fakeEvdevReset(int watch) {
    memset(nodes, 0, sizeof nodes);
    watchWorks = watch;
    watchOpen = 0;
    changed = 0;
}

void fakeEvdevPlug(const char *name, int kind, int vendor, int product) {
    FakeNode *node = named(name);
    for (int index = 0; !node && index < NODES; index++) {
        if (!nodes[index].node[0]) node = &nodes[index];
    }
    if (!node) abort();
    memset(node, 0, sizeof *node);
    strncpy(node->node, name, sizeof node->node - 1);
    node->present = 1;
    node->keyboard = kind == 1;
    node->vendor = vendor;
    node->product = product;
    if (node->keyboard) {
        static const int letters[] = {1, 28, 30, 31, 32, 57, 103, 108};
        for (size_t index = 0; index < sizeof letters / sizeof letters[0]; index++) setBit(node->keys, letters[index], 1);
    } else {
        static const int buttons[] = {0x130, 0x131, 0x133, 0x134, 0x136, 0x137, 0x13a, 0x13b, 0x13c, 0x13d, 0x13e};
        for (size_t index = 0; index < sizeof buttons / sizeof buttons[0]; index++) setBit(node->keys, buttons[index], 1);
        axis(node, 0x00, -32768, 32767, 16, 128);
        axis(node, 0x01, -32768, 32767, 16, 128);
        axis(node, 0x02, 0, 255, 0, 0);
        axis(node, 0x03, -32768, 32767, 16, 128);
        axis(node, 0x04, -32768, 32767, 16, 128);
        axis(node, 0x05, 0, 255, 0, 0);
        axis(node, 0x10, -1, 1, 0, 0);
        axis(node, 0x11, -1, 1, 0, 0);
    }
    changed = 1;
}

void fakeEvdevUnplug(const char *name) {
    FakeNode *node = named(name);
    if (!node) abort();
    node->present = 0;
    if (!node->open) node->node[0] = '\0';
    changed = 1;
}

void fakeEvdevDeny(const char *name, int denied) {
    FakeNode *node = named(name);
    if (!node) abort();
    node->denied = denied;
    changed = 1;
}

void fakeEvdevReadOnly(const char *name, int readOnly) {
    FakeNode *node = named(name);
    if (!node) abort();
    node->readOnly = readOnly;
}

void fakeEvdevHold(const char *name, int code, int down) {
    FakeNode *node = named(name);
    if (!node) abort();
    setBit(node->held, code, down);
}

void fakeEvdevRest(const char *name, int code, int value) {
    FakeNode *node = named(name);
    if (!node) abort();
    node->value[code] = value;
}

void fakeEvdevSend(const char *name, int type, int code, int value) {
    FakeNode *node = named(name);
    if (!node || node->count == QUEUE) abort();
    if (type == 1 && value != 2) setBit(node->held, code, value != 0);
    if (type == 3) node->value[code] = value;
    FakeEvent *event = &node->queue[(node->head + node->count++) % QUEUE];
    event->type = type;
    event->code = code;
    event->value = value;
}

int fakeEvdevGrabbed(const char *name) {
    FakeNode *node = named(name);
    return node ? node->grabbed : 0;
}

int fakeEvdevOpens(const char *name) {
    FakeNode *node = named(name);
    return node ? node->opens : 0;
}

int fakeEvdevRumble(const char *name, int field) {
    FakeNode *node = named(name);
    if (!node) return -1;
    return field == 0 ? node->strong : (field == 1 ? node->weak : (field == 2 ? node->length : (field == 3 ? node->playing : node->uploads)));
}

int fakeEvdevOpenNow(void) {
    int count = watchOpen;
    for (int index = 0; index < NODES; index++) count += nodes[index].open;
    return count;
}

char *btrcEvdevNodes(void) {
    char *names = malloc(NODES * sizeof nodes[0].node + 1);
    if (!names) return NULL;
    names[0] = '\0';
    for (int index = 0; index < NODES; index++) {
        if (!nodes[index].present) continue;
        strcat(names, nodes[index].node);
        strcat(names, "\n");
    }
    return names;
}

int btrcEvdevOpen(const char *path) {
    const char *prefix = "/dev/input/";
    if (strncmp(path, prefix, strlen(prefix)) != 0) return -1;
    FakeNode *node = named(path + strlen(prefix));
    if (!node || !node->present) return -1;
    node->opens++;
    if (node->denied || node->open) return -1;
    node->open = 1;
    node->writable = !node->readOnly;
    return FIRST_FD + (int)(node - nodes);
}

void btrcEvdevClose(int fd) {
    if (fd == WATCH_FD) {
        watchOpen = 0;
        return;
    }
    FakeNode *node = opened(fd);
    if (!node) return;
    node->open = 0;
    node->grabbed = 0;
    node->playing = 0;
    if (!node->present) node->node[0] = '\0';
}

int btrcEvdevCanWrite(int fd) {
    FakeNode *node = opened(fd);
    return node && node->writable;
}

int btrcEvdevIdentity(int fd, int field) {
    FakeNode *node = opened(fd);
    if (!node) return 0;
    return field == 0 ? 3 : (field == 1 ? node->vendor : (field == 2 ? node->product : 0x0114));
}

char *btrcEvdevName(int fd) {
    FakeNode *node = opened(fd);
    if (!node) return NULL;
    const char *name = node->keyboard ? "Fake Keyboard" : "Fake X-Box 360 pad";
    char *copy = malloc(strlen(name) + 1);
    if (copy) strcpy(copy, name);
    return copy;
}

int btrcEvdevBits(int fd, int type, unsigned char *bits, int capacity) {
    FakeNode *node = opened(fd);
    if (!node || capacity <= 0) return -1;
    memset(bits, 0, (size_t)capacity);
    if (type == 1) {
        int size = capacity < 96 ? capacity : 96;
        memcpy(bits, node->keys, (size_t)size);
        return size;
    }
    if (type == 3) {
        for (int code = 0; code < 64 && code / 8 < capacity; code++) {
            if (node->hasAxis[code]) setBit(bits, code, 1);
        }
        return capacity < 8 ? capacity : 8;
    }
    if (type == 0x15) {
        if (!node->keyboard && capacity > 10) setBit(bits, 0x50, 1);
        return capacity < 16 ? capacity : 16;
    }
    return 0;
}

int btrcEvdevProperties(int fd) {
    (void)fd;
    return 0;
}

int btrcEvdevKeys(int fd, unsigned char *bits, int capacity) {
    FakeNode *node = opened(fd);
    if (!node || capacity <= 0) return -1;
    int size = capacity < 96 ? capacity : 96;
    memcpy(bits, node->held, (size_t)size);
    return size;
}

int btrcEvdevAxis(int fd, int code, int *info) {
    FakeNode *node = opened(fd);
    if (!node || code < 0 || code >= 64 || !node->hasAxis[code]) return -1;
    info[0] = node->value[code];
    info[1] = node->minimum[code];
    info[2] = node->maximum[code];
    info[3] = node->fuzz[code];
    info[4] = node->flat[code];
    return 0;
}

int btrcEvdevRead(int fd, unsigned char *events, int capacity) {
    FakeNode *node = opened(fd);
    if (!node || !node->present) return -1;
    int written = 0;
    while (node->count > 0 && written + 8 <= capacity) {
        FakeEvent event = node->queue[node->head];
        node->head = (node->head + 1) % QUEUE;
        node->count--;
        unsigned value = (unsigned)event.value;
        events[written] = (unsigned char)(event.type & 0xFF);
        events[written + 1] = (unsigned char)((event.type >> 8) & 0xFF);
        events[written + 2] = (unsigned char)(event.code & 0xFF);
        events[written + 3] = (unsigned char)((event.code >> 8) & 0xFF);
        events[written + 4] = (unsigned char)(value & 0xFF);
        events[written + 5] = (unsigned char)((value >> 8) & 0xFF);
        events[written + 6] = (unsigned char)((value >> 16) & 0xFF);
        events[written + 7] = (unsigned char)((value >> 24) & 0xFF);
        written += 8;
    }
    return written;
}

int btrcEvdevGrab(int fd, int grab) {
    FakeNode *node = opened(fd);
    if (!node) return 0;
    node->grabbed = grab != 0;
    return 1;
}

int btrcEvdevRumble(int fd, int effect, int strong, int weak, int milliseconds) {
    FakeNode *node = opened(fd);
    if (!node || !node->writable || node->keyboard || (effect != -1 && effect != 0)) return -1;
    node->strong = strong;
    node->weak = weak;
    node->length = milliseconds;
    node->playing = 1;
    node->uploads++;
    return 0;
}

int btrcEvdevRumbleStop(int fd, int effect) {
    FakeNode *node = opened(fd);
    if (!node || effect != 0) return 0;
    node->playing = 0;
    return 1;
}

int btrcEvdevWatch(void) {
    if (!watchWorks) return -1;
    watchOpen = 1;
    return WATCH_FD;
}

int btrcEvdevWatchChanged(int watch) {
    if (watch != WATCH_FD) return 0;
    int was = changed;
    changed = 0;
    return was;
}
