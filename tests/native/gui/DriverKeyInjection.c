/* Prints the physical key a shim app-driver key event carries.
 *
 * Each argument is a driver key name, or `text:<c>` for a key given only as
 * one character of text. For each, the program emits the driver's key events
 * through btrcShimEmitKeyEvents and prints `<argument> <physicalSet>
 * <physicalCode>` for the key-down event. Build it with
 * -DBTRC_SHIM_DRIVER_PHYSICAL_SET=<set> to take another platform's scan-code
 * namespace. */
#include "UI/Native/Shim/ShimInjectUtil.h"

#include <stdio.h>
#include <string.h>

static BtrcShimEvent gKeyDown;
static int gKeyDowns = 0;
static int gKeyUps = 0;

static bool captureKey(void* ctx, const BtrcShimEvent* ev, const char* text) {
	(void)ctx;
	(void)text;
	if (ev->type == (unsigned int)BTRC_SHIM_EVENT_KEY_DOWN) {
		gKeyDown = *ev;
		gKeyDowns++;
	} else if (ev->type == (unsigned int)BTRC_SHIM_EVENT_KEY_UP) {
		if (ev->physicalSet != gKeyDown.physicalSet || ev->physicalCode != gKeyDown.physicalCode) {
			return false;
		}
		gKeyUps++;
	}
	return true;
}

int main(int argc, char** argv) {
	for (int i = 1; i < argc; i++) {
		const char* name = argv[i];
		const char* text = "";
		if (strncmp(name, "text:", 5u) == 0) {
			text = name + 5;
			name = "";
		}
		gKeyDowns = 0;
		gKeyUps = 0;
		memset(&gKeyDown, 0, sizeof(gKeyDown));
		bool ok = btrcShimEmitKeyEvents(captureKey, NULL, 1u, name, text, 0u);
		if (!ok || gKeyDowns != 1 || gKeyUps != 1) {
			printf("%s error\n", argv[i]);
			continue;
		}
		printf("%s %d %u\n", argv[i], (int)gKeyDown.physicalSet, gKeyDown.physicalCode);
	}
	return 0;
}
