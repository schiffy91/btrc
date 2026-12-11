/* Game controllers on Android. `Gamepads.java` watches Android's input
 * devices and hands each pad's key and joystick events to the functions
 * below on the activity's thread; Refresh copies what has arrived into the
 * slot table. A button that went down and up again between two Refreshes is
 * still shown as down in the first. */
#include "../Native/Slots.h"
#include "../../Android/JNI.h"
#include <stdlib.h>
#include <string.h>
#include <time.h>

typedef struct {
    int used;
    int device;
    long long serial;
    char name[128];
    int vendor;
    int product;
    unsigned long long controls;
    int axes;
    int rumble;
    unsigned long long keyed;
    unsigned long long derived;
    unsigned long long tapped;
    float axis[BTRC_GAMEPAD_AXES];
    int battery;
    long long batteryAt;
} AndroidPad;

static HardwareBinding gamepads = {.lock = PTHREAD_MUTEX_INITIALIZER};
static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static AndroidPad pads[BTRC_GAMEPAD_SLOTS];
static int users;

static long long milliseconds(void) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    return (long long)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

/* Call with the lock held. */
static AndroidPad *padOf(int device) {
    for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) {
        if (pads[index].used && pads[index].device == device) return &pads[index];
    }
    return NULL;
}

/* Call with the lock held. */
static void derive(AndroidPad *pad, int number, int down) {
    unsigned long long bit = 1ULL << number;
    if (down) {
        if (!((pad->keyed | pad->derived) & bit)) pad->tapped |= bit;
        pad->derived |= bit;
    } else {
        pad->derived &= ~bit;
    }
}

JNIEXPORT void JNICALL Java_dev_btrc_hardware_Gamepads_nativeInstall(JNIEnv *env, jclass type) {
    hardwareInstall(&gamepads, env, type);
}

JNIEXPORT void JNICALL Java_dev_btrc_hardware_Gamepads_nativeAttach(JNIEnv *env, jclass type, jint device, jstring name, jint vendor, jint product, jlong controls, jint axes, jboolean rumble) {
    (void)type;
    const char *text = name ? (*env)->GetStringUTFChars(env, name, NULL) : NULL;
    pthread_mutex_lock(&lock);
    AndroidPad *pad = padOf(device);
    for (int index = 0; !pad && users > 0 && index < BTRC_GAMEPAD_SLOTS; index++) {
        if (pads[index].used) continue;
        pad = &pads[index];
        memset(pad, 0, sizeof *pad);
        pad->used = 1;
        pad->device = device;
        pad->serial = btrcGamepadNextSerial();
        pad->battery = -1;
    }
    if (pad) {
        size_t length = text ? strlen(text) : 0;
        if (length >= sizeof pad->name) length = sizeof pad->name - 1;
        if (length) memcpy(pad->name, text, length);
        pad->name[length] = '\0';
        pad->vendor = vendor;
        pad->product = product;
        pad->controls = (unsigned long long)controls;
        pad->axes = axes;
        pad->rumble = rumble != JNI_FALSE;
    }
    pthread_mutex_unlock(&lock);
    if (text) (*env)->ReleaseStringUTFChars(env, name, text);
}

JNIEXPORT void JNICALL Java_dev_btrc_hardware_Gamepads_nativeDetach(JNIEnv *env, jclass type, jint device) {
    (void)env;
    (void)type;
    pthread_mutex_lock(&lock);
    AndroidPad *pad = padOf(device);
    if (pad) memset(pad, 0, sizeof *pad);
    pthread_mutex_unlock(&lock);
}

JNIEXPORT void JNICALL Java_dev_btrc_hardware_Gamepads_nativeButton(JNIEnv *env, jclass type, jint device, jint button, jboolean down) {
    (void)env;
    (void)type;
    if (button < 0 || button > BTRC_PAD_MISC) return;
    pthread_mutex_lock(&lock);
    AndroidPad *pad = padOf(device);
    if (pad) {
        unsigned long long bit = 1ULL << button;
        if (down) {
            if (!((pad->keyed | pad->derived) & bit)) pad->tapped |= bit;
            pad->keyed |= bit;
        } else {
            pad->keyed &= ~bit;
        }
        pad->controls |= bit;
        /* A trigger with a key and no axis still moves its axis. */
        if (button == BTRC_PAD_LEFT_TRIGGER && !(pad->axes & (1 << BTRC_PAD_LEFT_TRAVEL))) pad->axis[BTRC_PAD_LEFT_TRAVEL] = down ? 1.0f : 0.0f;
        if (button == BTRC_PAD_RIGHT_TRIGGER && !(pad->axes & (1 << BTRC_PAD_RIGHT_TRAVEL))) pad->axis[BTRC_PAD_RIGHT_TRAVEL] = down ? 1.0f : 0.0f;
    }
    pthread_mutex_unlock(&lock);
}

JNIEXPORT void JNICALL Java_dev_btrc_hardware_Gamepads_nativeAxes(JNIEnv *env, jclass type, jint device, jfloat leftX, jfloat leftY, jfloat rightX, jfloat rightY, jfloat leftTrigger, jfloat rightTrigger, jfloat hatX, jfloat hatY) {
    (void)env;
    (void)type;
    pthread_mutex_lock(&lock);
    AndroidPad *pad = padOf(device);
    if (pad) {
        pad->axis[BTRC_PAD_LEFT_X] = leftX;
        pad->axis[BTRC_PAD_LEFT_Y] = leftY;
        pad->axis[BTRC_PAD_RIGHT_X] = rightX;
        pad->axis[BTRC_PAD_RIGHT_Y] = rightY;
        if (pad->axes & (1 << BTRC_PAD_LEFT_TRAVEL)) {
            pad->axis[BTRC_PAD_LEFT_TRAVEL] = leftTrigger;
            derive(pad, BTRC_PAD_LEFT_TRIGGER, leftTrigger >= 0.5f);
        }
        if (pad->axes & (1 << BTRC_PAD_RIGHT_TRAVEL)) {
            pad->axis[BTRC_PAD_RIGHT_TRAVEL] = rightTrigger;
            derive(pad, BTRC_PAD_RIGHT_TRIGGER, rightTrigger >= 0.5f);
        }
        derive(pad, BTRC_PAD_DPAD_LEFT, hatX < -0.5f);
        derive(pad, BTRC_PAD_DPAD_RIGHT, hatX > 0.5f);
        derive(pad, BTRC_PAD_DPAD_UP, hatY < -0.5f);
        derive(pad, BTRC_PAD_DPAD_DOWN, hatY > 0.5f);
    }
    pthread_mutex_unlock(&lock);
}

/* Calls a static method of Gamepads that takes no arguments and returns a boolean. */
static int ask(const char *name) {
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&gamepads, &call);
    if (!env) return 0;
    jmethodID method = (*env)->GetStaticMethodID(env, gamepads.type, name, "()Z");
    jboolean answer = method && (*env)->CallStaticBooleanMethod(env, gamepads.type, method);
    return hardwareLeave(&call) && answer;
}

int btrcGamepadStart(void) {
    pthread_mutex_lock(&lock);
    int first = users++ == 0;
    pthread_mutex_unlock(&lock);
    if (!first) return 1;
    /* `start` lists the pads already attached, which re-enters nativeAttach. */
    if (ask("start")) return 1;
    pthread_mutex_lock(&lock);
    users--;
    pthread_mutex_unlock(&lock);
    return 0;
}

void btrcGamepadStop(void) {
    pthread_mutex_lock(&lock);
    int last = users > 0 && --users == 0;
    if (last) {
        memset(pads, 0, sizeof pads);
        for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) btrcGamepadSlotClear(btrcGamepadSlot(index));
    }
    pthread_mutex_unlock(&lock);
    if (!last) return;
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&gamepads, &call);
    if (!env) return;
    jmethodID method = (*env)->GetStaticMethodID(env, gamepads.type, "stop", "()V");
    if (method) (*env)->CallStaticVoidMethod(env, gamepads.type, method);
    hardwareLeave(&call);
}

static int batteryOf(int device) {
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&gamepads, &call);
    if (!env) return -1;
    jmethodID method = (*env)->GetStaticMethodID(env, gamepads.type, "battery", "(I)I");
    jint reading = method ? (*env)->CallStaticIntMethod(env, gamepads.type, method, device) : -1;
    return hardwareLeave(&call) ? reading : -1;
}

void btrcGamepadRefresh(void) {
    long long now = milliseconds();
    int due[BTRC_GAMEPAD_SLOTS];
    pthread_mutex_lock(&lock);
    for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) {
        due[index] = pads[index].used && now >= pads[index].batteryAt ? pads[index].device : -1;
        if (due[index] >= 0) pads[index].batteryAt = now + 5000;
    }
    pthread_mutex_unlock(&lock);
    /* The battery is asked outside the lock: the answer comes from Java. */
    int readings[BTRC_GAMEPAD_SLOTS];
    for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) readings[index] = due[index] >= 0 ? batteryOf(due[index]) : -1;
    pthread_mutex_lock(&lock);
    for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) {
        AndroidPad *pad = &pads[index];
        BtrcGamepadSlot *slot = btrcGamepadSlot(index);
        if (!pad->used) {
            if (slot->serial) btrcGamepadSlotClear(slot);
            continue;
        }
        if (due[index] == pad->device) pad->battery = readings[index];
        if (slot->serial != pad->serial) {
            btrcGamepadSlotClear(slot);
            slot->serial = pad->serial;
        }
        btrcGamepadSlotName(slot, pad->name);
        slot->vendor = pad->vendor;
        slot->product = pad->product;
        slot->controls = pad->controls;
        slot->axes = pad->axes;
        if (pad->controls & (1ULL << BTRC_PAD_LEFT_TRIGGER)) slot->axes |= 1 << BTRC_PAD_LEFT_TRAVEL;
        if (pad->controls & (1ULL << BTRC_PAD_RIGHT_TRIGGER)) slot->axes |= 1 << BTRC_PAD_RIGHT_TRAVEL;
        slot->rumble = pad->rumble;
        slot->buttons = pad->keyed | pad->derived | pad->tapped;
        pad->tapped = 0;
        memcpy(slot->axis, pad->axis, sizeof slot->axis);
        slot->batteryLevel = pad->battery < 0 ? -1 : (pad->battery & 0xFF);
        slot->batteryStatus = pad->battery < 0 ? 0 : ((pad->battery >> 8) & 3);
    }
    pthread_mutex_unlock(&lock);
}

char *btrcGamepadLayout(void) { return btrcGamepadText("InputDevice"); }

int btrcGamepadRumble(int slot, float low, float high, int duration) {
    BtrcGamepadSlot *seen = btrcGamepadSlot(slot);
    if (!seen) return 0;
    pthread_mutex_lock(&lock);
    int device = pads[slot].used && pads[slot].serial == seen->serial && pads[slot].rumble ? pads[slot].device : -1;
    pthread_mutex_unlock(&lock);
    if (device < 0) return 0;
    HardwareCall call = {0};
    JNIEnv *env = hardwareEnter(&gamepads, &call);
    if (!env) return 0;
    jmethodID method = (*env)->GetStaticMethodID(env, gamepads.type, "rumble", "(IIII)Z");
    jint heavy = (jint)((low < 0.0f ? 0.0f : (low > 1.0f ? 1.0f : low)) * 255.0f + 0.5f);
    jint light = (jint)((high < 0.0f ? 0.0f : (high > 1.0f ? 1.0f : high)) * 255.0f + 0.5f);
    jboolean played = method && (*env)->CallStaticBooleanMethod(env, gamepads.type, method, device, heavy, light, duration);
    return hardwareLeave(&call) && played;
}
