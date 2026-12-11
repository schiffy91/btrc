#include "Slots.h"
#include <stdlib.h>
#include <string.h>

static BtrcGamepadSlot slots[BTRC_GAMEPAD_SLOTS];
static long long lastSerial;

BtrcGamepadSlot *btrcGamepadSlot(int slot) {
    return slot >= 0 && slot < BTRC_GAMEPAD_SLOTS ? &slots[slot] : NULL;
}

void btrcGamepadSlotClear(BtrcGamepadSlot *slot) {
    memset(slot, 0, sizeof *slot);
    slot->batteryLevel = -1;
}

void btrcGamepadSlotName(BtrcGamepadSlot *slot, const char *name) {
    size_t length = name ? strlen(name) : 0;
    if (length >= sizeof slot->name) {
        length = sizeof slot->name - 1;
        while (length > 0 && ((unsigned char)name[length] & 0xC0) == 0x80) length--;
    }
    if (length) memcpy(slot->name, name, length);
    slot->name[length] = '\0';
}

char *btrcGamepadText(const char *text) {
    size_t size = strlen(text) + 1;
    char *copy = malloc(size);
    if (copy) memcpy(copy, text, size);
    return copy;
}

long long btrcGamepadNextSerial(void) { return ++lastSerial; }

int btrcGamepadSlots(void) { return BTRC_GAMEPAD_SLOTS; }

long long btrcGamepadSerial(int slot) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad ? pad->serial : 0;
}

char *btrcGamepadName(int slot) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad && pad->serial ? btrcGamepadText(pad->name) : NULL;
}

int btrcGamepadVendor(int slot) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad && pad->serial ? pad->vendor : 0;
}

int btrcGamepadProduct(int slot) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad && pad->serial ? pad->product : 0;
}

unsigned long long btrcGamepadControls(int slot) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad && pad->serial ? pad->controls : 0;
}

int btrcGamepadAxes(int slot) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad && pad->serial ? pad->axes : 0;
}

unsigned long long btrcGamepadButtons(int slot) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad && pad->serial ? pad->buttons : 0;
}

float btrcGamepadAxis(int slot, int axis) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad && pad->serial && axis >= 0 && axis < BTRC_GAMEPAD_AXES ? pad->axis[axis] : 0.0f;
}

int btrcGamepadCanRumble(int slot) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad && pad->serial ? pad->rumble : 0;
}

int btrcGamepadBatteryLevel(int slot) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad && pad->serial ? pad->batteryLevel : -1;
}

int btrcGamepadBatteryStatus(int slot) {
    BtrcGamepadSlot *pad = btrcGamepadSlot(slot);
    return pad && pad->serial ? pad->batteryStatus : 0;
}
