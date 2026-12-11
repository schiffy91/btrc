#ifndef BTRC_NATIVE_MIDI_H
#define BTRC_NATIVE_MIDI_H

/* The one MIDI boundary every platform implements. MidiCore.c owns the queue,
 * the byte-stream parser and the argument checks; each platform file supplies
 * the btrcPlatformMidi* hooks declared in MidiCorePrivate.h. */

typedef struct BtrcMidiInventoryStorage *BtrcMidiInventory;
typedef struct BtrcMidiWatchStorage *BtrcMidiWatch;
typedef struct BtrcMidiInputStorage *BtrcMidiInputPort;
typedef struct BtrcMidiOutputStorage *BtrcMidiOutputPort;

typedef struct BtrcMidiDeviceRow {
    char id[256], name[256], manufacturer[256];
    int input, output, isVirtual;
} BtrcMidiDeviceRow;

enum {
    BTRC_MIDI_OK,
    BTRC_MIDI_INVALID,
    BTRC_MIDI_MISSING,
    BTRC_MIDI_DENIED,
    BTRC_MIDI_UNAVAILABLE,
    BTRC_MIDI_UNSUPPORTED,
    BTRC_MIDI_BUSY,
    BTRC_MIDI_CLOSED,
    BTRC_MIDI_FAILED
};

enum {
    BTRC_MIDI_BACKEND_COREMIDI = 1,
    BTRC_MIDI_BACKEND_ALSA,
    BTRC_MIDI_BACKEND_WINMM,
    BTRC_MIDI_BACKEND_AMIDI,
    BTRC_MIDI_BACKEND_WEBMIDI
};

/* Message flags, as Library.Media.MIDI.MidiMessage documents them. */
enum {
    BTRC_MIDI_SYSEX = 1,
    BTRC_MIDI_SYSEX_START = 2,
    BTRC_MIDI_SYSEX_END = 4,
    BTRC_MIDI_SYSEX_ABORTED = 8,
    BTRC_MIDI_AFTER_OVERFLOW = 16
};

int btrcMidiBackend(void);
int btrcMidiVirtualPorts(void);
/* The host clock the audio providers stamp their periods with, in nanoseconds. */
unsigned long long btrcMidiNowNanoseconds(void);

int btrcMidiEnumerate(BtrcMidiInventory *inventory);
void btrcMidiInventoryFree(BtrcMidiInventory inventory);
int btrcMidiInventoryCount(BtrcMidiInventory inventory);
int btrcMidiInventoryAt(BtrcMidiInventory inventory, int index, BtrcMidiDeviceRow *row);

/* A watch keeps the platform's device notifications running. */
int btrcMidiWatchOpen(BtrcMidiWatch *watch);
unsigned long long btrcMidiWatchChanges(BtrcMidiWatch watch);
void btrcMidiWatchClose(BtrcMidiWatch watch);

/* A null id with a name creates a virtual port where the platform has them. */
int btrcMidiInputOpen(const char *id, const char *name, unsigned capacity, BtrcMidiInputPort *port);
void *btrcMidiInputQueue(BtrcMidiInputPort port);
int btrcMidiInputRow(BtrcMidiInputPort port, BtrcMidiDeviceRow *row);
/* Returns once no delivery into the port's queue is running or can start. */
void btrcMidiInputClose(BtrcMidiInputPort port);

int btrcMidiOutputOpen(const char *id, const char *name, BtrcMidiOutputPort *port);
int btrcMidiOutputRow(BtrcMidiOutputPort port, BtrcMidiDeviceRow *row);
/* `bytes` is a MIDI 1.0 byte stream: running status is accepted and a System
 * Exclusive message may span calls. */
int btrcMidiOutputSend(BtrcMidiOutputPort port, const char *bytes, int length);
void btrcMidiOutputClose(BtrcMidiOutputPort port);

/* The consumer side of an input's queue: one thread, no locks, no allocation.
 * `message` receives the 32 bytes of a `struct MidiMessage`. */
int btrcMidiQueuePop(void *queue, void *message);
unsigned btrcMidiQueueLength(void *queue);
unsigned long long btrcMidiQueueDropped(void *queue);
#endif
