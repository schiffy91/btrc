#ifndef BTRC_NATIVE_MIDI_CORE_PRIVATE_H
#define BTRC_NATIVE_MIDI_CORE_PRIVATE_H
#include "Midi.h"
#include <stdatomic.h>
#include <stddef.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* One queued message or System Exclusive chunk: `struct MidiMessage` in BTRC. */
typedef struct BtrcMidiRecord {
    unsigned long long timestampNanoseconds;
    unsigned int length;
    unsigned int flags;
    unsigned char bytes[16];
} BtrcMidiRecord;

/* A single-producer single-consumer ring. The platform's delivery thread is
 * the producer; whoever polls the input is the consumer. */
typedef struct BtrcMidiQueue {
    atomic_uint head, tail;
    atomic_ullong dropped;
    unsigned mask;
    int overflowed; /* producer only */
    BtrcMidiRecord *slots;
} BtrcMidiQueue;

/* Turns a MIDI 1.0 byte stream into records. */
typedef struct BtrcMidiParser {
    unsigned char status, have, need, inSysex, sysexStarted;
    unsigned char data[2];
    unsigned char chunk[16];
    unsigned chunkLength;
} BtrcMidiParser;

typedef void (*BtrcMidiSink)(void *context, const BtrcMidiRecord *record);

struct BtrcMidiInventoryStorage {
    BtrcMidiDeviceRow *rows;
    int count, capacity;
};

struct BtrcMidiInputStorage {
    BtrcMidiQueue queue;
    BtrcMidiParser parser; /* delivery thread only */
    BtrcMidiDeviceRow row;
    void *platform;
};

struct BtrcMidiOutputStorage {
    BtrcMidiParser parser;
    BtrcMidiDeviceRow row;
    void *platform;
};

void btrcMidiParse(BtrcMidiParser *parser, const unsigned char *bytes, size_t length, unsigned long long timestamp,
                   BtrcMidiSink sink, void *context);
int btrcMidiAppend(BtrcMidiInventory inventory, const BtrcMidiDeviceRow *row);
/* Copies at most size - 1 bytes and never splits a UTF-8 sequence. */
void btrcMidiCopyText(char *target, size_t size, const char *source);

/* What a platform's delivery thread calls. */
void btrcMidiDeliverRecord(struct BtrcMidiInputStorage *port, const BtrcMidiRecord *record);
void btrcMidiDeliverBytes(struct BtrcMidiInputStorage *port, const unsigned char *bytes, size_t length,
                          unsigned long long timestamp);

/* The hooks each platform file supplies. Start and Stop are balanced by the
 * core: Start runs before the first enumeration, watch or port, Stop after the
 * last one is gone. */
int btrcPlatformMidiBackend(void);
int btrcPlatformMidiVirtualPorts(void);
unsigned long long btrcPlatformMidiNow(void);
int btrcPlatformMidiStart(void);
void btrcPlatformMidiStop(void);
int btrcPlatformMidiEnumerate(BtrcMidiInventory inventory);
unsigned long long btrcPlatformMidiChanges(void);
/* A null id opens a virtual port named port->row.name. Open fills port->row. */
int btrcPlatformMidiInputOpen(struct BtrcMidiInputStorage *port, const char *id);
/* Returns once no delivery is running and none can start. */
void btrcPlatformMidiInputClose(struct BtrcMidiInputStorage *port);
int btrcPlatformMidiOutputOpen(struct BtrcMidiOutputStorage *port, const char *id);
/* `flush` is nonzero on the last batch of one send call. */
int btrcPlatformMidiOutputSend(struct BtrcMidiOutputStorage *port, const BtrcMidiRecord *records, unsigned count, int flush);
void btrcPlatformMidiOutputClose(struct BtrcMidiOutputStorage *port);
#endif
