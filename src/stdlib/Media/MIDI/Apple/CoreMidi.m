/* CoreMIDI for macOS, iOS and iPadOS, through the MIDI 1.0 protocol event-list
 * API. One thread owns the client and runs its run loop: CoreMIDI updates a
 * process's endpoint list and sends its notifications only through the run
 * loop of the thread that created the client. */
#import <CoreFoundation/CoreFoundation.h>
#import <CoreMIDI/CoreMIDI.h>
#import <Foundation/Foundation.h>
#import <mach/mach_time.h>
#import <pthread.h>
#import <unistd.h>
#include "../Native/MidiCorePrivate.h"

/* A gate's data object arrives owned from alloc/init. With automatic
 * reference counting the port's own hold on it has to be taken explicitly. */
#if __has_feature(objc_arc)
#define BTRC_MIDI_HOLD(object) ((void *)CFBridgingRetain(object))
#else
#define BTRC_MIDI_HOLD(object) ((void *)(object))
#endif

/* Stands between a CoreMIDI read block and the port it feeds. CoreMIDI does
 * not say when a disposed port's block stops running, so the block reaches
 * the port only through a gate it keeps alive itself: the gate lives in an
 * NSMutableData the block captures, which CoreMIDI's copy of the block
 * retains until that copy is destroyed. Close shuts the gate and waits for a
 * running delivery to leave; a later one finds the gate shut. */
typedef struct Gate {
    atomic_int inflight, closed;
    struct BtrcMidiInputStorage *port;
} Gate;

typedef struct AppleInput {
    MIDIPortRef port;
    MIDIEndpointRef source, destination;
    Gate *gate;
    void *gateOwner;
} AppleInput;

typedef struct AppleOutput {
    MIDIPortRef port;
    MIDIEndpointRef destination, source;
    int sysexOpen;
} AppleOutput;

static struct {
    MIDIClientRef client;
    atomic_int state; /* 0 not started or starting, 1 running, 2 failed */
} apple;
static atomic_ullong changes;

int btrcPlatformMidiBackend(void) { return BTRC_MIDI_BACKEND_COREMIDI; }
int btrcPlatformMidiVirtualPorts(void) { return 1; }

static unsigned long long hostNanoseconds(uint64_t ticks) {
    static mach_timebase_info_data_t timebase;
    if (!timebase.denom && mach_timebase_info(&timebase) != KERN_SUCCESS) return 0ULL;
    return (ticks / timebase.denom) * timebase.numer + (ticks % timebase.denom) * timebase.numer / timebase.denom;
}

unsigned long long btrcPlatformMidiNow(void) { return hostNanoseconds(mach_absolute_time()); }

/* ── the client thread ──────────────────────────────────────────────────── */

/* CoreMIDI delivers a process's notifications, and refreshes its endpoint
 * list, on the run loop of the thread that created the process's first
 * client. A later client on another thread gets neither. So the first use
 * starts one thread that creates the client and runs a run loop, and both
 * last until the process exits. */
static void idlePerform(void *info) { (void)info; }

static void *clientThread(void *argument) {
    (void)argument;
    @autoreleasepool {
        OSStatus status = MIDIClientCreateWithBlock(CFSTR("btrc MIDI"), &apple.client, ^(const MIDINotification *note) {
          if (note->messageID == kMIDIMsgSetupChanged || note->messageID == kMIDIMsgObjectAdded ||
              note->messageID == kMIDIMsgObjectRemoved) {
              atomic_fetch_add(&changes, 1);
          }
        });
        /* MIDIServer exits about five seconds after its last client leaves.
         * A process whose first connection lands in that exit gets -304 here
         * and every later call fails the same way, MIDIRestart included, so
         * the process reports MIDI as unavailable for its whole life. */
        if (status != noErr) {
            atomic_store(&apple.state, 2);
            return NULL;
        }
        /* A run loop with no source returns at once; this one keeps it waiting. */
        CFRunLoopSourceContext context = {0};
        context.perform = idlePerform;
        CFRunLoopSourceRef idle = CFRunLoopSourceCreate(kCFAllocatorDefault, 0, &context);
        if (!idle) {
            MIDIClientDispose(apple.client);
            apple.client = 0;
            atomic_store(&apple.state, 2);
            return NULL;
        }
        CFRunLoopAddSource(CFRunLoopGetCurrent(), idle, kCFRunLoopDefaultMode);
        CFRelease(idle);
        atomic_store(&apple.state, 1);
        for (;;) {
            @autoreleasepool {
                CFRunLoopRunInMode(kCFRunLoopDefaultMode, 3600.0, false);
            }
        }
    }
    return NULL;
}

int btrcPlatformMidiStart(void) {
    if (atomic_load(&apple.state) == 1) return BTRC_MIDI_OK;
    atomic_store(&apple.state, 0);
    pthread_t thread;
    if (pthread_create(&thread, NULL, clientThread, NULL) != 0) return BTRC_MIDI_FAILED;
    while (atomic_load(&apple.state) == 0) usleep(200);
    if (atomic_load(&apple.state) == 2) {
        pthread_join(thread, NULL);
        return BTRC_MIDI_UNAVAILABLE;
    }
    pthread_detach(thread);
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiStop(void) {}

unsigned long long btrcPlatformMidiChanges(void) { return atomic_load(&changes); }

/* iOS refuses a virtual endpoint to an application whose Info.plist does not
 * list `audio` under UIBackgroundModes; that is kMIDINotPermitted. */
static int statusOf(OSStatus status) {
    if (status == noErr) return BTRC_MIDI_OK;
    if (status == kMIDINotPermitted) return BTRC_MIDI_DENIED;
    if (status == kMIDIObjectNotFound || status == kMIDIInvalidPort) return BTRC_MIDI_MISSING;
    if (status == kMIDIServerStartErr || status == kMIDIInvalidClient) return BTRC_MIDI_UNAVAILABLE;
    return BTRC_MIDI_FAILED;
}

/* ── endpoints ──────────────────────────────────────────────────────────── */

static void copyProperty(MIDIObjectRef object, CFStringRef property, char *target, size_t size) {
    CFStringRef text = NULL;
    target[0] = '\0';
    if (MIDIObjectGetStringProperty(object, property, &text) != noErr || !text) return;
    char buffer[1024];
    if (CFStringGetCString(text, buffer, sizeof buffer, kCFStringEncodingUTF8)) btrcMidiCopyText(target, size, buffer);
    CFRelease(text);
}

static int describe(MIDIEndpointRef endpoint, int input, BtrcMidiDeviceRow *row) {
    SInt32 unique = 0;
    SInt32 hidden = 0;
    memset(row, 0, sizeof *row);
    if (MIDIObjectGetIntegerProperty(endpoint, kMIDIPropertyUniqueID, &unique) != noErr) return 0;
    if (MIDIObjectGetIntegerProperty(endpoint, kMIDIPropertyPrivate, &hidden) == noErr && hidden) return 0;
    snprintf(row->id, sizeof row->id, "coremidi:%d", (int)unique);
    copyProperty(endpoint, kMIDIPropertyDisplayName, row->name, sizeof row->name);
    if (!row->name[0]) copyProperty(endpoint, kMIDIPropertyName, row->name, sizeof row->name);
    copyProperty(endpoint, kMIDIPropertyManufacturer, row->manufacturer, sizeof row->manufacturer);
    MIDIEntityRef entity = 0;
    row->isVirtual = MIDIEndpointGetEntity(endpoint, &entity) != noErr || entity == 0;
    row->input = input;
    row->output = !input;
    return 1;
}

int btrcPlatformMidiEnumerate(BtrcMidiInventory inventory) {
    BtrcMidiDeviceRow row;
    ItemCount sources = MIDIGetNumberOfSources();
    for (ItemCount index = 0; index < sources; index++) {
        MIDIEndpointRef endpoint = MIDIGetSource(index);
        if (endpoint && describe(endpoint, 1, &row) && !btrcMidiAppend(inventory, &row)) return BTRC_MIDI_FAILED;
    }
    ItemCount destinations = MIDIGetNumberOfDestinations();
    for (ItemCount index = 0; index < destinations; index++) {
        MIDIEndpointRef endpoint = MIDIGetDestination(index);
        if (endpoint && describe(endpoint, 0, &row) && !btrcMidiAppend(inventory, &row)) return BTRC_MIDI_FAILED;
    }
    return BTRC_MIDI_OK;
}

/* The endpoint a `coremidi:<unique id>` names, when it is of the wanted kind. */
static MIDIEndpointRef findEndpoint(const char *id, int input) {
    static const char prefix[] = "coremidi:";
    if (strncmp(id, prefix, sizeof prefix - 1) != 0) return 0;
    char *end = NULL;
    long unique = strtol(id + sizeof prefix - 1, &end, 10);
    if (end == id + sizeof prefix - 1 || *end != '\0' || unique < INT32_MIN || unique > INT32_MAX) return 0;
    MIDIObjectRef object = 0;
    MIDIObjectType type = kMIDIObjectType_Other;
    if (MIDIObjectFindByUniqueID((MIDIUniqueID)unique, &object, &type) != noErr || !object) return 0;
    if (input && type != kMIDIObjectType_Source && type != kMIDIObjectType_ExternalSource) return 0;
    if (!input && type != kMIDIObjectType_Destination && type != kMIDIObjectType_ExternalDestination) return 0;
    return (MIDIEndpointRef)object;
}

static CFStringRef createName(const char *text) {
    return CFStringCreateWithCString(kCFAllocatorDefault, text, kCFStringEncodingUTF8);
}

/* ── input ──────────────────────────────────────────────────────────────── */

static const unsigned char packetWords[16] = {1, 1, 1, 2, 2, 4, 1, 1, 2, 2, 2, 3, 3, 4, 4, 4};

/* Rewrites one event list as the MIDI 1.0 byte stream it stands for. */
static void deliverList(struct BtrcMidiInputStorage *port, const MIDIEventList *list) {
    const MIDIEventPacket *packet = &list->packet[0];
    for (UInt32 index = 0; index < list->numPackets; index++) {
        unsigned long long time = hostNanoseconds(packet->timeStamp ? packet->timeStamp : mach_absolute_time());
        UInt32 at = 0;
        while (at < packet->wordCount) {
            UInt32 word = packet->words[at];
            unsigned type = word >> 28;
            unsigned size = packetWords[type];
            if (at + size > packet->wordCount) break;
            unsigned char bytes[8];
            size_t length = 0;
            unsigned char status = (unsigned char)(word >> 16);
            if (type == 2 && status >= 0x80 && status < 0xF0) {
                bytes[length++] = status;
                bytes[length++] = (unsigned char)((word >> 8) & 0x7F);
                if ((status & 0xE0) != 0xC0) bytes[length++] = (unsigned char)(word & 0x7F);
            } else if (type == 1 && status >= 0xF1 && status != 0xF7) {
                bytes[length++] = status;
                if (status == 0xF1 || status == 0xF2 || status == 0xF3) bytes[length++] = (unsigned char)((word >> 8) & 0x7F);
                if (status == 0xF2) bytes[length++] = (unsigned char)(word & 0x7F);
            } else if (type == 3) {
                unsigned form = (word >> 20) & 0xF;
                unsigned count = (word >> 16) & 0xF;
                UInt32 second = packet->words[at + 1];
                if (count <= 6 && form <= 3) {
                    unsigned char payload[6] = {(unsigned char)(word >> 8),    (unsigned char)word,
                                                (unsigned char)(second >> 24), (unsigned char)(second >> 16),
                                                (unsigned char)(second >> 8),  (unsigned char)second};
                    if (form == 0 || form == 1) bytes[length++] = 0xF0;
                    for (unsigned byte = 0; byte < count; byte++) bytes[length++] = payload[byte] & 0x7F;
                    if (form == 0 || form == 3) bytes[length++] = 0xF7;
                }
            }
            if (length > 0) btrcMidiDeliverBytes(port, bytes, length, time);
            at += size;
        }
        packet = MIDIEventPacketNext(packet);
    }
}

static void closeInput(AppleInput *input) {
    if (input->source) MIDIPortDisconnectSource(input->port, input->source);
    if (input->port) MIDIPortDispose(input->port);
    if (input->destination) MIDIEndpointDispose(input->destination);
    if (input->gate) {
        atomic_store(&input->gate->closed, 1);
        while (atomic_load(&input->gate->inflight) != 0) usleep(100);
    }
    if (input->gateOwner) CFRelease((CFTypeRef)input->gateOwner);
    free(input);
}

int btrcPlatformMidiInputOpen(struct BtrcMidiInputStorage *port, const char *id) {
    AppleInput *input = calloc(1, sizeof *input);
    if (!input) return BTRC_MIDI_FAILED;
    int status = BTRC_MIDI_FAILED;
    NSMutableData *owner = [[NSMutableData alloc] initWithLength:sizeof(Gate)];
    if (!owner) {
        free(input);
        return BTRC_MIDI_FAILED;
    }
    Gate *gate = owner.mutableBytes;
    gate->port = port;
    input->gate = gate;
    input->gateOwner = BTRC_MIDI_HOLD(owner);
    /* These stores publish the gate and the port's queue: CoreMIDI's thread
     * touches the counter first, so everything written above comes before
     * anything it reads. */
    atomic_store(&gate->closed, 0);
    atomic_store(&gate->inflight, 0);
    /* CoreMIDI copies the block, and the copy retains `owner`, whose bytes
     * are the gate. */
    MIDIReceiveBlock receiver = ^(const MIDIEventList *list, void *connection) {
      (void)connection;
      (void)owner;
      atomic_fetch_add(&gate->inflight, 1);
      if (!atomic_load(&gate->closed)) deliverList(gate->port, list);
      atomic_fetch_sub(&gate->inflight, 1);
    };
    if (id) {
        MIDIEndpointRef source = findEndpoint(id, 1);
        if (!source) {
            status = BTRC_MIDI_MISSING;
        } else {
            status = statusOf(MIDIInputPortCreateWithProtocol(apple.client, CFSTR("btrc MIDI input"),
                                                              kMIDIProtocol_1_0, &input->port, receiver));
            if (status == BTRC_MIDI_OK) status = statusOf(MIDIPortConnectSource(input->port, source, NULL));
            if (status == BTRC_MIDI_OK && !describe(source, 1, &port->row)) status = BTRC_MIDI_MISSING;
            if (status == BTRC_MIDI_OK) input->source = source;
        }
    } else {
        CFStringRef name = createName(port->row.name);
        if (name) {
            status = statusOf(MIDIDestinationCreateWithProtocol(apple.client, name, kMIDIProtocol_1_0,
                                                                &input->destination, receiver));
            if (status == BTRC_MIDI_OK && !describe(input->destination, 0, &port->row)) status = BTRC_MIDI_FAILED;
            /* The program reads from it; other programs see a destination. */
            port->row.input = 1;
            port->row.output = 0;
            CFRelease(name);
        }
    }
    if (status != BTRC_MIDI_OK) {
        closeInput(input);
        return status;
    }
    port->platform = input;
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiInputClose(struct BtrcMidiInputStorage *port) {
    closeInput(port->platform);
    port->platform = NULL;
}

/* ── output ─────────────────────────────────────────────────────────────── */

static void closeOutput(AppleOutput *output) {
    if (output->port) MIDIPortDispose(output->port);
    if (output->source) MIDIEndpointDispose(output->source);
    free(output);
}

int btrcPlatformMidiOutputOpen(struct BtrcMidiOutputStorage *port, const char *id) {
    AppleOutput *output = calloc(1, sizeof *output);
    if (!output) return BTRC_MIDI_FAILED;
    int status = BTRC_MIDI_FAILED;
    if (id) {
        MIDIEndpointRef destination = findEndpoint(id, 0);
        if (!destination) {
            status = BTRC_MIDI_MISSING;
        } else {
            status = statusOf(MIDIOutputPortCreate(apple.client, CFSTR("btrc MIDI output"), &output->port));
            if (status == BTRC_MIDI_OK && !describe(destination, 0, &port->row)) status = BTRC_MIDI_MISSING;
            if (status == BTRC_MIDI_OK) output->destination = destination;
        }
    } else {
        CFStringRef name = createName(port->row.name);
        if (name) {
            status = statusOf(MIDISourceCreateWithProtocol(apple.client, name, kMIDIProtocol_1_0, &output->source));
            if (status == BTRC_MIDI_OK && !describe(output->source, 1, &port->row)) status = BTRC_MIDI_FAILED;
            /* The program writes to it; other programs see a source. */
            port->row.input = 0;
            port->row.output = 1;
            CFRelease(name);
        }
    }
    if (status != BTRC_MIDI_OK) {
        closeOutput(output);
        return status;
    }
    port->platform = output;
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiOutputClose(struct BtrcMidiOutputStorage *port) {
    closeOutput(port->platform);
    port->platform = NULL;
}

typedef struct EventBatch {
    AppleOutput *output;
    MIDIEventList *list;
    MIDIEventPacket *packet;
    size_t size;
    int status;
} EventBatch;

static void flushBatch(EventBatch *batch) {
    if (batch->list->numPackets > 0) {
        OSStatus sent = batch->output->source ? MIDIReceivedEventList(batch->output->source, batch->list)
                                              : MIDISendEventList(batch->output->port, batch->output->destination,
                                                                  batch->list);
        if (sent != noErr) batch->status = BTRC_MIDI_FAILED;
    }
    batch->packet = MIDIEventListInit(batch->list, kMIDIProtocol_1_0);
}

static void addWords(EventBatch *batch, const UInt32 *words, ByteCount count) {
    MIDIEventPacket *next = MIDIEventListAdd(batch->list, batch->size, batch->packet, 0, count, words);
    if (!next) {
        flushBatch(batch);
        next = MIDIEventListAdd(batch->list, batch->size, batch->packet, 0, count, words);
        if (!next) {
            batch->status = BTRC_MIDI_FAILED;
            return;
        }
    }
    batch->packet = next;
}

/* One System Exclusive packet: `form` is 0 complete, 1 start, 2 continue, 3 end. */
static void addSysex(EventBatch *batch, unsigned form, const unsigned char *bytes, unsigned count) {
    unsigned char payload[6] = {0};
    memcpy(payload, bytes, count);
    UInt32 words[2] = {(UInt32)0x30000000u | (UInt32)(form << 20) | (UInt32)(count << 16) | (UInt32)(payload[0] << 8) |
                           payload[1],
                       ((UInt32)payload[2] << 24) | ((UInt32)payload[3] << 16) | ((UInt32)payload[4] << 8) | payload[5]};
    addWords(batch, words, 2);
}

int btrcPlatformMidiOutputSend(struct BtrcMidiOutputStorage *port, const BtrcMidiRecord *records, unsigned count,
                               int flush) {
    (void)flush;
    AppleOutput *output = port->platform;
    UInt32 storage[1024];
    EventBatch batch = {output, (MIDIEventList *)storage, NULL, sizeof storage, BTRC_MIDI_OK};
    batch.packet = MIDIEventListInit(batch.list, kMIDIProtocol_1_0);
    for (unsigned index = 0; index < count; index++) {
        const BtrcMidiRecord *record = &records[index];
        if (!(record->flags & BTRC_MIDI_SYSEX)) {
            unsigned char status = record->bytes[0];
            UInt32 word = (status >= 0xF0 ? (UInt32)0x10000000u : (UInt32)0x20000000u) | ((UInt32)status << 16) |
                          ((UInt32)record->bytes[1] << 8) | record->bytes[2];
            addWords(&batch, &word, 1);
            continue;
        }
        const unsigned char *bytes = record->bytes;
        unsigned length = record->length;
        int ends = (record->flags & BTRC_MIDI_SYSEX_END) != 0;
        if ((record->flags & BTRC_MIDI_SYSEX_START) && length > 0) {
            bytes++;
            length--;
        }
        if (ends && !(record->flags & BTRC_MIDI_SYSEX_ABORTED) && length > 0) length--;
        while (length > 6 || (length > 0 && !ends)) {
            unsigned taken = length > 6 ? 6 : length;
            addSysex(&batch, output->sysexOpen ? 2 : 1, bytes, taken);
            output->sysexOpen = 1;
            bytes += taken;
            length -= taken;
        }
        if (ends) {
            addSysex(&batch, output->sysexOpen ? 3 : 0, bytes, length);
            output->sysexOpen = 0;
        }
    }
    flushBatch(&batch);
    return batch.status;
}
