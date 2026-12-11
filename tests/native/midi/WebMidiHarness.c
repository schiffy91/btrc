/* Drives Library.Media.MIDI's C core through the Web provider's host model of
 * a browser: the byte-stream parser, the queue, the argument checks, and what
 * the Web provider does with permission, ports, long messages and sends. */
#include "Midi.h"
#include "WebMidi.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct Message {
    unsigned long long time;
    unsigned length, flags;
    unsigned char bytes[16];
} Message;

#define CHECK(condition)                                                                                               \
    do {                                                                                                               \
        if (!(condition)) {                                                                                            \
            fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #condition);                                       \
            exit(1);                                                                                                   \
        }                                                                                                              \
    } while (0)

static int popIs(void *queue, unsigned flags, const unsigned char *bytes, unsigned length, unsigned long long time) {
    Message message;
    if (!btrcMidiQueuePop(queue, &message)) return 0;
    return message.flags == flags && message.length == length && memcmp(message.bytes, bytes, length) == 0 &&
           message.time == time;
}

#define POP(queue, flags, time, ...)                                                                                   \
    do {                                                                                                               \
        const unsigned char expected[] = {__VA_ARGS__};                                                                \
        CHECK(popIs(queue, flags, expected, (unsigned)sizeof expected, time));                                         \
    } while (0)

#define RECEIVE(id, time, ...)                                                                                         \
    do {                                                                                                               \
        const unsigned char sent[] = {__VA_ARGS__};                                                                    \
        CHECK(btrcWebMidiTestReceive(id, sent, (int)sizeof sent, time));                                               \
    } while (0)

#define SEND(port, ...)                                                                                                \
    do {                                                                                                               \
        const unsigned char sent[] = {__VA_ARGS__};                                                                    \
        CHECK(btrcMidiOutputSend(port, (const char *)sent, (int)sizeof sent) == BTRC_MIDI_OK);                         \
    } while (0)

#define SENT(id, ...)                                                                                                  \
    do {                                                                                                               \
        const unsigned char expected[] = {__VA_ARGS__};                                                                \
        unsigned char got[8192];                                                                                       \
        CHECK(btrcWebMidiTestSent(id, got, (int)sizeof got) == (int)sizeof expected);                                  \
        CHECK(memcmp(got, expected, sizeof expected) == 0);                                                            \
    } while (0)

static void permission(void) {
    BtrcMidiInventory inventory = NULL;
    btrcWebMidiTestReset();
    btrcWebMidiTestAnswer(BTRC_WEB_MIDI_ABSENT);
    CHECK(btrcMidiEnumerate(&inventory) == BTRC_MIDI_UNAVAILABLE && inventory == NULL);
    btrcWebMidiTestReset();
    btrcWebMidiTestAnswer(BTRC_WEB_MIDI_DENIED);
    CHECK(btrcMidiEnumerate(&inventory) == BTRC_MIDI_DENIED && inventory == NULL);
    BtrcMidiInputPort input = NULL;
    CHECK(btrcMidiInputOpen("web:a", NULL, 64, &input) == BTRC_MIDI_DENIED && input == NULL);
    /* While the user has not answered, the list is empty and nothing opens. */
    btrcWebMidiTestReset();
    btrcWebMidiTestAnswer(BTRC_WEB_MIDI_PENDING);
    CHECK(btrcWebMidiTestAddPort("a", "Keys", "Maker", 1));
    CHECK(btrcMidiEnumerate(&inventory) == BTRC_MIDI_OK && btrcMidiInventoryCount(inventory) == 0);
    btrcMidiInventoryFree(inventory);
    CHECK(btrcMidiInputOpen("web:a", NULL, 64, &input) == BTRC_MIDI_MISSING && input == NULL);
}

static void inventoryAndChanges(void) {
    btrcWebMidiTestReset();
    CHECK(btrcMidiBackend() == BTRC_MIDI_BACKEND_WEBMIDI && btrcMidiVirtualPorts() == 0);
    btrcWebMidiTestSetNow(2500.25);
    CHECK(btrcMidiNowNanoseconds() == 2500250000ULL);
    BtrcMidiWatch watch = NULL;
    CHECK(btrcMidiWatchOpen(&watch) == BTRC_MIDI_OK && watch);
    unsigned long long before = btrcMidiWatchChanges(watch);
    CHECK(btrcWebMidiTestAddPort("in-1", "Keys", "Maker", 1));
    unsigned long long added = btrcMidiWatchChanges(watch);
    CHECK(added > before);
    CHECK(btrcWebMidiTestAddPort("out-1", "Synth \xC3\xA9", "", 0));
    BtrcMidiInventory inventory = NULL;
    BtrcMidiDeviceRow row;
    CHECK(btrcMidiEnumerate(&inventory) == BTRC_MIDI_OK && btrcMidiInventoryCount(inventory) == 2);
    CHECK(btrcMidiInventoryAt(inventory, 0, &row) == BTRC_MIDI_OK && strcmp(row.id, "web:in-1") == 0);
    CHECK(strcmp(row.name, "Keys") == 0);
    CHECK(strcmp(row.manufacturer, "Maker") == 0 && row.input == 1 && row.output == 0 && row.isVirtual == 0);
    CHECK(btrcMidiInventoryAt(inventory, 1, &row) == BTRC_MIDI_OK && strcmp(row.id, "web:out-1") == 0);
    CHECK(strcmp(row.name, "Synth \xC3\xA9") == 0 && row.manufacturer[0] == '\0' && row.input == 0 && row.output == 1);
    CHECK(btrcMidiInventoryAt(inventory, 2, &row) == BTRC_MIDI_INVALID);
    CHECK(btrcMidiInventoryAt(inventory, -1, &row) == BTRC_MIDI_INVALID);
    btrcMidiInventoryFree(inventory);
    CHECK(btrcWebMidiTestRemovePort("in-1"));
    CHECK(btrcMidiWatchChanges(watch) > added);
    CHECK(btrcMidiEnumerate(&inventory) == BTRC_MIDI_OK && btrcMidiInventoryCount(inventory) == 1);
    btrcMidiInventoryFree(inventory);
    btrcMidiWatchClose(watch);
}

static void arguments(void) {
    btrcWebMidiTestReset();
    CHECK(btrcWebMidiTestAddPort("in-1", "Keys", "Maker", 1));
    CHECK(btrcWebMidiTestAddPort("out-1", "Synth", "Maker", 0));
    BtrcMidiInputPort input = NULL;
    BtrcMidiOutputPort output = NULL;
    CHECK(btrcMidiInputOpen(NULL, NULL, 64, &input) == BTRC_MIDI_INVALID);
    CHECK(btrcMidiInputOpen("web:in-1", "both", 64, &input) == BTRC_MIDI_INVALID);
    CHECK(btrcMidiInputOpen("web:in-1", NULL, 0, &input) == BTRC_MIDI_INVALID);
    CHECK(btrcMidiInputOpen("web:in-1", NULL, 65537, &input) == BTRC_MIDI_INVALID);
    CHECK(btrcMidiInputOpen("web:in-1", NULL, 64, NULL) == BTRC_MIDI_INVALID);
    CHECK(btrcMidiInputOpen(NULL, "virtual", 64, &input) == BTRC_MIDI_UNSUPPORTED);
    CHECK(btrcMidiOutputOpen(NULL, "virtual", &output) == BTRC_MIDI_UNSUPPORTED);
    CHECK(btrcMidiInputOpen("web:nowhere", NULL, 64, &input) == BTRC_MIDI_MISSING);
    CHECK(btrcMidiInputOpen("alsa:1:0", NULL, 64, &input) == BTRC_MIDI_MISSING);
    CHECK(btrcMidiInputOpen("web:out-1", NULL, 64, &input) == BTRC_MIDI_MISSING);
    CHECK(btrcMidiOutputOpen("web:in-1", NULL, &output) == BTRC_MIDI_MISSING);
    CHECK(input == NULL && output == NULL);
    CHECK(btrcMidiQueuePop(NULL, &input) == 0 && btrcMidiQueueLength(NULL) == 0 && btrcMidiQueueDropped(NULL) == 0);
}

static void receiving(void) {
    btrcWebMidiTestReset();
    CHECK(btrcWebMidiTestAddPort("in-1", "Keys", "Maker", 1));
    BtrcMidiInputPort input = NULL;
    BtrcMidiDeviceRow row;
    CHECK(btrcMidiInputOpen("web:in-1", NULL, 64, &input) == BTRC_MIDI_OK && input);
    CHECK(btrcMidiInputRow(input, &row) == BTRC_MIDI_OK && strcmp(row.id, "web:in-1") == 0 && row.input == 1);
    void *queue = btrcMidiInputQueue(input);
    CHECK(queue && btrcMidiQueueLength(queue) == 0);

    /* Every channel voice status, with the event's time in milliseconds
     * becoming nanoseconds. */
    RECEIVE("in-1", 1000.5, 0x80, 60, 64, 0x91, 61, 100, 0xA2, 62, 3, 0xB3, 7, 127, 0xC4, 9, 0xD5, 11, 0xE6, 0, 64);
    CHECK(btrcMidiQueueLength(queue) == 7);
    POP(queue, 0, 1000500000ULL, 0x80, 60, 64);
    POP(queue, 0, 1000500000ULL, 0x91, 61, 100);
    POP(queue, 0, 1000500000ULL, 0xA2, 62, 3);
    POP(queue, 0, 1000500000ULL, 0xB3, 7, 127);
    POP(queue, 0, 1000500000ULL, 0xC4, 9);
    POP(queue, 0, 1000500000ULL, 0xD5, 11);
    POP(queue, 0, 1000500000ULL, 0xE6, 0, 64);

    /* Running status, carried across two events, with a realtime byte
     * between a message's data bytes. */
    RECEIVE("in-1", 2.0, 0x90, 60, 100, 62, 101, 64);
    RECEIVE("in-1", 3.0, 0xF8, 102, 65, 0xFA, 103);
    POP(queue, 0, 2000000ULL, 0x90, 60, 100);
    POP(queue, 0, 2000000ULL, 0x90, 62, 101);
    POP(queue, 0, 3000000ULL, 0xF8);
    POP(queue, 0, 3000000ULL, 0x90, 64, 102);
    POP(queue, 0, 3000000ULL, 0xFA);
    POP(queue, 0, 3000000ULL, 0x90, 65, 103);
    RECEIVE("in-1", 4.0, 0xC1, 5, 6);
    POP(queue, 0, 4000000ULL, 0xC1, 5);
    POP(queue, 0, 4000000ULL, 0xC1, 6);

    /* System Common: each has its own length and cancels running status,
     * so the data bytes after one belong to nothing. */
    RECEIVE("in-1", 5.0, 0x90, 1, 2, 0xF1, 0x35, 3, 4, 0xF2, 0x7F, 0x7F, 5, 6, 0xF3, 9, 0xF6, 7, 8);
    POP(queue, 0, 5000000ULL, 0x90, 1, 2);
    POP(queue, 0, 5000000ULL, 0xF1, 0x35);
    POP(queue, 0, 5000000ULL, 0xF2, 0x7F, 0x7F);
    POP(queue, 0, 5000000ULL, 0xF3, 9);
    POP(queue, 0, 5000000ULL, 0xF6);
    RECEIVE("in-1", 5.5, 0x90, 20, 21, 0xF6, 22, 23);
    POP(queue, 0, 5500000ULL, 0x90, 20, 21);
    POP(queue, 0, 5500000ULL, 0xF6);
    /* Every realtime status; the two undefined ones, the undefined System
     * Common bytes and a stray end of System Exclusive carry nothing. */
    RECEIVE("in-1", 6.0, 0xF8, 0xF9, 0xFA, 0xFB, 0xFC, 0xFD, 0xFE, 0xFF, 0xF4, 0xF5, 0xF7);
    POP(queue, 0, 6000000ULL, 0xF8);
    POP(queue, 0, 6000000ULL, 0xFA);
    POP(queue, 0, 6000000ULL, 0xFB);
    POP(queue, 0, 6000000ULL, 0xFC);
    POP(queue, 0, 6000000ULL, 0xFE);
    POP(queue, 0, 6000000ULL, 0xFF);
    CHECK(btrcMidiQueueLength(queue) == 0);

    /* System Exclusive: a short one is one chunk that both starts and ends. */
    RECEIVE("in-1", 7.0, 0xF0, 0x7E, 0x7F, 6, 1, 0xF7);
    POP(queue, BTRC_MIDI_SYSEX | BTRC_MIDI_SYSEX_START | BTRC_MIDI_SYSEX_END, 7000000ULL, 0xF0, 0x7E, 0x7F, 6, 1, 0xF7);
    /* Sixteen bytes exactly fill one chunk; the end arrives as the next. */
    RECEIVE("in-1", 8.0, 0xF0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 0xF7);
    POP(queue, BTRC_MIDI_SYSEX | BTRC_MIDI_SYSEX_START, 8000000ULL, 0xF0, 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15);
    POP(queue, BTRC_MIDI_SYSEX | BTRC_MIDI_SYSEX_END, 8000000ULL, 0xF7);
    /* A realtime byte inside one is delivered at once and is not part of it;
     * the message may arrive across events. */
    RECEIVE("in-1", 9.0, 0xF0, 1, 0xF8, 2);
    RECEIVE("in-1", 10.0, 3, 0xF7, 0x90, 1, 2);
    POP(queue, 0, 9000000ULL, 0xF8);
    POP(queue, BTRC_MIDI_SYSEX | BTRC_MIDI_SYSEX_START | BTRC_MIDI_SYSEX_END, 10000000ULL, 0xF0, 1, 2, 3, 0xF7);
    POP(queue, 0, 10000000ULL, 0x90, 1, 2);
    /* Another status byte ends an unfinished one, marked aborted. */
    RECEIVE("in-1", 11.0, 0xF0, 1, 2, 0x90, 3, 4, 5, 6);
    POP(queue, BTRC_MIDI_SYSEX | BTRC_MIDI_SYSEX_START | BTRC_MIDI_SYSEX_END | BTRC_MIDI_SYSEX_ABORTED, 11000000ULL, 0xF0, 1, 2);
    POP(queue, 0, 11000000ULL, 0x90, 3, 4);
    POP(queue, 0, 11000000ULL, 0x90, 5, 6);
    CHECK(btrcMidiQueueLength(queue) == 0 && btrcMidiQueueDropped(queue) == 0);
    btrcMidiInputClose(input);
    /* A closed port gets nothing from the page. */
    const unsigned char late[] = {0x90, 1, 2};
    CHECK(!btrcWebMidiTestReceive("in-1", late, 3, 12.0));
}

/* A message longer than the buffer JavaScript copies into arrives in pieces
 * and still comes out whole and in order. */
static void longSystemExclusive(void) {
    enum { Payload = 3000 };
    btrcWebMidiTestReset();
    CHECK(btrcWebMidiTestAddPort("in-1", "Keys", "Maker", 1));
    BtrcMidiInputPort input = NULL;
    CHECK(btrcMidiInputOpen("web:in-1", NULL, 1024, &input) == BTRC_MIDI_OK);
    void *queue = btrcMidiInputQueue(input);
    static unsigned char sent[Payload + 2], got[Payload + 2];
    sent[0] = 0xF0;
    for (int index = 0; index < Payload; index++) sent[1 + index] = (unsigned char)((index * 7) % 128);
    sent[Payload + 1] = 0xF7;
    CHECK(Payload + 2 > btrcWebMidiScratchSize());
    CHECK(btrcWebMidiTestReceive("in-1", sent, (int)sizeof sent, 20.0));
    size_t total = 0;
    unsigned chunks = 0;
    Message message;
    while (btrcMidiQueuePop(queue, &message)) {
        CHECK(message.flags & BTRC_MIDI_SYSEX);
        CHECK(((message.flags & BTRC_MIDI_SYSEX_START) != 0) == (chunks == 0));
        CHECK(!(message.flags & BTRC_MIDI_SYSEX_ABORTED) && message.time == 20000000ULL);
        CHECK(message.length >= 1 && message.length <= 16 && total + message.length <= sizeof got);
        memcpy(got + total, message.bytes, message.length);
        total += message.length;
        chunks++;
        if (message.flags & BTRC_MIDI_SYSEX_END) break;
    }
    CHECK(total == sizeof sent && memcmp(got, sent, sizeof sent) == 0 && chunks == (Payload + 2 + 15) / 16);
    CHECK(btrcMidiQueueLength(queue) == 0);
    btrcMidiInputClose(input);
}

static void overflow(void) {
    btrcWebMidiTestReset();
    CHECK(btrcWebMidiTestAddPort("in-1", "Keys", "Maker", 1));
    BtrcMidiInputPort input = NULL;
    CHECK(btrcMidiInputOpen("web:in-1", NULL, 16, &input) == BTRC_MIDI_OK);
    void *queue = btrcMidiInputQueue(input);
    for (int note = 0; note < 20; note++) RECEIVE("in-1", 1.0, 0x90, (unsigned char)note, 1);
    CHECK(btrcMidiQueueLength(queue) == 16 && btrcMidiQueueDropped(queue) == 4);
    /* The oldest sixteen are kept, unmarked. */
    for (int note = 0; note < 16; note++) POP(queue, 0, 1000000ULL, 0x90, (unsigned char)note, 1);
    RECEIVE("in-1", 2.0, 0x90, 99, 1, 100, 1);
    POP(queue, BTRC_MIDI_AFTER_OVERFLOW, 2000000ULL, 0x90, 99, 1);
    POP(queue, 0, 2000000ULL, 0x90, 100, 1);
    CHECK(btrcMidiQueueDropped(queue) == 4);
    btrcMidiInputClose(input);
}

static void sending(void) {
    btrcWebMidiTestReset();
    CHECK(btrcWebMidiTestAddPort("out-1", "Synth", "Maker", 0));
    CHECK(btrcWebMidiTestAddPort("out-2", "Other", "Maker", 0));
    BtrcMidiOutputPort output = NULL, other = NULL;
    BtrcMidiDeviceRow row;
    CHECK(btrcMidiOutputOpen("web:out-1", NULL, &output) == BTRC_MIDI_OK && output);
    CHECK(btrcMidiOutputOpen("web:out-2", NULL, &other) == BTRC_MIDI_OK && other);
    CHECK(btrcMidiOutputRow(output, &row) == BTRC_MIDI_OK && strcmp(row.id, "web:out-1") == 0);
    CHECK(row.output == 1 && row.input == 0);
    unsigned char got[16];
    CHECK(btrcWebMidiTestSent("out-1", got, 16) == -1);
    CHECK(btrcMidiOutputSend(output, NULL, 0) == BTRC_MIDI_OK && btrcMidiOutputSend(output, NULL, 3) == BTRC_MIDI_INVALID);
    CHECK(btrcMidiOutputSend(NULL, (const char *)got, 1) == BTRC_MIDI_INVALID);

    /* The browser takes whole messages, so running status is written out. */
    SEND(output, 0x90, 60, 100, 62, 101, 0xF8, 0xC1, 5, 0xF2, 1, 2);
    SENT("out-1", 0x90, 60, 100);
    SENT("out-1", 0x90, 62, 101);
    SENT("out-1", 0xF8);
    SENT("out-1", 0xC1, 5);
    SENT("out-1", 0xF2, 1, 2);
    CHECK(btrcWebMidiTestSent("out-1", got, 16) == -1 && btrcWebMidiTestSent("out-2", got, 16) == -1);
    /* A message split across calls is sent once it is complete. */
    SEND(output, 0x90, 60);
    CHECK(btrcWebMidiTestSent("out-1", got, 16) == -1);
    SEND(output, 100);
    SENT("out-1", 0x90, 60, 100);

    /* System Exclusive goes out as one message, however it was supplied,
     * and a realtime byte inside it goes first. */
    SEND(output, 0xF0, 1, 2);
    CHECK(btrcWebMidiTestSent("out-1", got, 16) == -1);
    SEND(output, 3, 0xF8, 4, 0xF7);
    SENT("out-1", 0xF8);
    SENT("out-1", 0xF0, 1, 2, 3, 4, 0xF7);
    enum { Payload = 5000 };
    static unsigned char dump[Payload + 2], echoed[Payload + 2];
    dump[0] = 0xF0;
    for (int index = 0; index < Payload; index++) dump[1 + index] = (unsigned char)(index % 128);
    dump[Payload + 1] = 0xF7;
    CHECK(btrcMidiOutputSend(other, (const char *)dump, (int)sizeof dump) == BTRC_MIDI_OK);
    CHECK(btrcWebMidiTestSent("out-2", echoed, (int)sizeof echoed) == (int)sizeof dump);
    CHECK(memcmp(dump, echoed, sizeof dump) == 0 && btrcWebMidiTestSent("out-1", got, 16) == -1);
    /* An unfinished one that another message cuts off is never sent. */
    SEND(output, 0xF0, 1, 2, 0x90, 1, 2);
    SENT("out-1", 0x90, 1, 2);
    CHECK(btrcWebMidiTestSent("out-1", got, 16) == -1);

    /* A page without the System Exclusive permission may still send the rest. */
    btrcWebMidiTestAllowSysex(0);
    const unsigned char identity[] = {0xF0, 0x7E, 0x7F, 6, 1, 0xF7};
    CHECK(btrcMidiOutputSend(output, (const char *)identity, (int)sizeof identity) == BTRC_MIDI_DENIED);
    SEND(output, 0x80, 60, 0);
    SENT("out-1", 0x80, 60, 0);
    btrcMidiOutputClose(output);
    btrcMidiOutputClose(other);
}

/* Handles are reused, and each open port keeps its own. */
static void manyPorts(void) {
    btrcWebMidiTestReset();
    CHECK(btrcWebMidiTestAddPort("in-1", "One", "", 1));
    CHECK(btrcWebMidiTestAddPort("in-2", "Two", "", 1));
    BtrcMidiInputPort first = NULL, second = NULL;
    for (int round = 0; round < 200; round++) {
        CHECK(btrcMidiInputOpen("web:in-1", NULL, 16, &first) == BTRC_MIDI_OK);
        CHECK(btrcMidiInputOpen("web:in-2", NULL, 16, &second) == BTRC_MIDI_OK);
        RECEIVE("in-2", 1.0, 0x92, 2, 2);
        RECEIVE("in-1", 1.0, 0x91, 1, 1);
        POP(btrcMidiInputQueue(first), 0, 1000000ULL, 0x91, 1, 1);
        POP(btrcMidiInputQueue(second), 0, 1000000ULL, 0x92, 2, 2);
        CHECK(btrcMidiQueueLength(btrcMidiInputQueue(first)) == 0);
        btrcMidiInputClose(first);
        btrcMidiInputClose(second);
    }
}

int main(void) {
    permission();
    inventoryAndChanges();
    arguments();
    receiving();
    longSystemExclusive();
    overflow();
    sending();
    manyPorts();
    puts("PASS: MIDI core and Web MIDI provider");
    return 0;
}
