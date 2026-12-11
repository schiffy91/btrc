/* The kernel's ALSA sequencer, spoken directly through /dev/snd/seq: no ALSA
 * library is linked. One sequencer client serves the whole program. A reader
 * thread takes every event addressed to the client's ports, stamps it with
 * CLOCK_MONOTONIC and files it in the queue of the input that owns the port. */
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#include "../Native/MidiCorePrivate.h"
#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <pthread.h>
#include <sched.h>
#include <sound/asequencer.h>
#include <stdio.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

enum { MaximumPorts = 256, ReadBytes = 65536 };

typedef struct AlsaOutput {
    int port;
    struct snd_seq_addr target;
} AlsaOutput;

static struct {
    int fd, client, announcePort;
    int wake[2];
    pthread_t reader;
    pthread_mutex_t lock;
    /* The input that owns each of the client's ports; the lock guards it. */
    struct BtrcMidiInputStorage *inputs[MaximumPorts];
    unsigned char *buffer;
} alsa = {.fd = -1, .wake = {-1, -1}, .lock = PTHREAD_MUTEX_INITIALIZER};
static atomic_ullong changes;

int btrcPlatformMidiBackend(void) { return BTRC_MIDI_BACKEND_ALSA; }
int btrcPlatformMidiVirtualPorts(void) { return 1; }

unsigned long long btrcPlatformMidiNow(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return 0ULL;
    return (unsigned long long)now.tv_sec * 1000000000ULL + (unsigned long long)now.tv_nsec;
}

unsigned long long btrcPlatformMidiChanges(void) { return atomic_load(&changes); }

/* ── events to bytes ────────────────────────────────────────────────────── */

static size_t controller(unsigned char *bytes, int channel, unsigned number, int value) {
    bytes[0] = (unsigned char)(0xB0 | (channel & 0x0F));
    bytes[1] = (unsigned char)(number & 0x7F);
    bytes[2] = (unsigned char)(value & 0x7F);
    return 3;
}

/* The MIDI 1.0 bytes one fixed-length event stands for; 0 for an event that
 * is not MIDI. */
static size_t eventBytes(const struct snd_seq_event *event, unsigned char *bytes) {
    int channel = event->data.control.channel & 0x0F;
    int value = event->data.control.value;
    unsigned parameter = event->data.control.param;
    switch (event->type) {
    case SNDRV_SEQ_EVENT_NOTEON:
    case SNDRV_SEQ_EVENT_NOTEOFF:
    case SNDRV_SEQ_EVENT_KEYPRESS:
        bytes[0] = (unsigned char)((event->type == SNDRV_SEQ_EVENT_NOTEON    ? 0x90
                                    : event->type == SNDRV_SEQ_EVENT_NOTEOFF ? 0x80
                                                                             : 0xA0) |
                                   (event->data.note.channel & 0x0F));
        bytes[1] = event->data.note.note & 0x7F;
        bytes[2] = event->data.note.velocity & 0x7F;
        return 3;
    case SNDRV_SEQ_EVENT_CONTROLLER:
        return controller(bytes, channel, parameter, value);
    case SNDRV_SEQ_EVENT_PGMCHANGE:
    case SNDRV_SEQ_EVENT_CHANPRESS:
        bytes[0] = (unsigned char)((event->type == SNDRV_SEQ_EVENT_PGMCHANGE ? 0xC0 : 0xD0) | channel);
        bytes[1] = (unsigned char)(value & 0x7F);
        return 2;
    case SNDRV_SEQ_EVENT_PITCHBEND: {
        int bend = value + 8192;
        if (bend < 0) bend = 0;
        if (bend > 16383) bend = 16383;
        bytes[0] = (unsigned char)(0xE0 | channel);
        bytes[1] = (unsigned char)(bend & 0x7F);
        bytes[2] = (unsigned char)(bend >> 7);
        return 3;
    }
    case SNDRV_SEQ_EVENT_CONTROL14:
        if (parameter >= 32) return controller(bytes, channel, parameter, value);
        controller(bytes, channel, parameter, value >> 7);
        return 3 + controller(bytes + 3, channel, parameter + 32, value);
    case SNDRV_SEQ_EVENT_NONREGPARAM:
    case SNDRV_SEQ_EVENT_REGPARAM: {
        unsigned high = event->type == SNDRV_SEQ_EVENT_NONREGPARAM ? 99 : 101;
        controller(bytes, channel, high, (int)(parameter >> 7));
        controller(bytes + 3, channel, high - 1, (int)parameter);
        controller(bytes + 6, channel, 6, value >> 7);
        return 9 + controller(bytes + 9, channel, 38, value);
    }
    case SNDRV_SEQ_EVENT_SONGPOS:
        bytes[0] = 0xF2;
        bytes[1] = (unsigned char)(value & 0x7F);
        bytes[2] = (unsigned char)((value >> 7) & 0x7F);
        return 3;
    case SNDRV_SEQ_EVENT_SONGSEL:
    case SNDRV_SEQ_EVENT_QFRAME:
        bytes[0] = event->type == SNDRV_SEQ_EVENT_SONGSEL ? 0xF3 : 0xF1;
        bytes[1] = (unsigned char)(value & 0x7F);
        return 2;
    case SNDRV_SEQ_EVENT_TUNE_REQUEST:
        bytes[0] = 0xF6;
        return 1;
    case SNDRV_SEQ_EVENT_CLOCK:
        bytes[0] = 0xF8;
        return 1;
    case SNDRV_SEQ_EVENT_START:
        bytes[0] = 0xFA;
        return 1;
    case SNDRV_SEQ_EVENT_CONTINUE:
        bytes[0] = 0xFB;
        return 1;
    case SNDRV_SEQ_EVENT_STOP:
        bytes[0] = 0xFC;
        return 1;
    case SNDRV_SEQ_EVENT_SENSING:
        bytes[0] = 0xFE;
        return 1;
    case SNDRV_SEQ_EVENT_RESET:
        bytes[0] = 0xFF;
        return 1;
    default:
        return 0;
    }
}

/* ── the reader thread ──────────────────────────────────────────────────── */

static void dispatch(const struct snd_seq_event *event, const unsigned char *extra, size_t extraLength,
                     unsigned long long time) {
    if (event->dest.port == alsa.announcePort) {
        if (event->type >= SNDRV_SEQ_EVENT_CLIENT_START && event->type <= SNDRV_SEQ_EVENT_PORT_CHANGE) {
            atomic_fetch_add(&changes, 1);
        }
        return;
    }
    pthread_mutex_lock(&alsa.lock);
    struct BtrcMidiInputStorage *input = alsa.inputs[event->dest.port];
    if (input) {
        if (event->type == SNDRV_SEQ_EVENT_SYSEX) {
            btrcMidiDeliverBytes(input, extra, extraLength, time);
        } else {
            unsigned char bytes[12];
            size_t length = eventBytes(event, bytes);
            if (length > 0) btrcMidiDeliverBytes(input, bytes, length, time);
        }
    }
    pthread_mutex_unlock(&alsa.lock);
}

static void *readerThread(void *argument) {
    (void)argument;
    /* Stamps are taken on this thread, so ask for the priority an audio
     * worker has; without the privilege it keeps normal priority. */
    struct sched_param priority = {.sched_priority = 10};
    pthread_setschedparam(pthread_self(), SCHED_FIFO, &priority);
    for (;;) {
        struct pollfd waits[2] = {{alsa.fd, POLLIN, 0}, {alsa.wake[0], POLLIN, 0}};
        if (poll(waits, 2, -1) < 0 && errno != EINTR) break;
        if (waits[1].revents) break;
        if (!(waits[0].revents & POLLIN)) {
            if (waits[0].revents & (POLLERR | POLLHUP | POLLNVAL)) break;
            continue;
        }
        ssize_t got = read(alsa.fd, alsa.buffer, ReadBytes);
        if (got < 0) {
            if (errno == EAGAIN || errno == EINTR || errno == ENOSPC) continue;
            break;
        }
        unsigned long long time = btrcPlatformMidiNow();
        size_t at = 0;
        while (at + sizeof(struct snd_seq_event) <= (size_t)got) {
            struct snd_seq_event event;
            memcpy(&event, alsa.buffer + at, sizeof event);
            at += sizeof event;
            size_t extraLength = 0;
            const unsigned char *extra = alsa.buffer + at;
            if ((event.flags & SNDRV_SEQ_EVENT_LENGTH_MASK) == SNDRV_SEQ_EVENT_LENGTH_VARIABLE) {
                /* The data follows the event, padded to whole events. */
                extraLength = event.data.ext.len & 0x3FFFFFFFu; /* the top two bits are the kernel's own */
                size_t padded = (extraLength + sizeof event - 1) / sizeof event * sizeof event;
                if (at + padded > (size_t)got) break;
                at += padded;
            }
            dispatch(&event, extra, extraLength, time);
        }
    }
    return NULL;
}

/* ── the client ─────────────────────────────────────────────────────────── */

static int createPort(const char *name, unsigned capability) {
    struct snd_seq_port_info info;
    memset(&info, 0, sizeof info);
    info.addr.client = (unsigned char)alsa.client;
    btrcMidiCopyText(info.name, sizeof info.name, name);
    info.capability = capability;
    info.type = SNDRV_SEQ_PORT_TYPE_MIDI_GENERIC | SNDRV_SEQ_PORT_TYPE_APPLICATION;
    info.midi_channels = 16;
    if (ioctl(alsa.fd, SNDRV_SEQ_IOCTL_CREATE_PORT, &info) != 0) return -1;
    return info.addr.port;
}

static void deletePort(int port) {
    struct snd_seq_port_info info;
    memset(&info, 0, sizeof info);
    info.addr.client = (unsigned char)alsa.client;
    info.addr.port = (unsigned char)port;
    ioctl(alsa.fd, SNDRV_SEQ_IOCTL_DELETE_PORT, &info);
}

static void closeClient(void) {
    if (alsa.fd >= 0) close(alsa.fd);
    if (alsa.wake[0] >= 0) close(alsa.wake[0]);
    if (alsa.wake[1] >= 0) close(alsa.wake[1]);
    free(alsa.buffer);
    alsa.buffer = NULL;
    alsa.fd = alsa.wake[0] = alsa.wake[1] = -1;
}

int btrcPlatformMidiStart(void) {
    alsa.fd = open("/dev/snd/seq", O_RDWR | O_NONBLOCK | O_CLOEXEC);
    if (alsa.fd < 0) return errno == EACCES || errno == EPERM ? BTRC_MIDI_DENIED : BTRC_MIDI_UNAVAILABLE;
    struct snd_seq_client_info client;
    struct snd_seq_port_subscribe announce;
    memset(&client, 0, sizeof client);
    memset(&announce, 0, sizeof announce);
    alsa.buffer = malloc(ReadBytes);
    if (!alsa.buffer || pipe(alsa.wake) != 0 || ioctl(alsa.fd, SNDRV_SEQ_IOCTL_CLIENT_ID, &alsa.client) != 0) {
        closeClient();
        return BTRC_MIDI_FAILED;
    }
    client.client = alsa.client;
    if (ioctl(alsa.fd, SNDRV_SEQ_IOCTL_GET_CLIENT_INFO, &client) == 0) {
        btrcMidiCopyText(client.name, sizeof client.name, "btrc MIDI");
        ioctl(alsa.fd, SNDRV_SEQ_IOCTL_SET_CLIENT_INFO, &client);
    }
    /* A private port that hears the system announce clients and ports. */
    alsa.announcePort = createPort("announcements", SNDRV_SEQ_PORT_CAP_WRITE | SNDRV_SEQ_PORT_CAP_NO_EXPORT);
    announce.sender.client = SNDRV_SEQ_CLIENT_SYSTEM;
    announce.sender.port = SNDRV_SEQ_PORT_SYSTEM_ANNOUNCE;
    announce.dest.client = (unsigned char)alsa.client;
    announce.dest.port = (unsigned char)alsa.announcePort;
    if (alsa.announcePort < 0 || ioctl(alsa.fd, SNDRV_SEQ_IOCTL_SUBSCRIBE_PORT, &announce) != 0 ||
        pthread_create(&alsa.reader, NULL, readerThread, NULL) != 0) {
        closeClient();
        return BTRC_MIDI_FAILED;
    }
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiStop(void) {
    char byte = 0;
    while (write(alsa.wake[1], &byte, 1) < 0 && errno == EINTR) {
    }
    pthread_join(alsa.reader, NULL);
    closeClient();
}

/* ── ports of other clients ─────────────────────────────────────────────── */

static void describe(const struct snd_seq_client_info *client, const struct snd_seq_port_info *port,
                     BtrcMidiDeviceRow *row) {
    unsigned readable = SNDRV_SEQ_PORT_CAP_READ | SNDRV_SEQ_PORT_CAP_SUBS_READ;
    unsigned writable = SNDRV_SEQ_PORT_CAP_WRITE | SNDRV_SEQ_PORT_CAP_SUBS_WRITE;
    memset(row, 0, sizeof *row);
    snprintf(row->id, sizeof row->id, "alsa:%d:%d", (int)port->addr.client, (int)port->addr.port);
    /* A program's port is listed under the name the program gave it, as a
     * virtual port is everywhere else. A kernel client's port is named for
     * its card, and usually repeats the card's name; say that once. */
    if (client->type != KERNEL_CLIENT || strncmp(port->name, client->name, strlen(client->name)) == 0) {
        btrcMidiCopyText(row->name, sizeof row->name, port->name);
    } else {
        char joined[160];
        snprintf(joined, sizeof joined, "%.64s %.64s", client->name, port->name);
        btrcMidiCopyText(row->name, sizeof row->name, joined);
    }
    row->input = (port->capability & readable) == readable;
    row->output = (port->capability & writable) == writable;
    row->isVirtual = client->type != KERNEL_CLIENT;
}

int btrcPlatformMidiEnumerate(BtrcMidiInventory inventory) {
    struct snd_seq_client_info client;
    memset(&client, 0, sizeof client);
    client.client = -1;
    while (ioctl(alsa.fd, SNDRV_SEQ_IOCTL_QUERY_NEXT_CLIENT, &client) == 0) {
        if (client.client == SNDRV_SEQ_CLIENT_SYSTEM) continue;
        struct snd_seq_port_info port;
        memset(&port, 0, sizeof port);
        port.addr.client = (unsigned char)client.client;
        port.addr.port = 255; /* the query steps to the next port number, which wraps this to 0 */
        while (ioctl(alsa.fd, SNDRV_SEQ_IOCTL_QUERY_NEXT_PORT, &port) == 0) {
            if (port.capability & SNDRV_SEQ_PORT_CAP_NO_EXPORT) continue;
            BtrcMidiDeviceRow row;
            describe(&client, &port, &row);
            if ((row.input || row.output) && !btrcMidiAppend(inventory, &row)) return BTRC_MIDI_FAILED;
        }
    }
    return BTRC_MIDI_OK;
}

/* Reads `alsa:<client>:<port>` and that port's description. */
static int findPort(const char *id, unsigned needed, struct snd_seq_port_info *port, BtrcMidiDeviceRow *row) {
    int clientNumber = -1;
    int portNumber = -1;
    char trailing = 0;
    if (sscanf(id, "alsa:%d:%d%c", &clientNumber, &portNumber, &trailing) != 2) return BTRC_MIDI_MISSING;
    if (clientNumber < 0 || clientNumber > 255 || portNumber < 0 || portNumber > 255) return BTRC_MIDI_MISSING;
    struct snd_seq_client_info client;
    memset(&client, 0, sizeof client);
    memset(port, 0, sizeof *port);
    client.client = clientNumber;
    port->addr.client = (unsigned char)clientNumber;
    port->addr.port = (unsigned char)portNumber;
    if (ioctl(alsa.fd, SNDRV_SEQ_IOCTL_GET_CLIENT_INFO, &client) != 0) return BTRC_MIDI_MISSING;
    if (ioctl(alsa.fd, SNDRV_SEQ_IOCTL_GET_PORT_INFO, port) != 0) return BTRC_MIDI_MISSING;
    if ((port->capability & needed) != needed) return BTRC_MIDI_MISSING;
    describe(&client, port, row);
    return BTRC_MIDI_OK;
}

static void describeOwn(const char *name, int port, int input, BtrcMidiDeviceRow *row) {
    char kept[sizeof row->name];
    btrcMidiCopyText(kept, sizeof kept, name);
    memset(row, 0, sizeof *row);
    snprintf(row->id, sizeof row->id, "alsa:%d:%d", alsa.client, port);
    btrcMidiCopyText(row->name, sizeof row->name, kept);
    row->input = input;
    row->output = !input;
    row->isVirtual = 1;
}

/* ── input ──────────────────────────────────────────────────────────────── */

int btrcPlatformMidiInputOpen(struct BtrcMidiInputStorage *input, const char *id) {
    struct snd_seq_port_info source;
    int port;
    if (id) {
        int found = findPort(id, SNDRV_SEQ_PORT_CAP_READ | SNDRV_SEQ_PORT_CAP_SUBS_READ, &source, &input->row);
        if (found != BTRC_MIDI_OK) return found;
        port = createPort("input", SNDRV_SEQ_PORT_CAP_WRITE | SNDRV_SEQ_PORT_CAP_NO_EXPORT);
    } else {
        port = createPort(input->row.name, SNDRV_SEQ_PORT_CAP_WRITE | SNDRV_SEQ_PORT_CAP_SUBS_WRITE);
    }
    if (port < 0 || port >= MaximumPorts) return BTRC_MIDI_FAILED;
    /* File the input before any event can be addressed to its port. */
    pthread_mutex_lock(&alsa.lock);
    alsa.inputs[port] = input;
    pthread_mutex_unlock(&alsa.lock);
    if (id) {
        struct snd_seq_port_subscribe link;
        memset(&link, 0, sizeof link);
        link.sender = source.addr;
        link.dest.client = (unsigned char)alsa.client;
        link.dest.port = (unsigned char)port;
        if (ioctl(alsa.fd, SNDRV_SEQ_IOCTL_SUBSCRIBE_PORT, &link) != 0) {
            int status = errno == EPERM || errno == EACCES ? BTRC_MIDI_DENIED : errno == EBUSY ? BTRC_MIDI_BUSY : BTRC_MIDI_FAILED;
            pthread_mutex_lock(&alsa.lock);
            alsa.inputs[port] = NULL;
            pthread_mutex_unlock(&alsa.lock);
            deletePort(port);
            return status;
        }
    } else {
        describeOwn(input->row.name, port, 1, &input->row);
    }
    input->platform = (void *)(intptr_t)(port + 1);
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiInputClose(struct BtrcMidiInputStorage *input) {
    int port = (int)(intptr_t)input->platform - 1;
    /* The reader delivers under the lock, so once the entry is gone no
     * delivery to this input is running or can start. */
    pthread_mutex_lock(&alsa.lock);
    alsa.inputs[port] = NULL;
    pthread_mutex_unlock(&alsa.lock);
    deletePort(port);
    input->platform = NULL;
}

/* ── output ─────────────────────────────────────────────────────────────── */

int btrcPlatformMidiOutputOpen(struct BtrcMidiOutputStorage *output, const char *id) {
    AlsaOutput *opened = calloc(1, sizeof *opened);
    if (!opened) return BTRC_MIDI_FAILED;
    if (id) {
        struct snd_seq_port_info target;
        int found = findPort(id, SNDRV_SEQ_PORT_CAP_WRITE | SNDRV_SEQ_PORT_CAP_SUBS_WRITE, &target, &output->row);
        if (found != BTRC_MIDI_OK) {
            free(opened);
            return found;
        }
        opened->target = target.addr;
        opened->port = createPort("output", SNDRV_SEQ_PORT_CAP_READ | SNDRV_SEQ_PORT_CAP_NO_EXPORT);
    } else {
        opened->target.client = SNDRV_SEQ_ADDRESS_SUBSCRIBERS;
        opened->port = createPort(output->row.name, SNDRV_SEQ_PORT_CAP_READ | SNDRV_SEQ_PORT_CAP_SUBS_READ);
        if (opened->port >= 0) describeOwn(output->row.name, opened->port, 0, &output->row);
    }
    if (opened->port < 0) {
        free(opened);
        return BTRC_MIDI_FAILED;
    }
    output->platform = opened;
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiOutputClose(struct BtrcMidiOutputStorage *output) {
    AlsaOutput *opened = output->platform;
    deletePort(opened->port);
    free(opened);
    output->platform = NULL;
}

/* Fills the event one message stands for; false for a status with no event. */
static int messageEvent(const BtrcMidiRecord *record, struct snd_seq_event *event) {
    unsigned char status = record->bytes[0];
    int first = record->bytes[1];
    int second = record->bytes[2];
    if (status < 0xF0) {
        int channel = status & 0x0F;
        switch (status & 0xF0) {
        case 0x80:
        case 0x90:
        case 0xA0:
            event->type = (status & 0xF0) == 0x80   ? SNDRV_SEQ_EVENT_NOTEOFF
                          : (status & 0xF0) == 0x90 ? SNDRV_SEQ_EVENT_NOTEON
                                                    : SNDRV_SEQ_EVENT_KEYPRESS;
            event->data.note.channel = (unsigned char)channel;
            event->data.note.note = (unsigned char)first;
            event->data.note.velocity = (unsigned char)second;
            return 1;
        case 0xB0:
            event->type = SNDRV_SEQ_EVENT_CONTROLLER;
            event->data.control.param = (unsigned)first;
            event->data.control.value = second;
            break;
        case 0xC0:
        case 0xD0:
            event->type = (status & 0xF0) == 0xC0 ? SNDRV_SEQ_EVENT_PGMCHANGE : SNDRV_SEQ_EVENT_CHANPRESS;
            event->data.control.value = first;
            break;
        default:
            event->type = SNDRV_SEQ_EVENT_PITCHBEND;
            event->data.control.value = ((second << 7) | first) - 8192;
            break;
        }
        event->data.control.channel = (unsigned char)channel;
        return 1;
    }
    switch (status) {
    case 0xF1:
        event->type = SNDRV_SEQ_EVENT_QFRAME;
        event->data.control.value = first;
        return 1;
    case 0xF2:
        event->type = SNDRV_SEQ_EVENT_SONGPOS;
        event->data.control.value = (second << 7) | first;
        return 1;
    case 0xF3:
        event->type = SNDRV_SEQ_EVENT_SONGSEL;
        event->data.control.value = first;
        return 1;
    case 0xF6:
        event->type = SNDRV_SEQ_EVENT_TUNE_REQUEST;
        return 1;
    case 0xF8:
        event->type = SNDRV_SEQ_EVENT_CLOCK;
        return 1;
    case 0xFA:
        event->type = SNDRV_SEQ_EVENT_START;
        return 1;
    case 0xFB:
        event->type = SNDRV_SEQ_EVENT_CONTINUE;
        return 1;
    case 0xFC:
        event->type = SNDRV_SEQ_EVENT_STOP;
        return 1;
    case 0xFE:
        event->type = SNDRV_SEQ_EVENT_SENSING;
        return 1;
    case 0xFF:
        event->type = SNDRV_SEQ_EVENT_RESET;
        return 1;
    default:
        return 0;
    }
}

/* Writes one event and its data, waiting out a full kernel pool. */
static int writeEvent(const unsigned char *bytes, size_t length) {
    for (int attempt = 0; attempt < 2000; attempt++) {
        ssize_t wrote = write(alsa.fd, bytes, length);
        if (wrote == (ssize_t)length) return BTRC_MIDI_OK;
        if (wrote >= 0) return BTRC_MIDI_FAILED;
        if (errno == EINTR) continue;
        if (errno != EAGAIN) return errno == ENODEV || errno == ENOENT ? BTRC_MIDI_MISSING : BTRC_MIDI_FAILED;
        struct pollfd ready = {alsa.fd, POLLOUT, 0};
        poll(&ready, 1, 1);
    }
    return BTRC_MIDI_BUSY;
}

int btrcPlatformMidiOutputSend(struct BtrcMidiOutputStorage *output, const BtrcMidiRecord *records, unsigned count,
                               int flush) {
    (void)flush;
    AlsaOutput *opened = output->platform;
    for (unsigned index = 0; index < count; index++) {
        const BtrcMidiRecord *record = &records[index];
        unsigned char wire[sizeof(struct snd_seq_event) + sizeof record->bytes];
        struct snd_seq_event event;
        size_t length = sizeof event;
        memset(&event, 0, sizeof event);
        event.queue = SNDRV_SEQ_QUEUE_DIRECT;
        event.source.client = (unsigned char)alsa.client;
        event.source.port = (unsigned char)opened->port;
        event.dest = opened->target;
        if (record->flags & BTRC_MIDI_SYSEX) {
            if (record->length == 0) continue;
            event.type = SNDRV_SEQ_EVENT_SYSEX;
            event.flags = SNDRV_SEQ_EVENT_LENGTH_VARIABLE;
            event.data.ext.len = record->length;
            memcpy(wire + sizeof event, record->bytes, record->length);
            length += record->length;
        } else if (!messageEvent(record, &event)) {
            continue;
        }
        memcpy(wire, &event, sizeof event);
        int status = writeEvent(wire, length);
        if (status != BTRC_MIDI_OK) return status;
    }
    return BTRC_MIDI_OK;
}
