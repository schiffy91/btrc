/* The platform-neutral half of Library.Media.MIDI: the lock-free input queue,
 * the MIDI 1.0 byte-stream parser, the device inventory and the argument
 * checks in front of each platform's hooks. */
#include "MidiCorePrivate.h"

_Static_assert(sizeof(BtrcMidiRecord) == 32, "struct MidiMessage is 32 bytes");
_Static_assert(offsetof(BtrcMidiRecord, bytes) == 16, "struct MidiMessage keeps its bytes at offset 16");

struct BtrcMidiWatchStorage {
    int open;
};

/* ── the backend's lifetime ─────────────────────────────────────────────── */

static atomic_flag backendLock = ATOMIC_FLAG_INIT;
static int backendUsers;

static void lockBackend(void) {
    while (atomic_flag_test_and_set_explicit(&backendLock, memory_order_acquire)) {
    }
}

static void unlockBackend(void) { atomic_flag_clear_explicit(&backendLock, memory_order_release); }

static int retainBackend(void) {
    lockBackend();
    int status = backendUsers > 0 ? BTRC_MIDI_OK : btrcPlatformMidiStart();
    if (status == BTRC_MIDI_OK) backendUsers++;
    unlockBackend();
    return status;
}

static void releaseBackend(void) {
    lockBackend();
    if (backendUsers > 0 && --backendUsers == 0) btrcPlatformMidiStop();
    unlockBackend();
}

int btrcMidiBackend(void) { return btrcPlatformMidiBackend(); }
int btrcMidiVirtualPorts(void) { return btrcPlatformMidiVirtualPorts(); }
unsigned long long btrcMidiNowNanoseconds(void) { return btrcPlatformMidiNow(); }

/* ── text ───────────────────────────────────────────────────────────────── */

void btrcMidiCopyText(char *target, size_t size, const char *source) {
    size_t length = source ? strlen(source) : 0;
    if (length >= size) {
        length = size - 1;
        /* Step back off the middle of a UTF-8 sequence. */
        while (length > 0 && ((unsigned char)source[length] & 0xC0) == 0x80) length--;
    }
    if (length > 0) memcpy(target, source, length);
    target[length] = '\0';
}

/* ── the queue ──────────────────────────────────────────────────────────── */

static int openQueue(BtrcMidiQueue *queue, unsigned capacity) {
    unsigned size = 16;
    if (capacity > 65536u) return 0;
    while (size < capacity) size <<= 1;
    queue->slots = calloc(size, sizeof(BtrcMidiRecord));
    if (!queue->slots) return 0;
    queue->mask = size - 1;
    atomic_init(&queue->head, 0);
    atomic_init(&queue->tail, 0);
    atomic_init(&queue->dropped, 0);
    queue->overflowed = 0;
    return 1;
}

static void pushRecord(BtrcMidiQueue *queue, const BtrcMidiRecord *record) {
    unsigned tail = atomic_load_explicit(&queue->tail, memory_order_relaxed);
    unsigned head = atomic_load_explicit(&queue->head, memory_order_acquire);
    if (tail - head > queue->mask) {
        atomic_fetch_add_explicit(&queue->dropped, 1, memory_order_relaxed);
        queue->overflowed = 1;
        return;
    }
    BtrcMidiRecord *slot = &queue->slots[tail & queue->mask];
    *slot = *record;
    if (queue->overflowed) {
        slot->flags |= BTRC_MIDI_AFTER_OVERFLOW;
        queue->overflowed = 0;
    }
    atomic_store_explicit(&queue->tail, tail + 1, memory_order_release);
}

int btrcMidiQueuePop(void *opaque, void *message) {
    BtrcMidiQueue *queue = opaque;
    if (!queue || !message) return 0;
    unsigned head = atomic_load_explicit(&queue->head, memory_order_relaxed);
    unsigned tail = atomic_load_explicit(&queue->tail, memory_order_acquire);
    if (head == tail) return 0;
    memcpy(message, &queue->slots[head & queue->mask], sizeof(BtrcMidiRecord));
    atomic_store_explicit(&queue->head, head + 1, memory_order_release);
    return 1;
}

unsigned btrcMidiQueueLength(void *opaque) {
    BtrcMidiQueue *queue = opaque;
    if (!queue) return 0;
    unsigned head = atomic_load_explicit(&queue->head, memory_order_acquire);
    unsigned tail = atomic_load_explicit(&queue->tail, memory_order_acquire);
    return tail - head;
}

unsigned long long btrcMidiQueueDropped(void *opaque) {
    BtrcMidiQueue *queue = opaque;
    return queue ? atomic_load_explicit(&queue->dropped, memory_order_relaxed) : 0ULL;
}

/* ── the parser ─────────────────────────────────────────────────────────── */

static void emitChunk(BtrcMidiParser *parser, unsigned flags, unsigned long long timestamp, BtrcMidiSink sink,
                      void *context) {
    BtrcMidiRecord record = {timestamp, parser->chunkLength, BTRC_MIDI_SYSEX | flags, {0}};
    if (!parser->sysexStarted) record.flags |= BTRC_MIDI_SYSEX_START;
    memcpy(record.bytes, parser->chunk, parser->chunkLength);
    parser->sysexStarted = 1;
    parser->chunkLength = 0;
    sink(context, &record);
}

void btrcMidiParse(BtrcMidiParser *parser, const unsigned char *bytes, size_t length, unsigned long long timestamp,
                   BtrcMidiSink sink, void *context) {
    for (size_t index = 0; index < length; index++) {
        unsigned char byte = bytes[index];
        if (byte >= 0xF8) {
            /* A System Realtime byte may fall anywhere, even inside another
             * message, and changes no parser state. 0xF9 and 0xFD are undefined. */
            if (byte != 0xF9 && byte != 0xFD) {
                BtrcMidiRecord record = {timestamp, 1, 0, {byte}};
                sink(context, &record);
            }
            continue;
        }
        if (byte & 0x80) {
            if (parser->inSysex) {
                parser->inSysex = 0;
                parser->status = 0;
                if (byte == 0xF7) {
                    parser->chunk[parser->chunkLength++] = byte;
                    emitChunk(parser, BTRC_MIDI_SYSEX_END, timestamp, sink, context);
                    continue;
                }
                /* Any other status byte ends an unfinished System Exclusive. */
                emitChunk(parser, BTRC_MIDI_SYSEX_END | BTRC_MIDI_SYSEX_ABORTED, timestamp, sink, context);
            }
            parser->have = 0;
            if (byte == 0xF0) {
                parser->inSysex = 1;
                parser->sysexStarted = 0;
                parser->status = 0;
                parser->chunk[0] = byte;
                parser->chunkLength = 1;
            } else if (byte >= 0xF0) {
                /* System Common cancels running status. 0xF4, 0xF5 and a stray
                 * 0xF7 carry nothing. */
                parser->status = 0;
                if (byte == 0xF6) {
                    BtrcMidiRecord record = {timestamp, 1, 0, {byte}};
                    sink(context, &record);
                } else if (byte == 0xF1 || byte == 0xF3) {
                    parser->status = byte;
                    parser->need = 1;
                } else if (byte == 0xF2) {
                    parser->status = byte;
                    parser->need = 2;
                }
            } else {
                parser->status = byte;
                parser->need = (byte & 0xE0) == 0xC0 ? 1 : 2;
            }
            continue;
        }
        if (parser->inSysex) {
            parser->chunk[parser->chunkLength++] = byte;
            if (parser->chunkLength == sizeof parser->chunk) emitChunk(parser, 0, timestamp, sink, context);
            continue;
        }
        if (!parser->status) continue; /* data with no status to belong to */
        parser->data[parser->have++] = byte;
        if (parser->have < parser->need) continue;
        BtrcMidiRecord record = {timestamp, 1u + parser->need, 0, {parser->status, parser->data[0], parser->data[1]}};
        if (parser->need == 1) record.bytes[2] = 0;
        sink(context, &record);
        parser->have = 0;
        if (parser->status >= 0xF0) parser->status = 0; /* System Common does not run */
    }
}

/* ── delivery ───────────────────────────────────────────────────────────── */

void btrcMidiDeliverRecord(struct BtrcMidiInputStorage *port, const BtrcMidiRecord *record) {
    pushRecord(&port->queue, record);
}

static void deliverSink(void *context, const BtrcMidiRecord *record) {
    pushRecord(&((struct BtrcMidiInputStorage *)context)->queue, record);
}

void btrcMidiDeliverBytes(struct BtrcMidiInputStorage *port, const unsigned char *bytes, size_t length,
                          unsigned long long timestamp) {
    btrcMidiParse(&port->parser, bytes, length, timestamp, deliverSink, port);
}

/* ── the inventory ──────────────────────────────────────────────────────── */

int btrcMidiAppend(BtrcMidiInventory inventory, const BtrcMidiDeviceRow *row) {
    if (inventory->count == inventory->capacity) {
        int capacity = inventory->capacity ? inventory->capacity * 2 : 8;
        BtrcMidiDeviceRow *rows = realloc(inventory->rows, (size_t)capacity * sizeof *rows);
        if (!rows) return 0;
        inventory->rows = rows;
        inventory->capacity = capacity;
    }
    inventory->rows[inventory->count++] = *row;
    return 1;
}

int btrcMidiEnumerate(BtrcMidiInventory *inventory) {
    if (!inventory) return BTRC_MIDI_INVALID;
    *inventory = NULL;
    BtrcMidiInventory rows = calloc(1, sizeof *rows);
    if (!rows) return BTRC_MIDI_FAILED;
    int status = retainBackend();
    if (status == BTRC_MIDI_OK) {
        status = btrcPlatformMidiEnumerate(rows);
        releaseBackend();
    }
    if (status != BTRC_MIDI_OK) {
        btrcMidiInventoryFree(rows);
        return status;
    }
    *inventory = rows;
    return BTRC_MIDI_OK;
}

void btrcMidiInventoryFree(BtrcMidiInventory inventory) {
    if (!inventory) return;
    free(inventory->rows);
    free(inventory);
}

int btrcMidiInventoryCount(BtrcMidiInventory inventory) { return inventory ? inventory->count : 0; }

int btrcMidiInventoryAt(BtrcMidiInventory inventory, int index, BtrcMidiDeviceRow *row) {
    if (!inventory || !row || index < 0 || index >= inventory->count) return BTRC_MIDI_INVALID;
    *row = inventory->rows[index];
    return BTRC_MIDI_OK;
}

/* ── the watch ──────────────────────────────────────────────────────────── */

int btrcMidiWatchOpen(BtrcMidiWatch *watch) {
    if (!watch) return BTRC_MIDI_INVALID;
    *watch = NULL;
    BtrcMidiWatch opened = calloc(1, sizeof *opened);
    if (!opened) return BTRC_MIDI_FAILED;
    int status = retainBackend();
    if (status != BTRC_MIDI_OK) {
        free(opened);
        return status;
    }
    opened->open = 1;
    *watch = opened;
    return BTRC_MIDI_OK;
}

unsigned long long btrcMidiWatchChanges(BtrcMidiWatch watch) { return watch ? btrcPlatformMidiChanges() : 0ULL; }

void btrcMidiWatchClose(BtrcMidiWatch watch) {
    if (!watch) return;
    releaseBackend();
    free(watch);
}

/* ── ports ──────────────────────────────────────────────────────────────── */

/* Exactly one of a device id and a virtual port's name. */
static int validTarget(const char *id, const char *name) {
    if (id && id[0]) return !name || !name[0];
    return name && name[0];
}

int btrcMidiInputOpen(const char *id, const char *name, unsigned capacity, BtrcMidiInputPort *port) {
    if (!port) return BTRC_MIDI_INVALID;
    *port = NULL;
    if (!validTarget(id, name) || capacity == 0 || capacity > 65536u) return BTRC_MIDI_INVALID;
    int virtualPort = !(id && id[0]);
    if (virtualPort && !btrcPlatformMidiVirtualPorts()) return BTRC_MIDI_UNSUPPORTED;
    BtrcMidiInputPort opened = calloc(1, sizeof *opened);
    if (!opened || !openQueue(&opened->queue, capacity)) {
        free(opened);
        return BTRC_MIDI_FAILED;
    }
    int status = retainBackend();
    if (status == BTRC_MIDI_OK) {
        if (virtualPort) btrcMidiCopyText(opened->row.name, sizeof opened->row.name, name);
        status = btrcPlatformMidiInputOpen(opened, virtualPort ? NULL : id);
        if (status != BTRC_MIDI_OK) releaseBackend();
    }
    if (status != BTRC_MIDI_OK) {
        free(opened->queue.slots);
        free(opened);
        return status;
    }
    *port = opened;
    return BTRC_MIDI_OK;
}

void *btrcMidiInputQueue(BtrcMidiInputPort port) { return port ? &port->queue : NULL; }

int btrcMidiInputRow(BtrcMidiInputPort port, BtrcMidiDeviceRow *row) {
    if (!port || !row) return BTRC_MIDI_INVALID;
    *row = port->row;
    return BTRC_MIDI_OK;
}

void btrcMidiInputClose(BtrcMidiInputPort port) {
    if (!port) return;
    btrcPlatformMidiInputClose(port);
    releaseBackend();
    free(port->queue.slots);
    free(port);
}

int btrcMidiOutputOpen(const char *id, const char *name, BtrcMidiOutputPort *port) {
    if (!port) return BTRC_MIDI_INVALID;
    *port = NULL;
    if (!validTarget(id, name)) return BTRC_MIDI_INVALID;
    int virtualPort = !(id && id[0]);
    if (virtualPort && !btrcPlatformMidiVirtualPorts()) return BTRC_MIDI_UNSUPPORTED;
    BtrcMidiOutputPort opened = calloc(1, sizeof *opened);
    if (!opened) return BTRC_MIDI_FAILED;
    int status = retainBackend();
    if (status == BTRC_MIDI_OK) {
        if (virtualPort) btrcMidiCopyText(opened->row.name, sizeof opened->row.name, name);
        status = btrcPlatformMidiOutputOpen(opened, virtualPort ? NULL : id);
        if (status != BTRC_MIDI_OK) releaseBackend();
    }
    if (status != BTRC_MIDI_OK) {
        free(opened);
        return status;
    }
    *port = opened;
    return BTRC_MIDI_OK;
}

int btrcMidiOutputRow(BtrcMidiOutputPort port, BtrcMidiDeviceRow *row) {
    if (!port || !row) return BTRC_MIDI_INVALID;
    *row = port->row;
    return BTRC_MIDI_OK;
}

enum { SendBatch = 32 };

typedef struct SendState {
    struct BtrcMidiOutputStorage *port;
    BtrcMidiRecord records[SendBatch];
    unsigned count;
    int status;
} SendState;

static void sendSink(void *context, const BtrcMidiRecord *record) {
    SendState *state = context;
    /* An abandoned System Exclusive was never finished by the caller; its
     * bytes already left, so there is nothing to send for the marker. */
    if ((record->flags & BTRC_MIDI_SYSEX_ABORTED) && record->length == 0) return;
    if (state->count == SendBatch) {
        if (state->status == BTRC_MIDI_OK) {
            state->status = btrcPlatformMidiOutputSend(state->port, state->records, state->count, 0);
        }
        state->count = 0;
    }
    state->records[state->count++] = *record;
}

int btrcMidiOutputSend(BtrcMidiOutputPort port, const char *bytes, int length) {
    if (!port || length < 0 || (length > 0 && !bytes)) return BTRC_MIDI_INVALID;
    SendState state;
    state.port = port;
    state.count = 0;
    state.status = BTRC_MIDI_OK;
    btrcMidiParse(&port->parser, (const unsigned char *)bytes, (size_t)length, 0ULL, sendSink, &state);
    if (state.status == BTRC_MIDI_OK) {
        state.status = btrcPlatformMidiOutputSend(port, state.records, state.count, 1);
    }
    return state.status;
}

void btrcMidiOutputClose(BtrcMidiOutputPort port) {
    if (!port) return;
    btrcPlatformMidiOutputClose(port);
    releaseBackend();
    free(port);
}
