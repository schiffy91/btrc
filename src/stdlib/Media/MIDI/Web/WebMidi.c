/* The Web MIDI API. The page's JavaScript owns the MIDIAccess object and its
 * ports; this file asks it for the port list, opens ports, and receives each
 * `midimessage` event through btrcWebMidiDeliverFromJs, which parses the bytes
 * into the input's queue. A System Exclusive message is sent when its last
 * byte arrives, because MIDIOutput.send takes only whole messages. */
#include "WebMidi.h"
#include "../Native/MidiCorePrivate.h"
#include <stdio.h>

enum { ScratchBytes = 1024, MaximumPorts = 64 };

static unsigned char scratch[ScratchBytes];
/* The open ports by handle; handle 0 is never used. */
static struct BtrcMidiInputStorage *inputs[MaximumPorts];
static unsigned char outputs[MaximumPorts];

typedef struct WebOutput {
    int handle;
    unsigned char *pending;
    size_t pendingLength, pendingCapacity;
} WebOutput;

int btrcWebMidiJsRequest(void);
double btrcWebMidiJsChanges(void);
double btrcWebMidiJsNow(void);
int btrcWebMidiJsPortCount(void);
int btrcWebMidiJsPortIsInput(int index);
int btrcWebMidiJsPortText(int index, int field, char *text, int size);
int btrcWebMidiJsOpen(const char *id, int input, int handle);
void btrcWebMidiJsClose(int handle, int input);
int btrcWebMidiJsSend(int handle, const unsigned char *bytes, int length);

#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#define BTRC_WEB_MIDI_KEEPALIVE EMSCRIPTEN_KEEPALIVE

/* Asks for access once, with System Exclusive and then without it if the
 * user or the browser refuses that. Returns the state without waiting. */
EM_JS(int, btrcWebMidiJsRequest, (void), {
    var g = globalThis;
    if (!g.__btrcMidi) {
        g.__btrcMidi = {state : 0, access : null, sysex : false, changes : 0, rows : [], inputs : {}, outputs : {}};
    }
    var m = g.__btrcMidi;
    if (m.state !== 0) return m.state;
    if (typeof navigator === "undefined" || typeof navigator.requestMIDIAccess !== "function") {
        m.state = 4;
        return 4;
    }
    var granted = function(access, sysex) {
        m.access = access;
        m.sysex = sysex;
        m.state = 2;
        m.changes++;
        access.onstatechange = function() { m.changes++; };
    };
    m.state = 1;
    try {
        navigator.requestMIDIAccess({sysex : true}).then(function(a) { granted(a, true); }, function() {
            navigator.requestMIDIAccess({sysex : false}).then(function(a) { granted(a, false); }, function() {
                m.state = 3;
                m.changes++;
            });
        });
    } catch (e) {
        m.state = 3;
    }
    return m.state;
})

EM_JS(double, btrcWebMidiJsChanges, (void), {
    var m = globalThis.__btrcMidi;
    return m ? m.changes : 0;
})

EM_JS(double, btrcWebMidiJsNow, (void), {
    return typeof performance !== "undefined" && performance.now ? performance.now() : Date.now();
})

/* Takes a snapshot of the connected ports and returns how many there are. */
EM_JS(int, btrcWebMidiJsPortCount, (void), {
    var m = globalThis.__btrcMidi;
    if (!m) return 0;
    m.rows = [];
    if (!m.access) return 0;
    var add = function(input) {
        return function(port) {
            if (port.state === "disconnected") return;
            m.rows.push({id : String(port.id || ""), name : String(port.name || ""), maker : String(port.manufacturer || ""), input : input});
        };
    };
    m.access.inputs.forEach(add(1));
    m.access.outputs.forEach(add(0));
    return m.rows.length;
})

EM_JS(int, btrcWebMidiJsPortIsInput, (int index), {
    var m = globalThis.__btrcMidi;
    return m && m.rows[index] ? m.rows[index].input : 0;
})

/* Writes one field of a snapshot row as UTF-8: 0 the id, 1 the name, 2 the maker. */
EM_JS(int, btrcWebMidiJsPortText, (int index, int field, char *text, int size), {
    var m = globalThis.__btrcMidi;
    var row = m ? m.rows[index] : null;
    var value = row ? (field === 0 ? row.id : field === 1 ? row.name : row.maker) : "";
    var bytes = new TextEncoder().encode(value);
    var count = Math.min(bytes.length, size - 1);
    while (count > 0 && count < bytes.length && (bytes[count] & 0xC0) === 0x80) count--;
    HEAPU8.set(bytes.subarray(0, count), text);
    HEAPU8[text + count] = 0;
    return count;
})

/* Opens the port with this id under `handle`. Returns 0 or a status. */
EM_JS(int, btrcWebMidiJsOpen, (const char *id, int input, int handle), {
    var m = globalThis.__btrcMidi;
    if (!m || !m.access) return 4;
    var wanted = UTF8ToString(id);
    var found = null;
    (input ? m.access.inputs : m.access.outputs).forEach(function(port) {
        if (!found && String(port.id) === wanted && port.state !== "disconnected") found = port;
    });
    if (!found) return 2;
    if (!input) {
        m.outputs[handle] = found;
        if (found.open) found.open().catch(function() {});
        return 0;
    }
    var listener = function(event) {
        var data = event.data;
        if (!data || !data.length || !Module._btrcWebMidiDeliverFromJs) return;
        var base = Module._btrcWebMidiScratch();
        var room = Module._btrcWebMidiScratchSize();
        var time = typeof event.timeStamp === "number" && event.timeStamp > 0 ? event.timeStamp : performance.now();
        for (var at = 0; at < data.length; at += room) {
            var piece = data.subarray(at, Math.min(at + room, data.length));
            HEAPU8.set(piece, base);
            Module._btrcWebMidiDeliverFromJs(handle, piece.length, time);
        }
    };
    m.inputs[handle] = {port : found, listener : listener};
    /* Adding a listener does not open the port by itself. */
    found.addEventListener("midimessage", listener);
    if (found.open) found.open().catch(function() {});
    return 0;
})

EM_JS(void, btrcWebMidiJsClose, (int handle, int input), {
    var m = globalThis.__btrcMidi;
    if (!m) return;
    if (input) {
        var entry = m.inputs[handle];
        if (entry) entry.port.removeEventListener("midimessage", entry.listener);
        delete m.inputs[handle];
    } else {
        delete m.outputs[handle];
    }
})

/* Sends whole messages. Returns 0, 3 when the page may not send System
 * Exclusive, 7 for a closed handle and 8 for anything else the browser throws. */
EM_JS(int, btrcWebMidiJsSend, (int handle, const unsigned char *bytes, int length), {
    var m = globalThis.__btrcMidi;
    var port = m ? m.outputs[handle] : null;
    if (!port) return 7;
    try {
        port.send(HEAPU8.slice(bytes, bytes + length));
        return 0;
    } catch (e) {
        return e && (e.name === "InvalidAccessError" || e.name === "NotAllowedError") ? 3 : 8;
    }
})

#else
#define BTRC_WEB_MIDI_KEEPALIVE

/* ── the host model of a browser ────────────────────────────────────────── */

enum { ModelPorts = 8, ModelSends = 16, ModelSendBytes = 8192 };

typedef struct ModelPort {
    char id[64], name[64], maker[64];
    int input, present, handle;
    unsigned char sent[ModelSends][ModelSendBytes];
    int sentLength[ModelSends];
    int sentCount;
} ModelPort;

static struct {
    int state, answer, sysex;
    double changes, now;
    ModelPort ports[ModelPorts];
    int snapshot[ModelPorts];
    int snapshotCount;
} model = {.answer = BTRC_WEB_MIDI_GRANTED, .sysex = 1};

static ModelPort *modelPort(const char *id) {
    for (int index = 0; index < ModelPorts; index++) {
        if (model.ports[index].present && strcmp(model.ports[index].id, id) == 0) return &model.ports[index];
    }
    return NULL;
}

void btrcWebMidiTestReset(void) {
    memset(&model, 0, sizeof model);
    memset(inputs, 0, sizeof inputs);
    memset(outputs, 0, sizeof outputs);
    model.answer = BTRC_WEB_MIDI_GRANTED;
    model.sysex = 1;
}

void btrcWebMidiTestAnswer(int state) { model.answer = state; }
void btrcWebMidiTestAllowSysex(int allowed) { model.sysex = allowed; }
void btrcWebMidiTestSetNow(double milliseconds) { model.now = milliseconds; }

int btrcWebMidiTestAddPort(const char *id, const char *name, const char *manufacturer, int input) {
    for (int index = 0; index < ModelPorts; index++) {
        ModelPort *port = &model.ports[index];
        if (port->present) continue;
        memset(port, 0, sizeof *port);
        btrcMidiCopyText(port->id, sizeof port->id, id);
        btrcMidiCopyText(port->name, sizeof port->name, name);
        btrcMidiCopyText(port->maker, sizeof port->maker, manufacturer);
        port->input = input;
        port->present = 1;
        model.changes += 1;
        return 1;
    }
    return 0;
}

int btrcWebMidiTestRemovePort(const char *id) {
    ModelPort *port = modelPort(id);
    if (!port) return 0;
    port->present = 0;
    model.changes += 1;
    return 1;
}

int btrcWebMidiTestReceive(const char *id, const unsigned char *bytes, int length, double milliseconds) {
    ModelPort *port = modelPort(id);
    if (!port || !port->input || !port->handle) return 0;
    for (int at = 0; at < length; at += ScratchBytes) {
        int piece = length - at < ScratchBytes ? length - at : ScratchBytes;
        memcpy(scratch, bytes + at, (size_t)piece);
        btrcWebMidiDeliverFromJs(port->handle, piece, milliseconds);
    }
    return 1;
}

int btrcWebMidiTestSent(const char *id, unsigned char *bytes, int size) {
    ModelPort *port = modelPort(id);
    if (!port || port->sentCount == 0) return -1;
    int length = port->sentLength[0] < size ? port->sentLength[0] : size;
    memcpy(bytes, port->sent[0], (size_t)length);
    port->sentCount--;
    memmove(port->sent[0], port->sent[1], sizeof port->sent[0] * (size_t)port->sentCount);
    memmove(&port->sentLength[0], &port->sentLength[1], sizeof port->sentLength[0] * (size_t)port->sentCount);
    return length;
}

int btrcWebMidiJsRequest(void) {
    if (model.state == BTRC_WEB_MIDI_IDLE) {
        model.state = model.answer;
        model.changes += 1;
    }
    return model.state;
}

double btrcWebMidiJsChanges(void) { return model.changes; }
double btrcWebMidiJsNow(void) { return model.now; }

int btrcWebMidiJsPortCount(void) {
    model.snapshotCount = 0;
    if (model.state != BTRC_WEB_MIDI_GRANTED) return 0;
    for (int index = 0; index < ModelPorts; index++) {
        if (model.ports[index].present) model.snapshot[model.snapshotCount++] = index;
    }
    return model.snapshotCount;
}

int btrcWebMidiJsPortIsInput(int index) {
    return index >= 0 && index < model.snapshotCount ? model.ports[model.snapshot[index]].input : 0;
}

int btrcWebMidiJsPortText(int index, int field, char *text, int size) {
    text[0] = '\0';
    if (index < 0 || index >= model.snapshotCount) return 0;
    const ModelPort *port = &model.ports[model.snapshot[index]];
    btrcMidiCopyText(text, (size_t)size, field == 0 ? port->id : field == 1 ? port->name : port->maker);
    return (int)strlen(text);
}

int btrcWebMidiJsOpen(const char *id, int input, int handle) {
    if (model.state != BTRC_WEB_MIDI_GRANTED) return BTRC_MIDI_UNAVAILABLE;
    ModelPort *port = modelPort(id);
    if (!port || port->input != input) return BTRC_MIDI_MISSING;
    port->handle = handle;
    return BTRC_MIDI_OK;
}

void btrcWebMidiJsClose(int handle, int input) {
    for (int index = 0; index < ModelPorts; index++) {
        if (model.ports[index].input == input && model.ports[index].handle == handle) model.ports[index].handle = 0;
    }
}

int btrcWebMidiJsSend(int handle, const unsigned char *bytes, int length) {
    for (int index = 0; index < ModelPorts; index++) {
        ModelPort *port = &model.ports[index];
        if (!port->present || port->input || port->handle != handle) continue;
        if (length > 0 && bytes[0] == 0xF0 && !model.sysex) return BTRC_MIDI_DENIED;
        if (port->sentCount == ModelSends || length > ModelSendBytes) return BTRC_MIDI_FAILED;
        memcpy(port->sent[port->sentCount], bytes, (size_t)length);
        port->sentLength[port->sentCount++] = length;
        return BTRC_MIDI_OK;
    }
    return BTRC_MIDI_CLOSED;
}
#endif

/* ── what JavaScript calls ──────────────────────────────────────────────── */

BTRC_WEB_MIDI_KEEPALIVE unsigned char *btrcWebMidiScratch(void) { return scratch; }
BTRC_WEB_MIDI_KEEPALIVE int btrcWebMidiScratchSize(void) { return ScratchBytes; }

BTRC_WEB_MIDI_KEEPALIVE void btrcWebMidiDeliverFromJs(int handle, int length, double milliseconds) {
    if (handle <= 0 || handle >= MaximumPorts || !inputs[handle] || length <= 0 || length > ScratchBytes) return;
    unsigned long long time = milliseconds > 0.0 ? (unsigned long long)(milliseconds * 1000000.0) : 0ULL;
    btrcMidiDeliverBytes(inputs[handle], scratch, (size_t)length, time);
}

/* ── the platform hooks ─────────────────────────────────────────────────── */

int btrcPlatformMidiBackend(void) { return BTRC_MIDI_BACKEND_WEBMIDI; }
int btrcPlatformMidiVirtualPorts(void) { return 0; }

unsigned long long btrcPlatformMidiNow(void) {
    double milliseconds = btrcWebMidiJsNow();
    return milliseconds > 0.0 ? (unsigned long long)(milliseconds * 1000000.0) : 0ULL;
}

unsigned long long btrcPlatformMidiChanges(void) { return (unsigned long long)btrcWebMidiJsChanges(); }

/* The request is made on the first use and never withdrawn; the browser
 * remembers the answer for the page. */
int btrcPlatformMidiStart(void) {
    int state = btrcWebMidiJsRequest();
    if (state == BTRC_WEB_MIDI_ABSENT) return BTRC_MIDI_UNAVAILABLE;
    if (state == BTRC_WEB_MIDI_DENIED) return BTRC_MIDI_DENIED;
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiStop(void) {}

static void describe(int index, BtrcMidiDeviceRow *row) {
    char id[200];
    memset(row, 0, sizeof *row);
    btrcWebMidiJsPortText(index, 0, id, (int)sizeof id);
    snprintf(row->id, sizeof row->id, "web:%s", id);
    btrcWebMidiJsPortText(index, 1, row->name, (int)sizeof row->name);
    btrcWebMidiJsPortText(index, 2, row->manufacturer, (int)sizeof row->manufacturer);
    row->input = btrcWebMidiJsPortIsInput(index) != 0;
    row->output = !row->input;
}

int btrcPlatformMidiEnumerate(BtrcMidiInventory inventory) {
    int count = btrcWebMidiJsPortCount();
    for (int index = 0; index < count; index++) {
        BtrcMidiDeviceRow row;
        describe(index, &row);
        if (!btrcMidiAppend(inventory, &row)) return BTRC_MIDI_FAILED;
    }
    return BTRC_MIDI_OK;
}

/* Checks that a `web:<id>` names a listed port of the wanted direction and
 * fills its description. */
static int findPort(const char *id, int input, BtrcMidiDeviceRow *row) {
    if (strncmp(id, "web:", 4) != 0) return BTRC_MIDI_MISSING;
    int count = btrcWebMidiJsPortCount();
    for (int index = 0; index < count; index++) {
        describe(index, row);
        if (strcmp(row->id, id) == 0 && row->input == input) return BTRC_MIDI_OK;
    }
    return BTRC_MIDI_MISSING;
}

int btrcPlatformMidiInputOpen(struct BtrcMidiInputStorage *port, const char *id) {
    if (!id) return BTRC_MIDI_UNSUPPORTED;
    int status = findPort(id, 1, &port->row);
    if (status != BTRC_MIDI_OK) return status;
    int handle = 1;
    while (handle < MaximumPorts && inputs[handle]) handle++;
    if (handle == MaximumPorts) return BTRC_MIDI_BUSY;
    status = btrcWebMidiJsOpen(id + 4, 1, handle);
    if (status != BTRC_MIDI_OK) return status;
    inputs[handle] = port;
    port->platform = (void *)(intptr_t)handle;
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiInputClose(struct BtrcMidiInputStorage *port) {
    int handle = (int)(intptr_t)port->platform;
    /* One thread runs both this and the page's events, so none is in flight. */
    inputs[handle] = NULL;
    btrcWebMidiJsClose(handle, 1);
    port->platform = NULL;
}

int btrcPlatformMidiOutputOpen(struct BtrcMidiOutputStorage *port, const char *id) {
    if (!id) return BTRC_MIDI_UNSUPPORTED;
    int status = findPort(id, 0, &port->row);
    if (status != BTRC_MIDI_OK) return status;
    int handle = 1;
    while (handle < MaximumPorts && outputs[handle]) handle++;
    if (handle == MaximumPorts) return BTRC_MIDI_BUSY;
    WebOutput *output = calloc(1, sizeof *output);
    if (!output) return BTRC_MIDI_FAILED;
    status = btrcWebMidiJsOpen(id + 4, 0, handle);
    if (status != BTRC_MIDI_OK) {
        free(output);
        return status;
    }
    outputs[handle] = 1;
    output->handle = handle;
    port->platform = output;
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiOutputClose(struct BtrcMidiOutputStorage *port) {
    WebOutput *output = port->platform;
    btrcWebMidiJsClose(output->handle, 0);
    outputs[output->handle] = 0;
    free(output->pending);
    free(output);
    port->platform = NULL;
}

int btrcPlatformMidiOutputSend(struct BtrcMidiOutputStorage *port, const BtrcMidiRecord *records, unsigned count,
                               int flush) {
    (void)flush;
    WebOutput *output = port->platform;
    for (unsigned index = 0; index < count; index++) {
        const BtrcMidiRecord *record = &records[index];
        int status = BTRC_MIDI_OK;
        if (!(record->flags & BTRC_MIDI_SYSEX)) {
            status = btrcWebMidiJsSend(output->handle, record->bytes, (int)record->length);
        } else if (record->flags & BTRC_MIDI_SYSEX_ABORTED) {
            output->pendingLength = 0; /* the browser accepts no unfinished message */
        } else {
            if (record->flags & BTRC_MIDI_SYSEX_START) output->pendingLength = 0;
            if (output->pendingLength + record->length > output->pendingCapacity) {
                size_t capacity = output->pendingCapacity ? output->pendingCapacity * 2 : 4096;
                unsigned char *grown = realloc(output->pending, capacity);
                if (!grown) return BTRC_MIDI_FAILED;
                output->pending = grown;
                output->pendingCapacity = capacity;
            }
            memcpy(output->pending + output->pendingLength, record->bytes, record->length);
            output->pendingLength += record->length;
            if (record->flags & BTRC_MIDI_SYSEX_END) {
                status = btrcWebMidiJsSend(output->handle, output->pending, (int)output->pendingLength);
                output->pendingLength = 0;
            }
        }
        if (status != BTRC_MIDI_OK) return status;
    }
    return BTRC_MIDI_OK;
}
