#ifndef BTRC_SHIM_INJECT_UTIL_H
#define BTRC_SHIM_INJECT_UTIL_H
/* Shared C11 event-construction helpers for the Shim app-driver input
 * injection hooks across Wayland, Win32, UIKit, and Android. */

#include "Shim.h"
#include "../DriverKeys.h"
#include <ctype.h>
#include <stdbool.h>
#include <stddef.h>
#include <string.h>

typedef bool (*BtrcShimInjectEmitFn)(void* ctx, const BtrcShimEvent* ev, const char* text);

/* The scan-code namespace this platform's real key events use, so an injected
 * key carries the same physical key a press would: AT set 1 from Win32, Linux
 * evdev codes from Android, HID usages from UIKit and XKB keycodes from
 * Wayland. */
#ifndef BTRC_SHIM_DRIVER_PHYSICAL_SET
#if defined(_WIN32)
#define BTRC_SHIM_DRIVER_PHYSICAL_SET BTRC_SHIM_PHYSICAL_AT_SET1
#elif defined(__ANDROID__)
#define BTRC_SHIM_DRIVER_PHYSICAL_SET BTRC_SHIM_PHYSICAL_EVDEV
#elif defined(__APPLE__)
#define BTRC_SHIM_DRIVER_PHYSICAL_SET BTRC_SHIM_PHYSICAL_USB_KEYBOARD
#else
#define BTRC_SHIM_DRIVER_PHYSICAL_SET BTRC_SHIM_PHYSICAL_XKB
#endif
#endif

/* A driver key's code in one scan-code namespace; false when it has none. */
static inline bool btrcShimDriverPhysicalCode(
	const BtrcDriverKey* key,
	enum BtrcShimPhysicalKeySet set,
	unsigned int* outCode
) {
	if (key == NULL) {
		return false;
	}
	switch (set) {
	case BTRC_SHIM_PHYSICAL_XKB:
		*outCode = (unsigned int)key->evdev + 8u;
		return true;
	case BTRC_SHIM_PHYSICAL_AT_SET1:
		*outCode = (unsigned int)key->atSet1;
		return true;
	case BTRC_SHIM_PHYSICAL_USB_KEYBOARD:
		*outCode = (unsigned int)key->usage;
		return true;
	case BTRC_SHIM_PHYSICAL_EVDEV:
		*outCode = (unsigned int)key->evdev;
		return true;
	case BTRC_SHIM_PHYSICAL_NONE:
	default:
		return false;
	}
}

static inline unsigned int btrcShimMapDriverButton(int button) {
	if (button == 2) {
		return 3u; /* secondary / right */
	}
	if (button == 3) {
		return 2u; /* middle */
	}
	return 1u; /* primary / left */
}

static inline bool btrcShimStrEqI(const char* a, const char* b) {
	if (a == NULL || b == NULL) {
		return false;
	}
	while (*a != '\0' && *b != '\0') {
		if (tolower((unsigned char)*a) != tolower((unsigned char)*b)) {
			return false;
		}
		a++;
		b++;
	}
	return *a == '\0' && *b == '\0';
}

static inline void btrcShimMapDriverKeyName(
	const char* keyName,
	const char* text,
	unsigned int* outKey,
	unsigned int* outScancode
) {
	*outKey = (unsigned int)BTRC_SHIM_KEY_UNKNOWN;
	*outScancode = 0u;
	if (keyName != NULL && keyName[0] != '\0') {
		if (btrcShimStrEqI(keyName, "escape") || btrcShimStrEqI(keyName, "esc")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_ESCAPE;
			return;
		}
		if (btrcShimStrEqI(keyName, "return") || btrcShimStrEqI(keyName, "enter")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_RETURN;
			return;
		}
		if (btrcShimStrEqI(keyName, "space") || strcmp(keyName, " ") == 0) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_SPACE;
			return;
		}
		if (btrcShimStrEqI(keyName, "tab")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_TAB;
			return;
		}
		if (btrcShimStrEqI(keyName, "backspace")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_BACKSPACE;
			*outScancode = (unsigned int)BTRC_SHIM_SCANCODE_BACKSPACE;
			return;
		}
		if (btrcShimStrEqI(keyName, "delete") || btrcShimStrEqI(keyName, "del")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_DELETE;
			return;
		}
		if (btrcShimStrEqI(keyName, "left") || btrcShimStrEqI(keyName, "arrowleft")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_LEFT;
			*outScancode = (unsigned int)BTRC_SHIM_SCANCODE_LEFT;
			return;
		}
		if (btrcShimStrEqI(keyName, "right") || btrcShimStrEqI(keyName, "arrowright")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_RIGHT;
			return;
		}
		if (btrcShimStrEqI(keyName, "up") || btrcShimStrEqI(keyName, "arrowup")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_UP;
			return;
		}
		if (btrcShimStrEqI(keyName, "down") || btrcShimStrEqI(keyName, "arrowdown")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_DOWN;
			return;
		}
		if (btrcShimStrEqI(keyName, "home")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_HOME;
			return;
		}
		if (btrcShimStrEqI(keyName, "end")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_END;
			*outScancode = (unsigned int)BTRC_SHIM_SCANCODE_END;
			return;
		}
		if (btrcShimStrEqI(keyName, "pageup") || btrcShimStrEqI(keyName, "page_up")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_PAGE_UP;
			return;
		}
		if (btrcShimStrEqI(keyName, "pagedown") || btrcShimStrEqI(keyName, "page_down")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_PAGE_DOWN;
			return;
		}
		if (btrcShimStrEqI(keyName, "shift") || btrcShimStrEqI(keyName, "leftshift")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_LSHIFT;
			return;
		}
		if (btrcShimStrEqI(keyName, "rightshift")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_RSHIFT;
			return;
		}
		if (btrcShimStrEqI(keyName, "alt") || btrcShimStrEqI(keyName, "option") || btrcShimStrEqI(keyName, "leftalt")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_LALT;
			return;
		}
		if (btrcShimStrEqI(keyName, "rightalt")) {
			*outKey = (unsigned int)BTRC_SHIM_KEY_RALT;
			return;
		}
		if (keyName[1] == '\0') {
			unsigned char ch = (unsigned char)tolower((unsigned char)keyName[0]);
			*outScancode = (unsigned int)ch;
			if (ch == 'a') {
				*outKey = (unsigned int)BTRC_SHIM_KEY_A;
			} else if (ch == 'c') {
				*outKey = (unsigned int)BTRC_SHIM_KEY_C;
			} else if (ch == 'v') {
				*outKey = (unsigned int)BTRC_SHIM_KEY_V;
			}
			return;
		}
	}
	if (text != NULL && text[0] != '\0' && text[1] == '\0') {
		unsigned char ch = (unsigned char)tolower((unsigned char)text[0]);
		*outScancode = (unsigned int)ch;
		if (ch == ' ') {
			*outKey = (unsigned int)BTRC_SHIM_KEY_SPACE;
		}
	}
}

static inline bool btrcShimEmitClickEvents(
	BtrcShimInjectEmitFn emit,
	void* ctx,
	unsigned int windowId,
	double x,
	double y,
	int button,
	int clickCount
) {
	if (emit == NULL || windowId == 0u) {
		return false;
	}
	if (clickCount < 1) {
		clickCount = 1;
	}
	if (clickCount > 3) {
		clickCount = 3;
	}
	unsigned int shimBtn = btrcShimMapDriverButton(button);
	BtrcShimEvent moveEv;
	memset(&moveEv, 0, sizeof(moveEv));
	moveEv.type = (unsigned int)BTRC_SHIM_EVENT_MOUSE_MOTION;
	moveEv.window = windowId;
	moveEv.x = (float)x;
	moveEv.y = (float)y;
	bool ok = emit(ctx, &moveEv, NULL);
	for (int c = 1; c <= clickCount; c++) {
		BtrcShimEvent downEv;
		memset(&downEv, 0, sizeof(downEv));
		downEv.type = (unsigned int)BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN;
		downEv.window = windowId;
		downEv.x = (float)x;
		downEv.y = (float)y;
		downEv.button = shimBtn;
		downEv.clicks = (unsigned int)c;
		downEv.down = 1;
		ok = emit(ctx, &downEv, NULL) && ok;

		BtrcShimEvent upEv = downEv;
		upEv.type = (unsigned int)BTRC_SHIM_EVENT_MOUSE_BUTTON_UP;
		upEv.down = 0;
		ok = emit(ctx, &upEv, NULL) && ok;
	}
	return ok;
}

static inline bool btrcShimEmitDragEvents(
	BtrcShimInjectEmitFn emit,
	void* ctx,
	unsigned int windowId,
	double fromX,
	double fromY,
	double toX,
	double toY,
	int steps
) {
	if (emit == NULL || windowId == 0u) {
		return false;
	}
	if (steps < 1) {
		steps = 1;
	}
	if (steps > 256) {
		steps = 256;
	}
	BtrcShimEvent ev;
	memset(&ev, 0, sizeof(ev));
	ev.window = windowId;
	ev.type = (unsigned int)BTRC_SHIM_EVENT_MOUSE_MOTION;
	ev.x = (float)fromX;
	ev.y = (float)fromY;
	bool ok = emit(ctx, &ev, NULL);

	ev.type = (unsigned int)BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN;
	ev.button = 1u;
	ev.clicks = 1u;
	ev.down = 1;
	ok = emit(ctx, &ev, NULL) && ok;

	for (int i = 1; i <= steps; i++) {
		double t = (double)i / (double)steps;
		BtrcShimEvent mv;
		memset(&mv, 0, sizeof(mv));
		mv.type = (unsigned int)BTRC_SHIM_EVENT_MOUSE_MOTION;
		mv.window = windowId;
		mv.x = (float)(fromX + (toX - fromX) * t);
		mv.y = (float)(fromY + (toY - fromY) * t);
		ok = emit(ctx, &mv, NULL) && ok;
	}

	ev.type = (unsigned int)BTRC_SHIM_EVENT_MOUSE_BUTTON_UP;
	ev.x = (float)toX;
	ev.y = (float)toY;
	ev.down = 0;
	ok = emit(ctx, &ev, NULL) && ok;
	return ok;
}

static inline bool btrcShimEmitScrollEvents(
	BtrcShimInjectEmitFn emit,
	void* ctx,
	unsigned int windowId,
	double x,
	double y,
	double dx,
	double dy,
	bool momentum
) {
	if (emit == NULL || windowId == 0u) {
		return false;
	}
	BtrcShimEvent ev;
	memset(&ev, 0, sizeof(ev));
	ev.type = (unsigned int)BTRC_SHIM_EVENT_MOUSE_WHEEL;
	ev.window = windowId;
	ev.x = (float)x;
	ev.y = (float)y;
	ev.wheelX = (float)dx;
	ev.wheelY = (float)dy;
	ev.data1 = 1; /* precise touchpad points */
	ev.data2 = momentum ? 1 : 0;
	return emit(ctx, &ev, NULL);
}

static inline bool btrcShimEmitTwoFingerSwipeEvents(
	BtrcShimInjectEmitFn emit,
	void* ctx,
	unsigned int windowId,
	double x,
	double y,
	double dx,
	double dy,
	int steps,
	double nowSec
) {
	if (emit == NULL || windowId == 0u) {
		return false;
	}
	if (steps < 1) {
		steps = 1;
	}
	if (steps > 128) {
		steps = 128;
	}
	/* AppTouchGestureKind: APP_TOUCH_GESTURE_SWIPE = 1.
	 * AppGesturePhase: BEGAN = 1, CHANGED = 2, ENDED = 3. */
	BtrcShimEvent ev;
	memset(&ev, 0, sizeof(ev));
	ev.type = (unsigned int)BTRC_SHIM_EVENT_TOUCH_GESTURE;
	ev.window = windowId;
	ev.x = (float)x;
	ev.y = (float)y;
	ev.gestureKind = 1u;
	ev.gesturePhase = 1u;
	ev.gestureFingers = 2u;
	ev.gestureX = 0.0;
	ev.gestureY = 0.0;
	ev.gestureScale = 1.0;
	ev.gestureRotation = 0.0;
	ev.touchTime = nowSec;
	bool ok = emit(ctx, &ev, NULL);

	for (int i = 1; i <= steps; i++) {
		double t = (double)i / (double)steps;
		ev.gesturePhase = 2u;
		ev.gestureX = dx * t;
		ev.gestureY = dy * t;
		ev.touchTime = nowSec + (double)i * 0.008;
		ok = emit(ctx, &ev, NULL) && ok;
	}

	ev.gesturePhase = 3u;
	ev.gestureX = dx;
	ev.gestureY = dy;
	ev.touchTime = nowSec + (double)(steps + 1) * 0.008;
	ok = emit(ctx, &ev, NULL) && ok;
	return ok;
}

static inline bool btrcShimEmitPinchEvents(
	BtrcShimInjectEmitFn emit,
	void* ctx,
	unsigned int windowId,
	double x,
	double y,
	double magnification,
	int steps,
	double nowSec
) {
	if (emit == NULL || windowId == 0u) {
		return false;
	}
	if (steps < 1) {
		steps = 1;
	}
	if (steps > 128) {
		steps = 128;
	}
	/* AppTouchGestureKind: APP_TOUCH_GESTURE_PINCH = 2. */
	BtrcShimEvent ev;
	memset(&ev, 0, sizeof(ev));
	ev.type = (unsigned int)BTRC_SHIM_EVENT_TOUCH_GESTURE;
	ev.window = windowId;
	ev.x = (float)x;
	ev.y = (float)y;
	ev.gestureKind = 2u;
	ev.gesturePhase = 1u;
	ev.gestureFingers = 2u;
	ev.gestureScale = 1.0;
	ev.touchTime = nowSec;
	bool ok = emit(ctx, &ev, NULL);

	for (int i = 1; i <= steps; i++) {
		double t = (double)i / (double)steps;
		double scale = 1.0 + magnification * t;
		if (scale < 0.05) {
			scale = 0.05;
		}
		ev.gesturePhase = 2u;
		ev.gestureScale = scale;
		ev.touchTime = nowSec + (double)i * 0.008;
		ok = emit(ctx, &ev, NULL) && ok;
	}

	double finalScale = 1.0 + magnification;
	if (finalScale < 0.05) {
		finalScale = 0.05;
	}
	ev.gesturePhase = 3u;
	ev.gestureScale = finalScale;
	ev.touchTime = nowSec + (double)(steps + 1) * 0.008;
	ok = emit(ctx, &ev, NULL) && ok;
	return ok;
}

static inline bool btrcShimEmitKeyEvents(
	BtrcShimInjectEmitFn emit,
	void* ctx,
	unsigned int windowId,
	const char* keyName,
	const char* text,
	unsigned int modifiers
) {
	if (emit == NULL || windowId == 0u) {
		return false;
	}
	unsigned int key = 0u;
	unsigned int scancode = 0u;
	btrcShimMapDriverKeyName(keyName, text, &key, &scancode);

	BtrcShimEvent downEv;
	memset(&downEv, 0, sizeof(downEv));
	downEv.type = (unsigned int)BTRC_SHIM_EVENT_KEY_DOWN;
	downEv.window = windowId;
	downEv.key = key;
	downEv.scancode = scancode;
	downEv.modifiers = modifiers;
	downEv.down = 1;
	unsigned int physicalCode = 0u;
	if (btrcShimDriverPhysicalCode(btrcDriverKeyFor(keyName, text), BTRC_SHIM_DRIVER_PHYSICAL_SET, &physicalCode)) {
		downEv.physicalSet = BTRC_SHIM_DRIVER_PHYSICAL_SET;
		downEv.physicalCode = physicalCode;
	}
	bool ok = emit(ctx, &downEv, NULL);

	const char* emitText = (text != NULL && text[0] != '\0') ? text : NULL;
	if (emitText == NULL && keyName != NULL && keyName[0] != '\0' && keyName[1] == '\0' &&
	    (modifiers & ((unsigned int)BTRC_SHIM_MOD_CTRL | (unsigned int)BTRC_SHIM_MOD_ALT | (unsigned int)BTRC_SHIM_MOD_GUI)) == 0u) {
		emitText = keyName;
	}
	if (emitText != NULL) {
		BtrcShimEvent textEv;
		memset(&textEv, 0, sizeof(textEv));
		textEv.type = (unsigned int)BTRC_SHIM_EVENT_TEXT_INPUT;
		textEv.window = windowId;
		textEv.modifiers = modifiers;
		ok = emit(ctx, &textEv, emitText) && ok;
	}

	BtrcShimEvent upEv = downEv;
	upEv.type = (unsigned int)BTRC_SHIM_EVENT_KEY_UP;
	upEv.down = 0;
	ok = emit(ctx, &upEv, NULL) && ok;
	return ok;
}

#endif /* BTRC_SHIM_INJECT_UTIL_H */
