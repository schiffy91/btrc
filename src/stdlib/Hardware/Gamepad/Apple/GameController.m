/* Game controllers on macOS, iOS and iPadOS through the GameController
 * framework. The framework announces pads with notifications on the main
 * thread and keeps each pad's elements current; Refresh copies those values
 * into the slot table. Pads without the extended profile, such as a remote,
 * are left out. */
#import <CoreHaptics/CoreHaptics.h>
#import <Foundation/Foundation.h>
#import <GameController/GameController.h>
#import <TargetConditionals.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>
#include "../Native/Slots.h"

typedef struct {
    GCController *controller;
    long long serial;
    CHHapticEngine *engines[2];
    id<CHHapticPatternPlayer> players[2];
} ApplePad;

@interface BTRCGamepadObserver : NSObject
- (void)connected:(NSNotification *)note;
- (void)disconnected:(NSNotification *)note;
@end

static pthread_mutex_t lock = PTHREAD_MUTEX_INITIALIZER;
static ApplePad pads[BTRC_GAMEPAD_SLOTS];
static BTRCGamepadObserver *observer;
static int users;

/* Call with the lock held. */
static void quiet(ApplePad *pad) {
    for (int index = 0; index < 2; index++) {
        if (pad->players[index]) {
            [pad->players[index] stopAtTime:CHHapticTimeImmediate error:NULL];
            [pad->players[index] release];
            pad->players[index] = nil;
        }
    }
}

/* Call with the lock held. */
static void forget(ApplePad *pad) {
    quiet(pad);
    for (int index = 0; index < 2; index++) {
        if (pad->engines[index]) {
            [pad->engines[index] stopWithCompletionHandler:nil];
            [pad->engines[index] release];
            pad->engines[index] = nil;
        }
    }
    [pad->controller release];
    pad->controller = nil;
    pad->serial = 0;
}

static void attach(GCController *controller) {
    if (!controller.extendedGamepad) return;
    pthread_mutex_lock(&lock);
    ApplePad *spare = NULL;
    for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) {
        if (pads[index].controller == controller) {
            spare = NULL;
            break;
        }
        if (!pads[index].controller && !spare) spare = &pads[index];
    }
    if (spare && users > 0) {
        spare->controller = [controller retain];
        spare->serial = btrcGamepadNextSerial();
    }
    pthread_mutex_unlock(&lock);
}

static void detach(GCController *controller) {
    pthread_mutex_lock(&lock);
    for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) {
        if (pads[index].controller == controller) forget(&pads[index]);
    }
    pthread_mutex_unlock(&lock);
}

@implementation BTRCGamepadObserver
- (void)connected:(NSNotification *)note {
    id object = note.object;
    if ([object isKindOfClass:[GCController class]]) attach(object);
}

- (void)disconnected:(NSNotification *)note {
    id object = note.object;
    if ([object isKindOfClass:[GCController class]]) detach(object);
}
@end

static void button(GCControllerButtonInput *input, int number, BtrcGamepadSlot *slot) {
    if (!input) return;
    slot->controls |= 1ULL << number;
    if (input.isPressed) slot->buttons |= 1ULL << number;
}

/* A trigger is a button from half travel, as on every other platform;
 * GameController's own isPressed turns true as soon as the trigger moves. */
static void trigger(GCControllerButtonInput *input, int number, int axis, BtrcGamepadSlot *slot) {
    if (!input) return;
    float travel = input.value;
    slot->controls |= 1ULL << number;
    slot->axes |= 1 << axis;
    slot->axis[axis] = travel < 0.0f ? 0.0f : (travel > 1.0f ? 1.0f : travel);
    if (travel >= 0.5f) slot->buttons |= 1ULL << number;
}

static void stick(GCControllerDirectionPad *input, int x, int y, BtrcGamepadSlot *slot) {
    if (!input) return;
    slot->axes |= (1 << x) | (1 << y);
    slot->axis[x] = input.xAxis.value;
    slot->axis[y] = input.yAxis.value;
}

/* Call with the lock held. */
static void capture(ApplePad *pad, BtrcGamepadSlot *slot) {
    GCController *controller = pad->controller;
    GCExtendedGamepad *profile = controller.extendedGamepad;
    if (slot->serial != pad->serial) {
        btrcGamepadSlotClear(slot);
        slot->serial = pad->serial;
        NSString *name = controller.vendorName ? controller.vendorName : controller.productCategory;
        btrcGamepadSlotName(slot, name ? name.UTF8String : "Controller");
    }
    slot->controls = 0;
    slot->axes = 0;
    slot->buttons = 0;
    memset(slot->axis, 0, sizeof slot->axis);
    button(profile.buttonA, BTRC_PAD_SOUTH, slot);
    button(profile.buttonB, BTRC_PAD_EAST, slot);
    button(profile.buttonX, BTRC_PAD_WEST, slot);
    button(profile.buttonY, BTRC_PAD_NORTH, slot);
    button(profile.leftShoulder, BTRC_PAD_LEFT_SHOULDER, slot);
    button(profile.rightShoulder, BTRC_PAD_RIGHT_SHOULDER, slot);
    trigger(profile.leftTrigger, BTRC_PAD_LEFT_TRIGGER, BTRC_PAD_LEFT_TRAVEL, slot);
    trigger(profile.rightTrigger, BTRC_PAD_RIGHT_TRIGGER, BTRC_PAD_RIGHT_TRAVEL, slot);
    button(profile.buttonOptions, BTRC_PAD_BACK, slot);
    button(profile.buttonMenu, BTRC_PAD_START, slot);
    button(profile.buttonHome, BTRC_PAD_GUIDE, slot);
    button(profile.leftThumbstickButton, BTRC_PAD_LEFT_STICK, slot);
    button(profile.rightThumbstickButton, BTRC_PAD_RIGHT_STICK, slot);
    button(profile.dpad.up, BTRC_PAD_DPAD_UP, slot);
    button(profile.dpad.down, BTRC_PAD_DPAD_DOWN, slot);
    button(profile.dpad.left, BTRC_PAD_DPAD_LEFT, slot);
    button(profile.dpad.right, BTRC_PAD_DPAD_RIGHT, slot);
    stick(profile.leftThumbstick, BTRC_PAD_LEFT_X, BTRC_PAD_LEFT_Y, slot);
    stick(profile.rightThumbstick, BTRC_PAD_RIGHT_X, BTRC_PAD_RIGHT_Y, slot);
    if ([profile isKindOfClass:[GCXboxGamepad class]]) {
        /* Elite paddles P1 to P4: upper right, lower right, upper left, lower left. */
        GCXboxGamepad *xbox = (GCXboxGamepad *)profile;
        button(xbox.buttonShare, BTRC_PAD_MISC, slot);
        button(xbox.paddleButton1, BTRC_PAD_RIGHT_GRIP_UPPER, slot);
        button(xbox.paddleButton2, BTRC_PAD_RIGHT_GRIP_LOWER, slot);
        button(xbox.paddleButton3, BTRC_PAD_LEFT_GRIP_UPPER, slot);
        button(xbox.paddleButton4, BTRC_PAD_LEFT_GRIP_LOWER, slot);
    } else if ([profile isKindOfClass:[GCDualSenseGamepad class]]) {
        button(((GCDualSenseGamepad *)profile).touchpadButton, BTRC_PAD_TOUCHPAD, slot);
    } else if ([profile isKindOfClass:[GCDualShockGamepad class]]) {
        button(((GCDualShockGamepad *)profile).touchpadButton, BTRC_PAD_TOUCHPAD, slot);
    }
    slot->rumble = controller.haptics != nil;
    GCDeviceBattery *battery = controller.battery;
    slot->batteryLevel = -1;
    slot->batteryStatus = 0;
    if (battery) {
        float level = battery.batteryLevel;
        slot->batteryLevel = level <= 0.0f ? 0 : (level >= 1.0f ? 100 : (int)(level * 100.0f + 0.5f));
        GCDeviceBatteryState state = battery.batteryState;
        slot->batteryStatus = state == GCDeviceBatteryStateDischarging ? 1 : (state == GCDeviceBatteryStateCharging ? 2 : (state == GCDeviceBatteryStateFull ? 3 : 0));
    }
}

/* GameController posts its notifications on the main queue. A program with
 * no run loop of its own never drains that queue, so drain it here when the
 * caller is the main thread and its run loop is not already running. */
static void drain(void) {
    if (![NSThread isMainThread]) return;
    CFStringRef mode = CFRunLoopCopyCurrentMode(CFRunLoopGetMain());
    if (mode) {
        CFRelease(mode);
        return;
    }
    for (int turn = 0; turn < 16; turn++) {
        if (CFRunLoopRunInMode(kCFRunLoopDefaultMode, 0, true) != kCFRunLoopRunHandledSource) break;
    }
}

int btrcGamepadStart(void) {
    @autoreleasepool {
        pthread_mutex_lock(&lock);
        int first = users++ == 0;
        if (first) observer = [[BTRCGamepadObserver alloc] init];
        pthread_mutex_unlock(&lock);
        if (!first) return 1;
        NSNotificationCenter *center = [NSNotificationCenter defaultCenter];
        [center addObserver:observer selector:@selector(connected:) name:GCControllerDidConnectNotification object:nil];
        [center addObserver:observer selector:@selector(disconnected:) name:GCControllerDidDisconnectNotification object:nil];
#if TARGET_OS_OSX
        GCController.shouldMonitorBackgroundEvents = YES;
#endif
        for (GCController *controller in [GCController controllers]) attach(controller);
        return 1;
    }
}

void btrcGamepadStop(void) {
    @autoreleasepool {
        pthread_mutex_lock(&lock);
        BTRCGamepadObserver *leaving = nil;
        if (users > 0 && --users == 0) {
            leaving = observer;
            observer = nil;
            for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) {
                if (pads[index].controller) forget(&pads[index]);
                btrcGamepadSlotClear(btrcGamepadSlot(index));
            }
        }
        pthread_mutex_unlock(&lock);
        if (leaving) {
            [[NSNotificationCenter defaultCenter] removeObserver:leaving];
            [leaving release];
        }
    }
}

void btrcGamepadRefresh(void) {
    @autoreleasepool {
        drain();
        pthread_mutex_lock(&lock);
        for (int index = 0; index < BTRC_GAMEPAD_SLOTS; index++) {
            BtrcGamepadSlot *slot = btrcGamepadSlot(index);
            if (pads[index].controller) {
                capture(&pads[index], slot);
            } else if (slot->serial) {
                btrcGamepadSlotClear(slot);
            }
        }
        pthread_mutex_unlock(&lock);
    }
}

char *btrcGamepadLayout(void) { return btrcGamepadText("GameController"); }

/* Call with the lock held. Plays one continuous haptic event on one engine. */
static int play(ApplePad *pad, GCDeviceHaptics *haptics, int index, GCHapticsLocality place, float strength, int milliseconds) {
    if (strength <= 0.0f) return 1;
    if (!pad->engines[index]) {
        CHHapticEngine *engine = [haptics createEngineWithLocality:place];
        if (!engine) return 0;
        pad->engines[index] = [engine retain];
    }
    CHHapticEngine *engine = pad->engines[index];
    NSError *error = nil;
    if (![engine startAndReturnError:&error]) {
        [engine release];
        pad->engines[index] = nil;
        return 0;
    }
    CHHapticEventParameter *intensity = [[[CHHapticEventParameter alloc] initWithParameterID:CHHapticEventParameterIDHapticIntensity value:strength > 1.0f ? 1.0f : strength] autorelease];
    CHHapticEvent *event = [[[CHHapticEvent alloc] initWithEventType:CHHapticEventTypeHapticContinuous parameters:@[intensity] relativeTime:0 duration:milliseconds / 1000.0] autorelease];
    CHHapticPattern *pattern = [[[CHHapticPattern alloc] initWithEvents:@[event] parameters:@[] error:&error] autorelease];
    if (!pattern) return 0;
    id<CHHapticPatternPlayer> player = [engine createPlayerWithPattern:pattern error:&error];
    if (!player || ![player startAtTime:CHHapticTimeImmediate error:&error]) return 0;
    pad->players[index] = [player retain];
    return 1;
}

int btrcGamepadRumble(int slot, float low, float high, int milliseconds) {
    @autoreleasepool {
        BtrcGamepadSlot *seen = btrcGamepadSlot(slot);
        if (!seen) return 0;
        int played = 0;
        pthread_mutex_lock(&lock);
        ApplePad *pad = &pads[slot];
        GCDeviceHaptics *haptics = pad->controller && pad->serial == seen->serial ? pad->controller.haptics : nil;
        if (haptics) {
            quiet(pad);
            if (milliseconds <= 0 || (low <= 0.0f && high <= 0.0f)) {
                played = 1;
            } else {
                NSSet<GCHapticsLocality> *places = haptics.supportedLocalities;
                if ([places containsObject:GCHapticsLocalityLeftHandle] && [places containsObject:GCHapticsLocalityRightHandle]) {
                    int left = play(pad, haptics, 0, GCHapticsLocalityLeftHandle, low, milliseconds);
                    int right = play(pad, haptics, 1, GCHapticsLocalityRightHandle, high, milliseconds);
                    played = left && right;
                } else {
                    played = play(pad, haptics, 0, GCHapticsLocalityDefault, low > high ? low : high, milliseconds);
                }
            }
        }
        pthread_mutex_unlock(&lock);
        return played;
    }
}
