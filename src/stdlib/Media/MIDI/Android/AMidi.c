/* AMidi (NDK, API level 29) for the ports and the Java MidiManager, through
 * dev.btrc.media.MidiBridge, for what only it can do: list the devices, open
 * one and say when one arrives or leaves. */
#ifndef _POSIX_C_SOURCE
#define _POSIX_C_SOURCE 200809L
#endif
#include "../Native/MidiCorePrivate.h"
#include <amidi/AMidi.h>
#include <jni.h>
#include <pthread.h>
#include <stdio.h>
#include <time.h>

static struct {
    pthread_mutex_t lock;
    JavaVM *vm;
    jclass type;
} bridge = {.lock = PTHREAD_MUTEX_INITIALIZER};
static atomic_ullong changes;

typedef struct Call {
    JNIEnv *env;
    int attached;
} Call;

typedef struct AndroidPort {
    AMidiDevice *device;
    AMidiOutputPort *receiving; /* the device's output port: what an input reads */
    AMidiInputPort *sending;    /* the device's input port: what an output writes */
    jobject java;
    pthread_t reader;
    atomic_int stopping;
    struct BtrcMidiInputStorage *owner;
} AndroidPort;

JNIEXPORT void JNICALL Java_dev_btrc_media_MidiBridge_nativeInstall(JNIEnv *env, jclass type) {
    pthread_mutex_lock(&bridge.lock);
    if (!bridge.type && (*env)->GetJavaVM(env, &bridge.vm) == JNI_OK) bridge.type = (*env)->NewGlobalRef(env, type);
    pthread_mutex_unlock(&bridge.lock);
}

JNIEXPORT void JNICALL Java_dev_btrc_media_MidiBridge_nativeChanged(JNIEnv *env, jclass type) {
    (void)env;
    (void)type;
    atomic_fetch_add(&changes, 1);
}

/* Enters the VM from any thread; null until the activity has installed the bridge. */
static JNIEnv *enter(Call *call) {
    pthread_mutex_lock(&bridge.lock);
    jclass type = bridge.type;
    pthread_mutex_unlock(&bridge.lock);
    if (!type) return NULL;
    JavaVM *vm = bridge.vm;
    jint status = (*vm)->GetEnv(vm, (void **)&call->env, JNI_VERSION_1_6);
    if (status == JNI_EDETACHED) {
        status = (*vm)->AttachCurrentThread(vm, &call->env, NULL);
        call->attached = status == JNI_OK;
    }
    if (status != JNI_OK) return NULL;
    if ((*call->env)->PushLocalFrame(call->env, 16) != JNI_OK) {
        (*call->env)->ExceptionClear(call->env);
        if (call->attached) (*vm)->DetachCurrentThread(vm);
        return NULL;
    }
    return call->env;
}

static int leave(Call *call) {
    JNIEnv *env = call->env;
    int clean = !(*env)->ExceptionCheck(env);
    if (!clean) (*env)->ExceptionClear(env);
    (*env)->PopLocalFrame(env, NULL);
    if (call->attached) (*bridge.vm)->DetachCurrentThread(bridge.vm);
    return clean;
}

int btrcPlatformMidiBackend(void) { return BTRC_MIDI_BACKEND_AMIDI; }
int btrcPlatformMidiVirtualPorts(void) { return 0; }

unsigned long long btrcPlatformMidiNow(void) {
    struct timespec now;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0) return 0ULL;
    return (unsigned long long)now.tv_sec * 1000000000ULL + (unsigned long long)now.tv_nsec;
}

unsigned long long btrcPlatformMidiChanges(void) { return atomic_load(&changes); }

int btrcPlatformMidiStart(void) {
    Call call = {0};
    JNIEnv *env = enter(&call);
    if (!env) return BTRC_MIDI_UNAVAILABLE;
    jmethodID method = (*env)->GetStaticMethodID(env, bridge.type, "start", "()Z");
    jboolean started = method && (*env)->CallStaticBooleanMethod(env, bridge.type, method);
    return leave(&call) && started ? BTRC_MIDI_OK : BTRC_MIDI_UNAVAILABLE;
}

void btrcPlatformMidiStop(void) {
    Call call = {0};
    JNIEnv *env = enter(&call);
    if (!env) return;
    jmethodID method = (*env)->GetStaticMethodID(env, bridge.type, "stop", "()V");
    if (method) (*env)->CallStaticVoidMethod(env, bridge.type, method);
    leave(&call);
}

/* ── devices ────────────────────────────────────────────────────────────── */

/* Copies one string of the bridge's list and frees its local reference. */
static int copyElement(JNIEnv *env, jobjectArray list, jsize index, char *target, size_t size) {
    jstring text = (jstring)(*env)->GetObjectArrayElement(env, list, index);
    target[0] = '\0';
    if (!text) return !(*env)->ExceptionCheck(env);
    const char *characters = (*env)->GetStringUTFChars(env, text, NULL);
    if (characters) {
        btrcMidiCopyText(target, size, characters);
        (*env)->ReleaseStringUTFChars(env, text, characters);
    }
    (*env)->DeleteLocalRef(env, text);
    return characters != NULL;
}

int btrcPlatformMidiEnumerate(BtrcMidiInventory inventory) {
    Call call = {0};
    JNIEnv *env = enter(&call);
    if (!env) return BTRC_MIDI_UNAVAILABLE;
    int status = BTRC_MIDI_UNAVAILABLE;
    jmethodID method = (*env)->GetStaticMethodID(env, bridge.type, "list", "()[Ljava/lang/String;");
    jobjectArray list = method ? (jobjectArray)(*env)->CallStaticObjectMethod(env, bridge.type, method) : NULL;
    if (list && !(*env)->ExceptionCheck(env)) {
        jsize count = (*env)->GetArrayLength(env, list);
        status = BTRC_MIDI_OK;
        for (jsize index = 0; index + 4 < count && status == BTRC_MIDI_OK; index += 5) {
            BtrcMidiDeviceRow row;
            char direction[8];
            char isVirtual[8];
            memset(&row, 0, sizeof row);
            if (!copyElement(env, list, index, row.id, sizeof row.id) ||
                !copyElement(env, list, index + 1, row.name, sizeof row.name) ||
                !copyElement(env, list, index + 2, row.manufacturer, sizeof row.manufacturer) ||
                !copyElement(env, list, index + 3, direction, sizeof direction) ||
                !copyElement(env, list, index + 4, isVirtual, sizeof isVirtual)) {
                status = BTRC_MIDI_FAILED;
                break;
            }
            row.input = strcmp(direction, "in") == 0;
            row.output = !row.input;
            row.isVirtual = isVirtual[0] == '1';
            if (!btrcMidiAppend(inventory, &row)) status = BTRC_MIDI_FAILED;
        }
    }
    if (!leave(&call) && status == BTRC_MIDI_OK) status = BTRC_MIDI_FAILED;
    return status;
}

/* Fills `row` with the listed port that has this id. */
static int findRow(const char *id, BtrcMidiDeviceRow *row) {
    struct BtrcMidiInventoryStorage inventory = {0};
    int status = btrcPlatformMidiEnumerate(&inventory);
    if (status == BTRC_MIDI_OK) {
        status = BTRC_MIDI_MISSING;
        for (int index = 0; index < inventory.count; index++) {
            if (strcmp(inventory.rows[index].id, id) == 0) {
                *row = inventory.rows[index];
                status = BTRC_MIDI_OK;
                break;
            }
        }
    }
    free(inventory.rows);
    return status;
}

static void closeJava(jobject device) {
    Call call = {0};
    JNIEnv *env = enter(&call);
    if (!env) return;
    jmethodID method = (*env)->GetStaticMethodID(env, bridge.type, "close", "(Landroid/media/midi/MidiDevice;)V");
    if (method) (*env)->CallStaticVoidMethod(env, bridge.type, method, device);
    (*env)->DeleteGlobalRef(env, device);
    leave(&call);
}

static void closePort(AndroidPort *port) {
    if (port->receiving) AMidiOutputPort_close(port->receiving);
    if (port->sending) AMidiInputPort_close(port->sending);
    if (port->device) AMidiDevice_release(port->device);
    if (port->java) closeJava(port->java);
    free(port);
}

/* Opens the device an `android:<device>:<in|out>:<port>` id names and the
 * port on it. */
static int openPort(const char *id, int input, BtrcMidiDeviceRow *row, AndroidPort **opened) {
    int deviceId = -1;
    int portNumber = -1;
    char trailing = 0;
    if (sscanf(id, input ? "android:%d:in:%d%c" : "android:%d:out:%d%c", &deviceId, &portNumber, &trailing) != 2 ||
        deviceId < 0 || portNumber < 0) {
        return BTRC_MIDI_MISSING;
    }
    int status = findRow(id, row);
    if (status != BTRC_MIDI_OK) return status;
    AndroidPort *port = calloc(1, sizeof *port);
    if (!port) return BTRC_MIDI_FAILED;
    atomic_init(&port->stopping, 0);
    Call call = {0};
    JNIEnv *env = enter(&call);
    if (!env) {
        free(port);
        return BTRC_MIDI_UNAVAILABLE;
    }
    jmethodID method = (*env)->GetStaticMethodID(env, bridge.type, "open", "(I)Landroid/media/midi/MidiDevice;");
    jobject device = method ? (*env)->CallStaticObjectMethod(env, bridge.type, method, (jint)deviceId) : NULL;
    status = BTRC_MIDI_MISSING;
    if (device && !(*env)->ExceptionCheck(env)) {
        port->java = (*env)->NewGlobalRef(env, device);
        status = BTRC_MIDI_FAILED;
        if (port->java && AMidiDevice_fromJava(env, port->java, &port->device) == AMEDIA_OK) {
            media_status_t result = input ? AMidiOutputPort_open(port->device, portNumber, &port->receiving)
                                          : AMidiInputPort_open(port->device, portNumber, &port->sending);
            /* A device's input port admits one writer at a time. */
            status = result == AMEDIA_OK ? BTRC_MIDI_OK : input ? BTRC_MIDI_FAILED : BTRC_MIDI_BUSY;
        }
    }
    if (!leave(&call) && status == BTRC_MIDI_OK) status = BTRC_MIDI_FAILED;
    if (status != BTRC_MIDI_OK) {
        closePort(port);
        return status;
    }
    *opened = port;
    return BTRC_MIDI_OK;
}

/* ── input ──────────────────────────────────────────────────────────────── */

/* AMidi has no blocking read, so the reader looks once a millisecond. The
 * framework stamped each message when it arrived, so the wait adds delay and
 * no error to the timestamp. */
static void *readerThread(void *argument) {
    AndroidPort *port = argument;
    uint8_t bytes[1024];
    while (!atomic_load(&port->stopping)) {
        int32_t opcode = 0;
        size_t count = 0;
        int64_t stamp = 0;
        ssize_t got = AMidiOutputPort_receive(port->receiving, &opcode, bytes, sizeof bytes, &count, &stamp);
        if (got > 0) {
            if (opcode == AMIDI_OPCODE_DATA && count > 0) {
                btrcMidiDeliverBytes(port->owner, bytes, count, stamp > 0 ? (unsigned long long)stamp : btrcPlatformMidiNow());
            }
            continue;
        }
        struct timespec nap = {0, 1000000};
        nanosleep(&nap, NULL);
    }
    return NULL;
}

int btrcPlatformMidiInputOpen(struct BtrcMidiInputStorage *input, const char *id) {
    AndroidPort *port = NULL;
    if (!id) return BTRC_MIDI_UNSUPPORTED;
    int status = openPort(id, 1, &input->row, &port);
    if (status != BTRC_MIDI_OK) return status;
    port->owner = input;
    if (pthread_create(&port->reader, NULL, readerThread, port) != 0) {
        closePort(port);
        return BTRC_MIDI_FAILED;
    }
    input->platform = port;
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiInputClose(struct BtrcMidiInputStorage *input) {
    AndroidPort *port = input->platform;
    atomic_store(&port->stopping, 1);
    pthread_join(port->reader, NULL);
    closePort(port);
    input->platform = NULL;
}

/* ── output ─────────────────────────────────────────────────────────────── */

int btrcPlatformMidiOutputOpen(struct BtrcMidiOutputStorage *output, const char *id) {
    AndroidPort *port = NULL;
    if (!id) return BTRC_MIDI_UNSUPPORTED;
    int status = openPort(id, 0, &output->row, &port);
    if (status != BTRC_MIDI_OK) return status;
    output->platform = port;
    return BTRC_MIDI_OK;
}

void btrcPlatformMidiOutputClose(struct BtrcMidiOutputStorage *output) {
    closePort(output->platform);
    output->platform = NULL;
}

int btrcPlatformMidiOutputSend(struct BtrcMidiOutputStorage *output, const BtrcMidiRecord *records, unsigned count,
                               int flush) {
    (void)flush;
    AndroidPort *port = output->platform;
    for (unsigned index = 0; index < count; index++) {
        const BtrcMidiRecord *record = &records[index];
        if (record->length == 0) continue;
        if (AMidiInputPort_send(port->sending, record->bytes, record->length) < 0) return BTRC_MIDI_FAILED;
    }
    return BTRC_MIDI_OK;
}
