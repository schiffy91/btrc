#include "Evdev.h"
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <sys/ioctl.h>
#include <unistd.h>

char *btrcEvdevNodes(void) {
    DIR *directory = opendir("/dev/input");
    if (!directory) return NULL;
    size_t length = 0;
    size_t capacity = 256;
    char *names = malloc(capacity);
    struct dirent *entry;
    while (names && (entry = readdir(directory)) != NULL) {
        if (strncmp(entry->d_name, "event", 5) != 0) continue;
        size_t size = strlen(entry->d_name);
        if (length + size + 2 > capacity) {
            capacity = (length + size + 2) * 2;
            char *grown = realloc(names, capacity);
            if (!grown) {
                free(names);
                names = NULL;
                break;
            }
            names = grown;
        }
        memcpy(names + length, entry->d_name, size);
        length += size;
        names[length++] = '\n';
    }
    closedir(directory);
    if (names) names[length] = '\0';
    return names;
}

int btrcEvdevOpen(const char *path) {
    int fd = open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC);
    if (fd < 0) fd = open(path, O_RDONLY | O_NONBLOCK | O_CLOEXEC);
    return fd;
}

void btrcEvdevClose(int fd) {
    if (fd >= 0) close(fd);
}

int btrcEvdevCanWrite(int fd) {
    int flags = fcntl(fd, F_GETFL);
    return flags >= 0 && (flags & O_ACCMODE) == O_RDWR;
}

int btrcEvdevIdentity(int fd, int field) {
    struct input_id id;
    if (ioctl(fd, EVIOCGID, &id) < 0) return 0;
    return field == 0 ? id.bustype : (field == 1 ? id.vendor : (field == 2 ? id.product : id.version));
}

char *btrcEvdevName(int fd) {
    char name[256];
    memset(name, 0, sizeof name);
    if (ioctl(fd, EVIOCGNAME(sizeof name - 1), name) < 0) return NULL;
    return strdup(name);
}

int btrcEvdevBits(int fd, int type, unsigned char *bits, int capacity) {
    if (capacity <= 0) return -1;
    memset(bits, 0, (size_t)capacity);
    int filled = ioctl(fd, EVIOCGBIT(type, capacity), bits);
    return filled < 0 ? -1 : (filled > capacity ? capacity : filled);
}

int btrcEvdevProperties(int fd) {
    unsigned char bits[4] = {0, 0, 0, 0};
    if (ioctl(fd, EVIOCGPROP(sizeof bits), bits) < 0) return 0;
    return (int)((unsigned)bits[0] | ((unsigned)bits[1] << 8) | ((unsigned)bits[2] << 16) | ((unsigned)(bits[3] & 0x7F) << 24));
}

int btrcEvdevKeys(int fd, unsigned char *bits, int capacity) {
    if (capacity <= 0) return -1;
    memset(bits, 0, (size_t)capacity);
    int filled = ioctl(fd, EVIOCGKEY(capacity), bits);
    return filled < 0 ? -1 : (filled > capacity ? capacity : filled);
}

int btrcEvdevAxis(int fd, int code, int *info) {
    struct input_absinfo axis;
    if (ioctl(fd, EVIOCGABS(code), &axis) < 0) return -1;
    info[0] = axis.value;
    info[1] = axis.minimum;
    info[2] = axis.maximum;
    info[3] = axis.fuzz;
    info[4] = axis.flat;
    return 0;
}

int btrcEvdevRead(int fd, unsigned char *events, int capacity) {
    struct input_event batch[64];
    int room = capacity / 8;
    if (room > 64) room = 64;
    if (room <= 0) return 0;
    ssize_t got = read(fd, batch, (size_t)room * sizeof batch[0]);
    if (got < 0) return errno == EAGAIN || errno == EWOULDBLOCK || errno == EINTR ? 0 : -1;
    if (got == 0) return -1;
    int count = (int)((size_t)got / sizeof batch[0]);
    for (int index = 0; index < count; index++) {
        unsigned char *record = events + index * 8;
        unsigned value = (unsigned)batch[index].value;
        record[0] = (unsigned char)(batch[index].type & 0xFF);
        record[1] = (unsigned char)(batch[index].type >> 8);
        record[2] = (unsigned char)(batch[index].code & 0xFF);
        record[3] = (unsigned char)(batch[index].code >> 8);
        record[4] = (unsigned char)(value & 0xFF);
        record[5] = (unsigned char)((value >> 8) & 0xFF);
        record[6] = (unsigned char)((value >> 16) & 0xFF);
        record[7] = (unsigned char)((value >> 24) & 0xFF);
    }
    return count * 8;
}

int btrcEvdevGrab(int fd, int grab) {
    return ioctl(fd, EVIOCGRAB, grab ? 1 : 0) == 0;
}

static int play(int fd, int effect, int value) {
    struct input_event event;
    memset(&event, 0, sizeof event);
    event.type = EV_FF;
    event.code = (unsigned short)effect;
    event.value = value;
    return write(fd, &event, sizeof event) == (ssize_t)sizeof event;
}

int btrcEvdevRumble(int fd, int effect, int strong, int weak, int milliseconds) {
    struct ff_effect description;
    memset(&description, 0, sizeof description);
    description.type = FF_RUMBLE;
    description.id = (short)(effect < 0 ? -1 : effect);
    description.replay.length = (unsigned short)(milliseconds > 0xFFFF ? 0xFFFF : (milliseconds < 0 ? 0 : milliseconds));
    description.u.rumble.strong_magnitude = (unsigned short)(strong < 0 ? 0 : (strong > 0xFFFF ? 0xFFFF : strong));
    description.u.rumble.weak_magnitude = (unsigned short)(weak < 0 ? 0 : (weak > 0xFFFF ? 0xFFFF : weak));
    if (ioctl(fd, EVIOCSFF, &description) < 0) return -1;
    if (!play(fd, description.id, 1)) {
        ioctl(fd, EVIOCRMFF, (int)description.id);
        return -1;
    }
    return description.id;
}

int btrcEvdevRumbleStop(int fd, int effect) {
    return effect >= 0 && play(fd, effect, 0);
}

int btrcEvdevWatch(void) {
    int watch = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
    if (watch < 0) return -1;
    if (inotify_add_watch(watch, "/dev/input", IN_CREATE | IN_DELETE | IN_ATTRIB) < 0) {
        close(watch);
        return -1;
    }
    return watch;
}

int btrcEvdevWatchChanged(int watch) {
    char buffer[4096];
    int changed = 0;
    while (read(watch, buffer, sizeof buffer) > 0) changed = 1;
    return changed;
}
