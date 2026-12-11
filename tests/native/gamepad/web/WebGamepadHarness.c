/* Runs Web/WebGamepad.c under Node against the stand-in Gamepad API in
 * FakeNavigator.js. Built with emcc and --pre-js FakeNavigator.js; prints
 * "web gamepad ok" and returns 0 when every check holds. */
#include <emscripten.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "GamepadHost.h"

static int failures;

static void check(int holds, const char *what) {
    if (holds) return;
    printf("FAILED: %s\n", what);
    failures++;
}

static int near(float left, float right) {
    float gap = left - right;
    return gap < 0.001f && gap > -0.001f;
}

static int named(int slot, const char *expected) {
    char *name = btrcGamepadName(slot);
    int same = name && strcmp(name, expected) == 0;
    free(name);
    return same;
}

int main(void) {
    char *layout = btrcGamepadLayout();
    check(layout && strcmp(layout, "Gamepad API") == 0, "layout name");
    free(layout);
    check(btrcGamepadStart() == 1, "start");
    btrcGamepadRefresh();
    for (int slot = 0; slot < btrcGamepadSlots(); slot++) check(btrcGamepadSerial(slot) == 0, "no pads at first");

    /* A Chrome-style pad with the standard seventeen buttons and motors. */
    EM_ASM({ fakeStep(1); });
    btrcGamepadRefresh();
    long long first = btrcGamepadSerial(0);
    check(first > 0, "the pad is listed");
    check(named(0, "Xbox 360 Controller (STANDARD GAMEPAD Vendor: 045e Product: 028e)"), "name");
    check(btrcGamepadVendor(0) == 0x045e && btrcGamepadProduct(0) == 0x028e, "ids from a Chrome id");
    check(btrcGamepadControls(0) == 0x1FFFFULL, "seventeen buttons");
    check(btrcGamepadAxes(0) == 0x3F, "six axes");
    check(btrcGamepadCanRumble(0) == 1, "motors");
    check(btrcGamepadBatteryLevel(0) == -1, "no battery in the Gamepad API");
    check(btrcGamepadButtons(0) == 0, "nothing held");

    /* Buttons in the standard mapping's order, and y turned upward. */
    EM_ASM({ fakeStep(2); });
    btrcGamepadRefresh();
    check(btrcGamepadSerial(0) == first, "the serial stays while the pad stays");
    check(btrcGamepadButtons(0) == ((1ULL << 0) | (1ULL << 11) | (1ULL << 13) | (1ULL << 10) | (1ULL << 7)), "south, left stick, d-pad up, guide and the right trigger");
    check(near(btrcGamepadAxis(0, 4), 0.3f) && near(btrcGamepadAxis(0, 5), 0.8f), "trigger travel");
    check(near(btrcGamepadAxis(0, 0), 0.25f) && near(btrcGamepadAxis(0, 1), 1.0f), "left stick, y upward");
    check(near(btrcGamepadAxis(0, 2), -0.5f) && near(btrcGamepadAxis(0, 3), -1.0f), "right stick, y upward");

    /* A Firefox-style id, an eighteenth button and no motors; and a pad
     * without the standard mapping, which is left out. */
    EM_ASM({ fakeStep(3); });
    btrcGamepadRefresh();
    long long second = btrcGamepadSerial(1);
    check(second > first, "a second pad gets its own serial");
    check(btrcGamepadVendor(1) == 0x054c && btrcGamepadProduct(1) == 0x0ce6, "ids from a Firefox id");
    check(btrcGamepadControls(1) == 0x3FFFFULL && btrcGamepadButtons(1) == (1ULL << 17), "the eighteenth button is the extra button");
    check(btrcGamepadCanRumble(1) == 0 && btrcGamepadRumble(1, 1.0f, 1.0f, 100) == 0, "no motors, no rumble");
    check(btrcGamepadSerial(2) == 0 && btrcGamepadSerial(3) == 0, "a pad without the standard mapping is not listed");

    /* Rumble reaches the actuator with its strengths and duration. */
    check(btrcGamepadRumble(0, 0.5f, 1.0f, 200) == 1, "rumble plays");
    check(EM_ASM_INT({ return fakeLastRumble(); }) == 1, "the effect the actuator got");
    check(btrcGamepadRumble(0, 0.0f, 0.0f, 0) == 1, "rumble stops");
    check(EM_ASM_INT({ return fakeLastRumble(); }) == 2, "stopping resets the actuator");

    /* Unplugging empties the slot; another pad at the same index is a new connection. */
    EM_ASM({ fakeStep(4); });
    btrcGamepadRefresh();
    check(btrcGamepadSerial(0) == 0 && btrcGamepadButtons(0) == 0, "the unplugged pad is gone");
    check(btrcGamepadSerial(1) > second, "a different pad at the same index is a new connection");
    check(btrcGamepadProduct(1) == 0x0b13 && btrcGamepadButtons(1) == 0, "the new pad starts clean");
    EM_ASM({ fakeStep(5); });
    btrcGamepadRefresh();
    check(btrcGamepadSerial(1) == 0, "a pad marked disconnected is gone");

    btrcGamepadStop();
    btrcGamepadRefresh();
    check(btrcGamepadSerial(0) == 0, "stopped");
    if (failures) return 1;
    printf("web gamepad ok\n");
    return 0;
}
