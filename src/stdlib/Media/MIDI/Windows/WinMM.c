/* WinMM: the multimedia MIDI functions every Windows release carries. Each
 * open input runs the system's callback on a thread WinMM owns; the callback
 * stamps the message with the performance counter and queues it. */
#include <windows.h>
#include "../Native/MidiCorePrivate.h"
#include <stdio.h>

enum { SysexBuffers = 4, SysexBufferBytes = 1024, NameBytes = 128 };

typedef struct WinInput {
    HMIDIIN handle;
    struct BtrcMidiInputStorage *port;
    atomic_int closing;
    MIDIHDR headers[SysexBuffers];
    char buffers[SysexBuffers][SysexBufferBytes];
} WinInput;

typedef struct WinOutput {
    HMIDIOUT handle;
    /* System Exclusive bytes waiting to leave as one long message. */
    char *pending;
    size_t pendingLength, pendingCapacity;
} WinOutput;

static atomic_ullong changes;
static atomic_ullong lastSignature;

int btrcPlatformMidiBackend(void) { return BTRC_MIDI_BACKEND_WINMM; }
int btrcPlatformMidiVirtualPorts(void) { return 0; }
int btrcPlatformMidiStart(void) { return BTRC_MIDI_OK; }
void btrcPlatformMidiStop(void) {}

unsigned long long btrcPlatformMidiNow(void) {
    static LARGE_INTEGER frequency;
    LARGE_INTEGER time;
    if (!frequency.QuadPart) QueryPerformanceFrequency(&frequency);
    QueryPerformanceCounter(&time);
    unsigned long long ticks = (unsigned long long)time.QuadPart;
    unsigned long long rate = (unsigned long long)frequency.QuadPart;
    return ticks / rate * 1000000000ULL + ticks % rate * 1000000000ULL / rate;
}

/* ── devices ────────────────────────────────────────────────────────────── */

static void utf8Name(const WCHAR *wide, char *name) {
    if (WideCharToMultiByte(CP_UTF8, 0, wide, -1, name, NameBytes, NULL, NULL) <= 0) name[0] = '\0';
    name[NameBytes - 1] = '\0';
}

static int inputName(UINT index, char *name) {
    MIDIINCAPSW capabilities;
    if (midiInGetDevCapsW(index, &capabilities, sizeof capabilities) != MMSYSERR_NOERROR) return 0;
    utf8Name(capabilities.szPname, name);
    return 1;
}

static int outputName(UINT index, char *name) {
    MIDIOUTCAPSW capabilities;
    if (midiOutGetDevCapsW(index, &capabilities, sizeof capabilities) != MMSYSERR_NOERROR) return 0;
    utf8Name(capabilities.szPname, name);
    return 1;
}

/* WinMM numbers its devices from zero and renumbers them when one leaves, so
 * an id carries the name too and opens only while both still agree. */
static void describe(UINT index, const char *name, int input, BtrcMidiDeviceRow *row) {
    memset(row, 0, sizeof *row);
    snprintf(row->id, sizeof row->id, "winmm:%s:%u:%s", input ? "in" : "out", (unsigned)index, name);
    btrcMidiCopyText(row->name, sizeof row->name, name);
    row->input = input;
    row->output = !input;
}

int btrcPlatformMidiEnumerate(BtrcMidiInventory inventory) {
    char name[NameBytes];
    BtrcMidiDeviceRow row;
    UINT inputs = midiInGetNumDevs();
    for (UINT index = 0; index < inputs; index++) {
        if (!inputName(index, name)) continue;
        describe(index, name, 1, &row);
        if (!btrcMidiAppend(inventory, &row)) return BTRC_MIDI_FAILED;
    }
    UINT outputs = midiOutGetNumDevs();
    for (UINT index = 0; index < outputs; index++) {
        if (!outputName(index, name)) continue;
        describe(index, name, 0, &row);
        if (!btrcMidiAppend(inventory, &row)) return BTRC_MIDI_FAILED;
    }
    return BTRC_MIDI_OK;
}

/* WinMM sends no device notification without a window, so a change is found
 * by comparing a digest of the device list with the last one taken. */
unsigned long long btrcPlatformMidiChanges(void) {
    unsigned long long digest = 1469598103934665603ULL;
    char name[NameBytes];
    for (int input = 1; input >= 0; input--) {
        UINT count = input ? midiInGetNumDevs() : midiOutGetNumDevs();
        digest = (digest ^ (count + 1u)) * 1099511628211ULL;
        for (UINT index = 0; index < count; index++) {
            if (!(input ? inputName(index, name) : outputName(index, name))) name[0] = '\0';
            for (const char *byte = name; *byte; byte++) digest = (digest ^ (unsigned char)*byte) * 1099511628211ULL;
            digest = (digest ^ 0xFFu) * 1099511628211ULL;
        }
    }
    if (atomic_exchange(&lastSignature, digest) != digest) atomic_fetch_add(&changes, 1);
    return atomic_load(&changes);
}

/* The device index an id names, when that device still has the id's name. */
static int findDevice(const char *id, int input, UINT *index) {
    const char *prefix = input ? "winmm:in:" : "winmm:out:";
    size_t prefixLength = strlen(prefix);
    char name[NameBytes];
    if (strncmp(id, prefix, prefixLength) != 0) return 0;
    char *end = NULL;
    unsigned long number = strtoul(id + prefixLength, &end, 10);
    if (end == id + prefixLength || *end != ':') return 0;
    if (number >= (input ? midiInGetNumDevs() : midiOutGetNumDevs())) return 0;
    if (!(input ? inputName((UINT)number, name) : outputName((UINT)number, name))) return 0;
    if (strcmp(end + 1, name) != 0) return 0;
    *index = (UINT)number;
    return 1;
}

static int openStatus(MMRESULT result) {
    if (result == MMSYSERR_ALLOCATED) return BTRC_MIDI_BUSY;
    if (result == MMSYSERR_BADDEVICEID || result == MMSYSERR_NODRIVER) return BTRC_MIDI_MISSING;
    return BTRC_MIDI_FAILED;
}

/* ── input ──────────────────────────────────────────────────────────────── */

static void CALLBACK inputCallback(HMIDIIN handle, UINT message, DWORD_PTR instance, DWORD_PTR first,
                                   DWORD_PTR second) {
    (void)second;
    WinInput *input = (WinInput *)instance;
    if (message == MIM_DATA) {
        unsigned long long time = btrcPlatformMidiNow();
        unsigned char bytes[3] = {(unsigned char)first, (unsigned char)(first >> 8), (unsigned char)(first >> 16)};
        size_t length = 3;
        if (bytes[0] >= 0xF0) {
            length = bytes[0] == 0xF2 ? 3 : (bytes[0] == 0xF1 || bytes[0] == 0xF3) ? 2 : 1;
        } else if ((bytes[0] & 0xE0) == 0xC0) {
            length = 2;
        }
        if (!atomic_load(&input->closing)) btrcMidiDeliverBytes(input->port, bytes, length, time);
    } else if (message == MIM_LONGDATA || message == MIM_LONGERROR) {
        unsigned long long time = btrcPlatformMidiNow();
        MIDIHDR *header = (MIDIHDR *)first;
        /* A reset hands every buffer back; only a live input reuses them. */
        if (atomic_load(&input->closing)) return;
        if (message == MIM_LONGDATA && header->dwBytesRecorded > 0) {
            btrcMidiDeliverBytes(input->port, (const unsigned char *)header->lpData, header->dwBytesRecorded, time);
        }
        midiInAddBuffer(handle, header, sizeof *header);
    }
}

int btrcPlatformMidiInputOpen(struct BtrcMidiInputStorage *port, const char *id) {
    UINT index = 0;
    char name[NameBytes];
    if (!id) return BTRC_MIDI_UNSUPPORTED;
    if (!findDevice(id, 1, &index) || !inputName(index, name)) return BTRC_MIDI_MISSING;
    WinInput *input = calloc(1, sizeof *input);
    if (!input) return BTRC_MIDI_FAILED;
    input->port = port;
    atomic_init(&input->closing, 0);
    MMRESULT result = midiInOpen(&input->handle, index, (DWORD_PTR)inputCallback, (DWORD_PTR)input, CALLBACK_FUNCTION);
    if (result != MMSYSERR_NOERROR) {
        free(input);
        return openStatus(result);
    }
    port->platform = input;
    describe(index, name, 1, &port->row);
    for (int buffer = 0; buffer < SysexBuffers; buffer++) {
        MIDIHDR *header = &input->headers[buffer];
        header->lpData = input->buffers[buffer];
        header->dwBufferLength = SysexBufferBytes;
        if (midiInPrepareHeader(input->handle, header, sizeof *header) != MMSYSERR_NOERROR ||
            midiInAddBuffer(input->handle, header, sizeof *header) != MMSYSERR_NOERROR) {
            btrcPlatformMidiInputClose(port);
            return BTRC_MIDI_FAILED;
        }
    }
    if (midiInStart(input->handle) != MMSYSERR_NOERROR) {
        btrcPlatformMidiInputClose(port);
        return BTRC_MIDI_FAILED;
    }
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiInputClose(struct BtrcMidiInputStorage *port) {
    WinInput *input = port->platform;
    atomic_store(&input->closing, 1);
    midiInStop(input->handle);
    midiInReset(input->handle);
    for (int buffer = 0; buffer < SysexBuffers; buffer++) {
        MIDIHDR *header = &input->headers[buffer];
        if (!(header->dwFlags & MHDR_PREPARED)) continue;
        for (int attempt = 0; attempt < 2000; attempt++) {
            if (midiInUnprepareHeader(input->handle, header, sizeof *header) != MIDIERR_STILLPLAYING) break;
            Sleep(1);
        }
    }
    /* midiInClose returns after the last callback for this handle. */
    midiInClose(input->handle);
    free(input);
    port->platform = NULL;
}

/* ── output ─────────────────────────────────────────────────────────────── */

int btrcPlatformMidiOutputOpen(struct BtrcMidiOutputStorage *port, const char *id) {
    UINT index = 0;
    char name[NameBytes];
    if (!id) return BTRC_MIDI_UNSUPPORTED;
    if (!findDevice(id, 0, &index) || !outputName(index, name)) return BTRC_MIDI_MISSING;
    WinOutput *output = calloc(1, sizeof *output);
    if (!output) return BTRC_MIDI_FAILED;
    MMRESULT result = midiOutOpen(&output->handle, index, 0, 0, CALLBACK_NULL);
    if (result != MMSYSERR_NOERROR) {
        free(output);
        return openStatus(result);
    }
    describe(index, name, 0, &port->row);
    port->platform = output;
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiOutputClose(struct BtrcMidiOutputStorage *port) {
    WinOutput *output = port->platform;
    midiOutReset(output->handle);
    midiOutClose(output->handle);
    free(output->pending);
    free(output);
    port->platform = NULL;
}

/* Sends the waiting System Exclusive bytes as one long message and waits for
 * the driver to hand the buffer back. */
static int flushPending(WinOutput *output) {
    if (output->pendingLength == 0) return BTRC_MIDI_OK;
    MIDIHDR header;
    memset(&header, 0, sizeof header);
    header.lpData = output->pending;
    header.dwBufferLength = (DWORD)output->pendingLength;
    header.dwBytesRecorded = (DWORD)output->pendingLength;
    output->pendingLength = 0;
    if (midiOutPrepareHeader(output->handle, &header, sizeof header) != MMSYSERR_NOERROR) return BTRC_MIDI_FAILED;
    int status = midiOutLongMsg(output->handle, &header, sizeof header) == MMSYSERR_NOERROR ? BTRC_MIDI_OK : BTRC_MIDI_FAILED;
    for (int attempt = 0; attempt < 10000; attempt++) {
        if (midiOutUnprepareHeader(output->handle, &header, sizeof header) != MIDIERR_STILLPLAYING) return status;
        Sleep(1);
    }
    /* The driver kept the buffer; take it back before it goes out of scope. */
    midiOutReset(output->handle);
    midiOutUnprepareHeader(output->handle, &header, sizeof header);
    return BTRC_MIDI_BUSY;
}

int btrcPlatformMidiOutputSend(struct BtrcMidiOutputStorage *port, const BtrcMidiRecord *records, unsigned count,
                               int flush) {
    WinOutput *output = port->platform;
    for (unsigned index = 0; index < count; index++) {
        const BtrcMidiRecord *record = &records[index];
        if (record->flags & BTRC_MIDI_SYSEX) {
            if (output->pendingLength + record->length > output->pendingCapacity) {
                size_t capacity = output->pendingCapacity ? output->pendingCapacity * 2 : 4096;
                char *grown = realloc(output->pending, capacity);
                if (!grown) return BTRC_MIDI_FAILED;
                output->pending = grown;
                output->pendingCapacity = capacity;
            }
            memcpy(output->pending + output->pendingLength, record->bytes, record->length);
            output->pendingLength += record->length;
            if ((record->flags & BTRC_MIDI_SYSEX_END) || output->pendingLength > 60000) {
                int status = flushPending(output);
                if (status != BTRC_MIDI_OK) return status;
            }
            continue;
        }
        /* A message that fell inside a System Exclusive follows the bytes before it. */
        int status = flushPending(output);
        if (status != BTRC_MIDI_OK) return status;
        DWORD packed = (DWORD)record->bytes[0] | ((DWORD)record->bytes[1] << 8) | ((DWORD)record->bytes[2] << 16);
        if (midiOutShortMsg(output->handle, packed) != MMSYSERR_NOERROR) return BTRC_MIDI_FAILED;
    }
    return flush ? flushPending(output) : BTRC_MIDI_OK;
}
