#import <Foundation/Foundation.h>
#import <GameController/GameController.h>
#include <stdint.h>
#include "SnapshotPads.h"

static GCController *controllerOf(long long pad) { return (__bridge GCController *)(void *)(intptr_t)pad; }

long long btrcSnapshotPadNew(void) {
    @autoreleasepool {
        GCController *controller = [GCController controllerWithExtendedGamepad];
        return controller ? (long long)(intptr_t)CFRetain((__bridge CFTypeRef)controller) : 0;
    }
}

void btrcSnapshotPadFree(long long pad) {
    if (pad) CFRelease((CFTypeRef)(void *)(intptr_t)pad);
}

void btrcSnapshotPadConnect(long long pad) {
    @autoreleasepool {
        [[NSNotificationCenter defaultCenter] postNotificationName:GCControllerDidConnectNotification object:controllerOf(pad)];
    }
}

void btrcSnapshotPadDisconnect(long long pad) {
    @autoreleasepool {
        [[NSNotificationCenter defaultCenter] postNotificationName:GCControllerDidDisconnectNotification object:controllerOf(pad)];
    }
}

/* 1 when the profile has the button and it was set. */
int btrcSnapshotPadButton(long long pad, int button, float value) {
    @autoreleasepool {
        GCExtendedGamepad *profile = controllerOf(pad).extendedGamepad;
        GCControllerButtonInput *input = nil;
        switch (button) {
        case 0: input = profile.buttonA; break;
        case 1: input = profile.buttonB; break;
        case 2: input = profile.buttonX; break;
        case 3: input = profile.buttonY; break;
        case 4: input = profile.leftShoulder; break;
        case 5: input = profile.rightShoulder; break;
        case 6: input = profile.leftTrigger; break;
        case 7: input = profile.rightTrigger; break;
        case 8: input = profile.buttonOptions; break;
        case 9: input = profile.buttonMenu; break;
        case 10: input = profile.buttonHome; break;
        case 11: input = profile.leftThumbstickButton; break;
        case 12: input = profile.rightThumbstickButton; break;
        default: break;
        }
        if (!input) return 0;
        [input setValue:value];
        return 1;
    }
}

void btrcSnapshotPadStick(long long pad, int stick, float x, float y) {
    @autoreleasepool {
        GCExtendedGamepad *profile = controllerOf(pad).extendedGamepad;
        GCControllerDirectionPad *input = stick == 0 ? profile.leftThumbstick : (stick == 1 ? profile.rightThumbstick : profile.dpad);
        [input setValueForXAxis:x yAxis:y];
    }
}
