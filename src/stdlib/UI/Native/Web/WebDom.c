/* Browser DOM and WebGPU <canvas> implementation for Library.UI.Native.Web.
 *
 * Compiled under Emscripten (__EMSCRIPTEN__), this file bridges directly to
 * live browser DOM nodes, event listeners, clipboard, dialogs, Asyncify and
 * promise file/directory pickers, accessible menubars and context menus,
 * offscreen 2D <canvas> text rasterization, DOM + <canvas> capture compositing,
 * <dialog> modal sheets and WebGPU <canvas> elements via EM_JS / EM_ASYNC_JS.
 * Compiled natively as strict C11 for host tests, an in-memory registry,
 * deterministic bitmap text rasterizer, software compositor and picker mock
 * back the same API with zero browser or OS dependencies. */

#include "WebDom.h"

#include <ctype.h>
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifdef __EMSCRIPTEN__
#include <emscripten.h>
#include <emscripten/html5.h>
#define BTRC_WEB_KEEPALIVE EMSCRIPTEN_KEEPALIVE
#else
#define BTRC_WEB_KEEPALIVE
#endif

static void btrcWebDomEventQueued(void);

#define BTRC_WEB_DOM_MAX_ELEMENTS 4096
#define BTRC_WEB_DOM_MAX_CHILDREN 256
#define BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY 256
#define BTRC_WEB_DOM_TEXT_CAPACITY 1024
#define BTRC_WEB_DOM_SELECTOR_CAPACITY 64
#define BTRC_WEB_DOM_MAX_MENUS 64
#define BTRC_WEB_DOM_MAX_PICKERS 64
#define BTRC_WEB_DOM_MAX_CAPTURE_LAYERS 64
#define BTRC_WEB_DOM_MAX_RASTER_DIM 4096
#define BTRC_WEB_DOM_MODE_COUNT 3
#define BTRC_WEB_DOM_MODE_CHANGE_CAPACITY 32
/* The largest cursor image taken, in image pixels, and the largest cursor
 * drawn, in CSS pixels: Firefox and Chromium ignore a larger one. */
#define BTRC_WEB_DOM_MAX_CURSOR_PIXELS 256
#define BTRC_WEB_DOM_MAX_CURSOR_CSS 128.0

typedef struct BtrcWebDomNode {
	bool active;
	int kind;
	int parentId;
	int childCount;
	int children[BTRC_WEB_DOM_MAX_CHILDREN];
	double x;
	double y;
	double width;
	double height;
	double scrollWidth;
	double scrollHeight;
	double scrollX;
	double scrollY;
	double value;
	double minimum;
	double maximum;
	double step;
	double fontSize;
	bool bold;
	bool visible;
	bool enabled;
	bool selected;
	bool centered;
	bool wrapping;
	bool secondary;
	bool bordered;
	bool transparent;
	bool capture;
	bool webgpuReady;
	bool canvas2dFallback;
	bool hdr;
	bool displayFrameActive;
	int refreshRateMillihertz;
	uint64_t displayFrameSequence;
	bool hasSliderDefault;
	double sliderDefaultValue;
	int gridColumn;
	int gridRow;
	bool gridHidden;
	bool monospacedDigits;
	bool hasTextColor;
	bool hasPanelFill;
	bool hasProgressColor;
	bool hasSliderAccentColor;
	bool hasSliderTrackColor;
	bool isSheet;
	int sheetParentId;
	int appearance;
	bool scrollBarHorizontal;
	bool scrollBarVertical;
	bool scrollBarAutoHide;
	int cursorKind;
	bool pixelCursor;
	double pixelCursorWidth;
	double pixelCursorHeight;
	/* What the last mode event for this window said, per BtrcWebDomWindowMode. */
	bool modeReported[BTRC_WEB_DOM_MODE_COUNT];
	int buttonRole;
	int textAlignment;
	int textColor[4];
	int panelFill[4];
	double panelRadius;
	int borderColor[4];
	double borderWidth;
	int progressColor[4];
	int sliderAccentColor[4];
	int sliderTrackColor[4];
	int pixelWidth;
	int pixelHeight;
	unsigned char* imagePixels;
	size_t imagePixelBytes;
	int selectedIndex;
	int optionCount;
	char text[BTRC_WEB_DOM_TEXT_CAPACITY];
	char placeholder[BTRC_WEB_DOM_TEXT_CAPACITY];
	char tooltip[BTRC_WEB_DOM_TEXT_CAPACITY];
	char accessibilityLabel[BTRC_WEB_DOM_TEXT_CAPACITY];
	char selector[BTRC_WEB_DOM_SELECTOR_CAPACITY];
	char gridColumns[256];
	char gridRows[256];
	char symbolName[64];
	char symbolSvg[BTRC_WEB_DOM_TEXT_CAPACITY];
	char allowedOrigins[BTRC_WEB_DOM_TEXT_CAPACITY];
	int batchDepth;
} BtrcWebDomNode;

typedef struct BtrcWebDomEventRecord {
	int kind;
	int targetId;
	double x;
	double y;
	double deltaX;
	double deltaY;
	int button;
	int keyCode;
	int modifiers;
	double value;
	int intData;
	uint64_t timestampNs;
	uint64_t targetTimestampNs;
	uint64_t sequence;
	char text[BTRC_WEB_DOM_TEXT_CAPACITY];
} BtrcWebDomEventRecord;

typedef struct BtrcWebDomMenuItem {
	int parentRow;
	int kind;
	int actionId;
	bool enabled;
	bool checked;
	int modifiers;
	int keyCode;
	int standardAction;
	char title[256];
	char key[32];
	char shortcut[64];
} BtrcWebDomMenuItem;

typedef struct BtrcWebDomMenu {
	bool active;
	bool isBar;
	bool presented;
	int token;
	int anchorElementId;
	double anchorX;
	double anchorY;
	int itemCount;
	int itemCapacity;
	BtrcWebDomMenuItem* items;
} BtrcWebDomMenu;

typedef struct BtrcWebDomPickerSlot {
	bool active;
	bool isDirectory;
	bool cancelled;
	int state;
	int pathCount;
	int pathCapacity;
	char** paths;
	char error[BTRC_WEB_DOM_TEXT_CAPACITY];
} BtrcWebDomPickerSlot;

typedef struct BtrcWebDomCaptureLayer {
	int elementId;
	int width;
	int height;
	unsigned char* pixels;
} BtrcWebDomCaptureLayer;

typedef struct BtrcWebDomPickerMock {
	bool configured;
	int state;
	char packedPaths[4096];
	char errorMessage[BTRC_WEB_DOM_TEXT_CAPACITY];
	int lastMode;
	char lastTitle[BTRC_WEB_DOM_TEXT_CAPACITY];
	char lastInitialDir[BTRC_WEB_DOM_TEXT_CAPACITY];
	char lastDefaultName[BTRC_WEB_DOM_TEXT_CAPACITY];
	char lastFilters[BTRC_WEB_DOM_TEXT_CAPACITY];
	bool lastCanCreateDirs;
	char lastDownloadedPath[BTRC_WEB_DOM_TEXT_CAPACITY];
	int lastStandardEditAction;
	bool dialogConfigured;
	int confirmIndex;
	bool promptConfirmed;
	char promptText[BTRC_WEB_DOM_TEXT_CAPACITY];
	int lastConfirmButtonCount;
	char lastConfirmButtons[BTRC_WEB_DOM_TEXT_CAPACITY];
	char lastPromptDefault[BTRC_WEB_DOM_TEXT_CAPACITY];
} BtrcWebDomPickerMock;

typedef struct BtrcWebDomModeChange {
	int windowId;
	int mode;
	bool on;
	int reason;
} BtrcWebDomModeChange;

/* Window modes. The browser has one full-screen element, one pointer-lock
 * element and one keyboard lock for the document, so one window at most holds
 * each mode, and one request at most waits for the browser's answer. */
typedef struct BtrcWebDomModes {
	/* The window the browser says holds the mode, or 0. */
	int holder[BTRC_WEB_DOM_MODE_COUNT];
	/* The window whose request the browser has not answered, or 0; what it
	 * asked for last; and the number the request went out under. */
	int pendingWindow[BTRC_WEB_DOM_MODE_COUNT];
	bool pendingOn[BTRC_WEB_DOM_MODE_COUNT];
	int pendingSerial[BTRC_WEB_DOM_MODE_COUNT];
	int nextSerial;
	/* Changes not polled yet, oldest first. They do not go through the event
	 * ring, which drops events when it is full. */
	BtrcWebDomModeChange changes[BTRC_WEB_DOM_MODE_CHANGE_CAPACITY];
	int changeHead;
	int changeCount;
	/* Movement under the pointer lock since the last poll. */
	double motionX;
	double motionY;
	uint64_t motionTimestampNs;
	bool moved;
	/* Host builds: the modes the test's browser has. */
	int hostSupport;
} BtrcWebDomModes;

typedef struct BtrcWebDomState {
	bool initialized;
	bool quitRequested;
	int nextElementId;
	int nextMenuId;
	int nextPickerId;
	int focusedElementId;
	int activeMenuBarId;
	int activeContextMenuId;
	int modifiers;
	double viewportWidth;
	double viewportHeight;
	double devicePixelRatio;
	int inputModality;
	double safeAreaTop;
	double safeAreaBottom;
	double safeAreaLeft;
	double safeAreaRight;
	char documentTitle[BTRC_WEB_DOM_TEXT_CAPACITY];
	char clipboard[BTRC_WEB_DOM_TEXT_CAPACITY];
	bool clipboardHasText;
	BtrcWebDomNode nodes[BTRC_WEB_DOM_MAX_ELEMENTS];
	BtrcWebDomMenu menus[BTRC_WEB_DOM_MAX_MENUS];
	BtrcWebDomPickerSlot pickers[BTRC_WEB_DOM_MAX_PICKERS];
	BtrcWebDomCaptureLayer captureLayers[BTRC_WEB_DOM_MAX_CAPTURE_LAYERS];
	int captureLayerCount;
	BtrcWebDomPickerMock mock;
	BtrcWebDomEventRecord events[BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY];
	int eventHead;
	int eventCount;
	BtrcWebDomEventRecord lastEvent;
	int wakeCount;
	bool wakeTimerScheduled;
	double wakeTimerDelayMs;
	uint64_t wakeTimerDeadlineNs;
	BtrcWebDomModes modes;
} BtrcWebDomState;

static BtrcWebDomState gWebDomState;

static void btrcWebDomCopyString(char* dst, size_t capacity, const char* src) {
	if (capacity == 0) {
		return;
	}
	if (src == NULL) {
		dst[0] = '\0';
		return;
	}
	size_t length = strlen(src);
	if (length >= capacity) {
		length = capacity - 1;
	}
	memcpy(dst, src, length);
	dst[length] = '\0';
}

static char* btrcWebDomDupString(const char* src, size_t length) {
	char* copy = (char*)malloc(length + 1U);
	if (copy == NULL) {
		return NULL;
	}
	if (length > 0U && src != NULL) {
		memcpy(copy, src, length);
	}
	copy[length] = '\0';
	return copy;
}

static int btrcWebDomClampByte(int value) {
	if (value < 0) {
		return 0;
	}
	if (value > 255) {
		return 255;
	}
	return value;
}

static BtrcWebDomNode* btrcWebDomNodeLookup(int elementId) {
	if (elementId <= 0 || elementId >= BTRC_WEB_DOM_MAX_ELEMENTS) {
		return NULL;
	}
	if (!gWebDomState.nodes[elementId].active) {
		return NULL;
	}
	return &gWebDomState.nodes[elementId];
}

static BtrcWebDomMenu* btrcWebDomMenuLookup(int menuId) {
	if (menuId <= 0 || menuId >= BTRC_WEB_DOM_MAX_MENUS) {
		return NULL;
	}
	if (!gWebDomState.menus[menuId].active) {
		return NULL;
	}
	return &gWebDomState.menus[menuId];
}

static BtrcWebDomPickerSlot* btrcWebDomPickerLookup(int requestId) {
	if (requestId <= 0 || requestId >= BTRC_WEB_DOM_MAX_PICKERS) {
		return NULL;
	}
	if (!gWebDomState.pickers[requestId].active) {
		return NULL;
	}
	return &gWebDomState.pickers[requestId];
}

static void btrcWebDomPickerClearSlotPaths(BtrcWebDomPickerSlot* slot) {
	if (slot == NULL) {
		return;
	}
	for (int i = 0; i < slot->pathCount; i++) {
		free(slot->paths[i]);
	}
	free(slot->paths);
	slot->paths = NULL;
	slot->pathCount = 0;
	slot->pathCapacity = 0;
}

static bool btrcWebDomPickerAppendPathRange(BtrcWebDomPickerSlot* slot, const char* start, size_t length) {
	if (slot == NULL || start == NULL || length == 0U) {
		return false;
	}
	if (slot->pathCount >= slot->pathCapacity) {
		int nextCap = slot->pathCapacity > 0 ? slot->pathCapacity * 2 : 4;
		char** grown = (char**)realloc(slot->paths, (size_t)nextCap * sizeof(char*));
		if (grown == NULL) {
			return false;
		}
		slot->paths = grown;
		slot->pathCapacity = nextCap;
	}
	char* copy = btrcWebDomDupString(start, length);
	if (copy == NULL) {
		return false;
	}
	slot->paths[slot->pathCount++] = copy;
	return true;
}

static void btrcWebDomPickerPopulatePackedPaths(BtrcWebDomPickerSlot* slot, const char* packedPaths) {
	btrcWebDomPickerClearSlotPaths(slot);
	if (slot == NULL || packedPaths == NULL || packedPaths[0] == '\0') {
		return;
	}
	const char* cursor = packedPaths;
	while (*cursor != '\0') {
		const char* newline = strchr(cursor, '\n');
		size_t length = newline != NULL ? (size_t)(newline - cursor) : strlen(cursor);
		while (length > 0U && cursor[length - 1U] == '\r') {
			length--;
		}
		if (length > 0U) {
			(void)btrcWebDomPickerAppendPathRange(slot, cursor, length);
		}
		if (newline == NULL) {
			break;
		}
		cursor = newline + 1;
	}
}

static int btrcWebDomPickerAllocateSlot(bool isDirectory) {
	if (!gWebDomState.initialized) {
		btrcWebDomInit();
	}
	int id = 0;
	for (int probe = 0; probe < BTRC_WEB_DOM_MAX_PICKERS - 1; probe++) {
		int candidate = ((gWebDomState.nextPickerId - 1 + probe) % (BTRC_WEB_DOM_MAX_PICKERS - 1)) + 1;
		if (candidate <= 0) {
			candidate = 1;
		}
		if (!gWebDomState.pickers[candidate].active) {
			id = candidate;
			gWebDomState.nextPickerId = (candidate % (BTRC_WEB_DOM_MAX_PICKERS - 1)) + 1;
			break;
		}
	}
	if (id == 0) {
		return 0;
	}
	BtrcWebDomPickerSlot* slot = &gWebDomState.pickers[id];
	memset(slot, 0, sizeof(*slot));
	slot->active = true;
	slot->isDirectory = isDirectory;
	slot->state = BTRC_WEB_DOM_PICKER_PENDING;
	return id;
}

static bool btrcWebDomEqualsIgnoreCase(const char* a, const char* b) {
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

static int btrcWebDomKeyCodeFromName(const char* key) {
	if (key == NULL || key[0] == '\0') {
		return 0;
	}
	if (key[1] == '\0') {
		unsigned char ch = (unsigned char)key[0];
		if (ch >= 'a' && ch <= 'z') {
			return (int)('A' + (ch - 'a'));
		}
		if ((ch >= 'A' && ch <= 'Z') || (ch >= '0' && ch <= '9')) {
			return (int)ch;
		}
		if (ch == '-') return 189;
		if (ch == '=') return 187;
		if (ch == '[') return 219;
		if (ch == ']') return 221;
		if (ch == '\\') return 220;
		if (ch == ',') return 188;
		if (ch == '.') return 190;
		if (ch == '/') return 191;
		return 0;
	}
	if (btrcWebDomEqualsIgnoreCase(key, "Escape") || btrcWebDomEqualsIgnoreCase(key, "Esc")) return 27;
	if (btrcWebDomEqualsIgnoreCase(key, "Enter") || btrcWebDomEqualsIgnoreCase(key, "Return")) return 13;
	if (btrcWebDomEqualsIgnoreCase(key, "Space")) return 32;
	if (btrcWebDomEqualsIgnoreCase(key, "Left") || btrcWebDomEqualsIgnoreCase(key, "ArrowLeft")) return 37;
	if (btrcWebDomEqualsIgnoreCase(key, "Up") || btrcWebDomEqualsIgnoreCase(key, "ArrowUp")) return 38;
	if (btrcWebDomEqualsIgnoreCase(key, "Right") || btrcWebDomEqualsIgnoreCase(key, "ArrowRight")) return 39;
	if (btrcWebDomEqualsIgnoreCase(key, "Down") || btrcWebDomEqualsIgnoreCase(key, "ArrowDown")) return 40;
	if (btrcWebDomEqualsIgnoreCase(key, "Tab")) return 9;
	if (btrcWebDomEqualsIgnoreCase(key, "Backspace")) return 8;
	if (btrcWebDomEqualsIgnoreCase(key, "Delete")) return 46;
	if (btrcWebDomEqualsIgnoreCase(key, "Home")) return 36;
	if (btrcWebDomEqualsIgnoreCase(key, "End")) return 35;
	if (btrcWebDomEqualsIgnoreCase(key, "PageUp")) return 33;
	if (btrcWebDomEqualsIgnoreCase(key, "PageDown")) return 34;
	if (btrcWebDomEqualsIgnoreCase(key, "Backslash")) return 220;
	return 0;
}

static bool btrcWebDomMenuRowEffectivelyEnabled(const BtrcWebDomMenu* menu, int rowIndex) {
	if (menu == NULL || rowIndex < 0 || rowIndex >= menu->itemCount) {
		return false;
	}
	int current = rowIndex;
	int guard = 0;
	while (current >= 0 && current < menu->itemCount && guard < 16) {
		const BtrcWebDomMenuItem* item = &menu->items[current];
		if (!item->enabled) {
			return false;
		}
		if (item->parentRow <= 0) {
			return true;
		}
		current = item->parentRow - 1;
		guard++;
	}
	return false;
}

static const char* btrcWebDomCursorCss(int cursorKind) {
	switch (cursorKind) {
	case BTRC_WEB_DOM_CURSOR_TEXT:
		return "text";
	case BTRC_WEB_DOM_CURSOR_POINTER:
		return "pointer";
	case BTRC_WEB_DOM_CURSOR_CROSSHAIR:
		return "crosshair";
	case BTRC_WEB_DOM_CURSOR_RESIZE_EW:
		return "ew-resize";
	case BTRC_WEB_DOM_CURSOR_RESIZE_NS:
		return "ns-resize";
	case BTRC_WEB_DOM_CURSOR_OPEN_HAND:
		return "grab";
	case BTRC_WEB_DOM_CURSOR_CLOSED_HAND:
		return "grabbing";
	case BTRC_WEB_DOM_CURSOR_RESIZE_NWSE:
		return "nwse-resize";
	case BTRC_WEB_DOM_CURSOR_RESIZE_NESW:
		return "nesw-resize";
	case BTRC_WEB_DOM_CURSOR_COPY:
		return "copy";
	case BTRC_WEB_DOM_CURSOR_MOVE:
		return "move";
	case BTRC_WEB_DOM_CURSOR_NOT_ALLOWED:
		return "not-allowed";
	case BTRC_WEB_DOM_CURSOR_NONE:
		return "none";
	default:
		return "default";
	}
}

#ifdef __EMSCRIPTEN__

/* Shared scratch buffer for JS->C UTF-8 transfers without requiring exported malloc/stackAlloc. */
static char gWebDomJsScratch[16384];
static char gWebDomJsScratchErr[1024];

BTRC_WEB_KEEPALIVE char* btrcWebDomJsScratchPtr(void) { return gWebDomJsScratch; }
BTRC_WEB_KEEPALIVE int btrcWebDomJsScratchCap(void) { return (int)sizeof(gWebDomJsScratch); }
BTRC_WEB_KEEPALIVE char* btrcWebDomJsScratchErrPtr(void) { return gWebDomJsScratchErr; }
BTRC_WEB_KEEPALIVE int btrcWebDomJsScratchErrCap(void) { return (int)sizeof(gWebDomJsScratchErr); }

BTRC_WEB_KEEPALIVE void btrcWebDomNotifyResize(double width, double height, double dpr) {
	gWebDomState.viewportWidth = width > 0.0 ? width : 1.0;
	gWebDomState.viewportHeight = height > 0.0 ? height : 1.0;
	gWebDomState.devicePixelRatio = dpr > 0.0 ? dpr : 1.0;
	(void)btrcWebDomPushEvent(
		BTRC_WEB_DOM_EVENT_RESIZE,
		0,
		gWebDomState.viewportWidth,
		gWebDomState.viewportHeight,
		gWebDomState.devicePixelRatio,
		0.0,
		0,
		0,
		gWebDomState.modifiers,
		0.0,
		0,
		""
	);
}

BTRC_WEB_KEEPALIVE void btrcWebDomPushEventFromJs(
	int kind,
	int targetId,
	double x,
	double y,
	double deltaX,
	double deltaY,
	int button,
	int keyCode,
	int modifiers,
	double value,
	int intData,
	int useScratchText
) {
	const char* text = useScratchText ? gWebDomJsScratch : "";
	(void)btrcWebDomPushEvent(kind, targetId, x, y, deltaX, deltaY, button, keyCode, modifiers, value, intData, text);
}

BTRC_WEB_KEEPALIVE int btrcWebDomHandleKeyDown(int keyCode, int modifiers) {
	gWebDomState.modifiers = modifiers;
	if (btrcWebDomMenuTriggerShortcut(keyCode, modifiers)) {
		return 1;
	}
	(void)btrcWebDomPushEvent(
		BTRC_WEB_DOM_EVENT_KEY_DOWN,
		0,
		0.0,
		0.0,
		0.0,
		0.0,
		0,
		keyCode,
		modifiers,
		0.0,
		0,
		""
	);
	return 0;
}

BTRC_WEB_KEEPALIVE void btrcWebDomPickerFinishFromJs(int requestId, int isDirectory, int asyncEvent, int state) {
	BtrcWebDomPickerSlot* slot = btrcWebDomPickerLookup(requestId);
	if (slot == NULL || slot->cancelled) {
		return;
	}
	slot->state = state;
	btrcWebDomCopyString(slot->error, sizeof(slot->error), gWebDomJsScratchErr);
	if (state == BTRC_WEB_DOM_PICKER_SELECTED) {
		btrcWebDomPickerPopulatePackedPaths(slot, gWebDomJsScratch);
	} else {
		btrcWebDomPickerClearSlotPaths(slot);
	}
	if (asyncEvent) {
		int eventKind = isDirectory ? BTRC_WEB_DOM_EVENT_DIRECTORY_PICKER_DONE : BTRC_WEB_DOM_EVENT_FILE_PICKER_DONE;
		(void)btrcWebDomPushEvent(eventKind, requestId, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, state, "");
	}
}

BTRC_WEB_KEEPALIVE void btrcWebDomMenuActivatedFromJs(int menuId, int rowIndex) {
	BtrcWebDomMenu* menu = btrcWebDomMenuLookup(menuId);
	if (menu == NULL || rowIndex < 0 || rowIndex >= menu->itemCount) {
		return;
	}
	if (!btrcWebDomMenuRowEffectivelyEnabled(menu, rowIndex)) {
		return;
	}
	const BtrcWebDomMenuItem* item = &menu->items[rowIndex];
	if (item->kind == BTRC_WEB_DOM_MENU_ITEM_STANDARD_EDIT) {
		(void)btrcWebDomPerformStandardEdit(item->standardAction);
		return;
	}
	if (item->kind == BTRC_WEB_DOM_MENU_ITEM_ACTION && item->actionId > 0) {
		(void)btrcWebDomPushEvent(
			BTRC_WEB_DOM_EVENT_MENU_CHOSEN,
			menu->token,
			0.0,
			0.0,
			0.0,
			0.0,
			0,
			0,
			0,
			0.0,
			item->actionId,
			""
		);
	}
}

BTRC_WEB_KEEPALIVE void btrcWebDomMenuDismissedFromJs(int menuId) {
	BtrcWebDomMenu* menu = btrcWebDomMenuLookup(menuId);
	if (menu == NULL) {
		return;
	}
	if (gWebDomState.activeContextMenuId == menuId) {
		gWebDomState.activeContextMenuId = 0;
		menu->presented = false;
	}
	(void)btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_MENU_DISMISSED, menu->token, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, "");
}

BTRC_WEB_KEEPALIVE void btrcWebDomDisplayFrameFromJs(
	int windowId,
	double timestampMs,
	double targetTimestampMs,
	int refreshRateMillihertz,
	double displayScale
) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	if (node == NULL || !node->displayFrameActive) {
		return;
	}
	uint64_t tsNs = timestampMs > 0.0 ? (uint64_t)(timestampMs * 1000000.0) : btrcWebDomMonotonicNowNs();
	uint64_t targetNs = targetTimestampMs > timestampMs
		? (uint64_t)(targetTimestampMs * 1000000.0)
		: (tsNs + 16666667ULL);
	int mhz = refreshRateMillihertz > 0 ? refreshRateMillihertz : 60000;
	double scale = displayScale > 0.0 ? displayScale : btrcWebDomDevicePixelRatio();
	node->refreshRateMillihertz = mhz;
	node->displayFrameSequence++;
	(void)btrcWebDomPushDisplayFrame(windowId, tsNs, targetNs, mhz, scale, node->displayFrameSequence);
}

EM_JS(void, btrcJsInstallStyles, (void), {
	if (typeof document === "undefined" || document.getElementById("btrc-web-dom-styles")) {
		return;
	}
	var st = document.createElement("style");
	st.id = "btrc-web-dom-styles";
	st.textContent =
		"[data-btrc-theme=\"light\"]{color-scheme:light;--btrc-bg:#f5f5f7;--btrc-fg:#1d1d1f;--btrc-surface:#ffffff;--btrc-border:#d2d2d7;--btrc-accent:#0a84ff;}" +
		"[data-btrc-theme=\"dark\"]{color-scheme:dark;--btrc-bg:#1c1c1e;--btrc-fg:#f5f5f7;--btrc-surface:#2c2c2e;--btrc-border:#48484a;--btrc-accent:#0a84ff;}" +
		"[data-btrc-theme=\"system\"]{color-scheme:light dark;--btrc-bg:#f5f5f7;--btrc-fg:#1d1d1f;--btrc-surface:#ffffff;--btrc-border:#d2d2d7;--btrc-accent:#0a84ff;}" +
		"@media (prefers-color-scheme:dark){[data-btrc-theme=\"system\"]{--btrc-bg:#1c1c1e;--btrc-fg:#f5f5f7;--btrc-surface:#2c2c2e;--btrc-border:#48484a;}}" +
		".btrc-menubar{position:fixed;top:0;left:0;right:0;height:28px;display:flex;align-items:center;gap:2px;padding:0 8px;background:var(--btrc-surface,#f0f0f2);color:var(--btrc-fg,#1d1d1f);border-bottom:1px solid var(--btrc-border,#d2d2d7);font:13px system-ui,-apple-system,sans-serif;z-index:9000;user-select:none;}" +
		".btrc-menubar-btn{position:relative;padding:3px 10px;border-radius:4px;cursor:default;}" +
		".btrc-menubar-btn:hover,.btrc-menubar-btn[aria-expanded=\"true\"]{background:var(--btrc-accent,#0a84ff);color:#fff;}" +
		".btrc-menu-popup,.btrc-context-menu{position:fixed;min-width:180px;padding:4px 0;background:var(--btrc-surface,#fff);color:var(--btrc-fg,#1d1d1f);border:1px solid var(--btrc-border,#c8c8cc);border-radius:6px;box-shadow:0 8px 24px rgba(0,0,0,0.22);font:13px system-ui,-apple-system,sans-serif;z-index:10000;user-select:none;}" +
		".btrc-menu-item{display:flex;align-items:center;justify-content:space-between;gap:14px;padding:5px 12px;cursor:default;position:relative;white-space:nowrap;}" +
		".btrc-menu-item:hover:not([aria-disabled=\"true\"]){background:var(--btrc-accent,#0a84ff);color:#fff;}" +
		".btrc-menu-item[aria-disabled=\"true\"]{opacity:0.42;pointer-events:none;}" +
		".btrc-menu-check{display:inline-block;width:14px;text-align:center;}" +
		".btrc-menu-shortcut{margin-left:auto;opacity:0.72;font-size:12px;}" +
		".btrc-menu-sep{height:1px;margin:4px 8px;background:var(--btrc-border,#d2d2d7);}" +
		"dialog.btrc-sheet{padding:0;border:none;border-radius:10px;background:var(--btrc-surface,#fff);color:var(--btrc-fg,#1d1d1f);box-shadow:0 16px 40px rgba(0,0,0,0.35);overflow:hidden;}" +
		"dialog.btrc-sheet::backdrop{background:rgba(0,0,0,0.45);backdrop-filter:blur(2px);}" +
		".btrc-borderless{border:none!important;background:transparent!important;outline:none!important;box-shadow:none!important;}" +
		".btrc-progress{accent-color:var(--btrc-spinner-color,var(--btrc-accent,#0a84ff));}" +
		".btrc-slider{appearance:none;-webkit-appearance:none;height:6px;border-radius:999px;background:var(--btrc-slider-bg,var(--btrc-border,#d2d2d7));}";
	(document.head || document.documentElement).appendChild(st);
});

EM_JS(void, btrcJsDomInitState, (void), {
	if (typeof window === "undefined" || typeof document === "undefined" || window.__btrcWebDom) return;
	var te = (typeof TextEncoder !== "undefined") ? new TextEncoder() : null;
	var w = {
		nodes: Object.create(null),
		dialogs: Object.create(null),
		menus: Object.create(null),
		saveHandles: Object.create(null),
		captureLayers: Object.create(null),
		displayLinks: Object.create(null),
		iframeOrigins: Object.create(null),
		menuBarEl: null,
		menuBarId: 0,
		openTopMenu: null,
		contextMenuEl: null,
		contextMenuId: 0,
		clipboard: "",
		modifiers: 0,
		uploadSeq: 0,
		downloadSeq: 0,
		wakeTimerId: 0,
		wakeDeadlineMs: 0,
		liveResizing: false,
		liveResizeTimerId: 0,
		batchDepthByWindow: Object.create(null),
		writeScratch: function(str, isErr) {
			if (typeof Module === "undefined") return 0;
			var ptr = isErr ? Module._btrcWebDomJsScratchErrPtr() : Module._btrcWebDomJsScratchPtr();
			var cap = isErr ? Module._btrcWebDomJsScratchErrCap() : Module._btrcWebDomJsScratchCap();
			var s = String(str || "");
			if (te && typeof HEAPU8 !== "undefined") {
				var encoded = te.encode(s);
				var n = Math.min(encoded.length, cap - 1);
				HEAPU8.set(encoded.subarray(0, n), ptr);
				HEAPU8[ptr + n] = 0;
				return n;
			}
			var len = Math.min(s.length, cap - 1);
			for (var i = 0; i < len; i++) HEAPU8[ptr + i] = s.charCodeAt(i) & 0x7f;
			HEAPU8[ptr + len] = 0;
			return len;
		},
		pushEvent: function(kind, id, x, y, dx, dy, btn, key, mods, val, iData, text) {
			if (typeof Module === "undefined" || !Module._btrcWebDomPushEventFromJs) return;
			var useText = 0;
			if (text !== undefined && text !== null && text !== "") {
				w.writeScratch(text, false);
				useText = 1;
			}
			Module._btrcWebDomPushEventFromJs(kind, id, x || 0, y || 0, dx || 0, dy || 0, btn || 0, key || 0, mods || 0, val || 0, iData || 0, useText);
		},
		updateSliderTrack: function(el) {
			var accent = el.dataset.btrcSliderAccent || "";
			var track = el.dataset.btrcSliderTrack || "";
			if (!accent && !track) {
				el.style.removeProperty("--btrc-slider-bg");
				return;
			}
			var mn = parseFloat(el.min || "0");
			var mx = parseFloat(el.max || "100");
			var vl = parseFloat(el.value || "0");
			var pct = (mx > mn) ? Math.max(0, Math.min(100, ((vl - mn) / (mx - mn)) * 100)) : 0;
			var a = accent || "#0a84ff";
			var t = track || "#d2d2d7";
			el.style.setProperty("--btrc-slider-bg", "linear-gradient(to right," + a + " 0%," + a + " " + pct + "%," + t + " " + pct + "%," + t + " 100%)");
		}
	};
	window.__btrcWebDom = w;
});

EM_JS(void, btrcJsDomInitListeners, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.listenersReady) return;
	w.listenersReady = true;
	w.keyCodeFromEvent = function(ev) {
		var k = ev.key || "";
		if (k.length === 1) {
			var c = k.toUpperCase().charCodeAt(0);
			if ((c >= 65 && c <= 90) || (c >= 48 && c <= 57)) return c;
			if (k === "-") return 189;
			if (k === "=") return 187;
			if (k === "[") return 219;
			if (k === "]") return 221;
			/* No backslash literal here: emcc drops one level of escaping from EM_JS bodies. */
			if (c === 92) return 220;
			if (k === ",") return 188;
			if (k === ".") return 190;
			if (k === "/") return 191;
			if (k === " ") return 32;
		}
		if (k === "Escape") return 27;
		if (k === "Enter") return 13;
		if (k === "Tab") return 9;
		if (k === "Backspace") return 8;
		if (k === "Delete") return 46;
		if (k === "ArrowLeft") return 37;
		if (k === "ArrowUp") return 38;
		if (k === "ArrowRight") return 39;
		if (k === "ArrowDown") return 40;
		if (k === "Home") return 36;
		if (k === "End") return 35;
		if (k === "PageUp") return 33;
		if (k === "PageDown") return 34;
		return ev.keyCode | 0;
	};
	window.addEventListener("resize", function() {
		if (!w.liveResizing) {
			w.liveResizing = true;
			w.pushEvent(33, 0, window.innerWidth || 0, window.innerHeight || 0, 0, 0, 0, 0, w.modifiers || 0, 0, 0, "");
		}
		if (w.liveResizeTimerId) {
			window.clearTimeout(w.liveResizeTimerId);
		}
		w.liveResizeTimerId = window.setTimeout(function() {
			w.liveResizeTimerId = 0;
			if (w.liveResizing) {
				w.liveResizing = false;
				w.pushEvent(34, 0, window.innerWidth || 0, window.innerHeight || 0, 0, 0, 0, 0, w.modifiers || 0, 0, 0, "");
			}
		}, 120);
		if (typeof Module !== "undefined" && Module._btrcWebDomNotifyResize) {
			Module._btrcWebDomNotifyResize(window.innerWidth || 0, window.innerHeight || 0, window.devicePixelRatio || 1.0);
		}
	});
	window.addEventListener("keydown", function(ev) {
		var mods = (ev.shiftKey ? 1 : 0) | (ev.ctrlKey ? 2 : 0) | (ev.altKey ? 4 : 0) | (ev.metaKey ? 8 : 0);
		w.modifiers = mods;
		if (ev.key === "Escape" && w.closeAllPopups) w.closeAllPopups(true);
		if (typeof Module !== "undefined" && Module._btrcWebDomHandleKeyDown) {
			if (Module._btrcWebDomHandleKeyDown(w.keyCodeFromEvent(ev), mods)) ev.preventDefault();
		}
	});
	window.addEventListener("keyup", function(ev) {
		var mods = (ev.shiftKey ? 1 : 0) | (ev.ctrlKey ? 2 : 0) | (ev.altKey ? 4 : 0) | (ev.metaKey ? 8 : 0);
		w.modifiers = mods;
		w.pushEvent(11, 0, 0, 0, 0, 0, 0, w.keyCodeFromEvent(ev), mods, 0, 0, "");
	});
	window.addEventListener("mousedown", function(ev) {
		var t = ev.target;
		if (t && t.closest && (t.closest(".btrc-menubar") || t.closest(".btrc-menu-popup") || t.closest(".btrc-context-menu"))) return;
		if (w.closeAllPopups) w.closeAllPopups(true);
	});
	window.addEventListener("message", function(ev) {
		for (var id in w.nodes) {
			var el = w.nodes[id];
			if (el && el.tagName === "IFRAME" && el.contentWindow === ev.source) {
				var allow = w.iframeOrigins[id] || [];
				var ok = (ev.origin === "null" || ev.origin === "");
				if (!ok && ev.origin) {
					var norm = String(ev.origin).toLowerCase();
					for (var ai = 0; ai < allow.length; ai++) {
						if (allow[ai] === norm) { ok = true; break; }
					}
				}
				if (!ok) break;
				var payload = typeof ev.data === "string" ? ev.data : JSON.stringify(ev.data);
				w.pushEvent(20, parseInt(id, 10), 0, 0, 0, 0, 0, 0, 0, 0, 0, payload);
				break;
			}
		}
	});
});

EM_JS(void, btrcJsInstallPickerFsHelpers, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.pickerFsReady) return;
	w.pickerFsReady = true;
	w.parseFilters = function(encoded) {
		var types = [];
		var exts = [];
		if (!encoded) return { types: types, accept: "" };
		var lines = encoded.split("\n");
		for (var i = 0; i < lines.length; i++) {
			var line = lines[i];
			if (!line) continue;
			var tab = line.indexOf("\t");
			var desc = tab >= 0 ? line.slice(0, tab) : "Files";
			var list = (tab >= 0 ? line.slice(tab + 1) : line).split(",");
			var dotted = [];
			for (var j = 0; j < list.length; j++) {
				var ext = list[j].trim();
				if (ext) {
					var d = ext.charAt(0) === "." ? ext : ("." + ext);
					dotted.push(d);
					exts.push(d);
				}
			}
			if (dotted.length > 0) types.push({ description: desc, accept: { "application/octet-stream": dotted } });
		}
		return { types: types, accept: exts.join(",") };
	};
	w.cleanSeg = function(name) {
		var s = String(name || "file").split("/").join("_").split(String.fromCharCode(92)).join("_"); while (s.length > 0 && s.charAt(0) === ".") s = s.slice(1); return s || "file";
	};
	w.ensureDir = function(dir) {
		if (typeof FS === "undefined") return;
		if (typeof FS.mkdirTree === "function") { FS.mkdirTree(dir); return; }
		var parts = dir.split("/"), cur = "";
		for (var i = 0; i < parts.length; i++) {
			if (!parts[i]) continue;
			cur += "/" + parts[i];
			try { FS.mkdir(cur); } catch (e) {}
		}
	};
	w.writeMemfs = function(fullPath, bytes) {
		if (typeof FS === "undefined") return;
		var slash = fullPath.lastIndexOf("/");
		if (slash > 0) w.ensureDir(fullPath.slice(0, slash));
		FS.writeFile(fullPath, bytes);
	};
	w.pickInputFallback = function(opts) {
		return new Promise(function(resolve) {
			if (typeof document === "undefined" || !document.body) {
				resolve({ state: 4, paths: [], error: "Browser document is unavailable" });
				return;
			}
			var inp = document.createElement("input");
			inp.type = "file";
			inp.style.display = "none";
			if (opts.multiple) inp.multiple = true;
			if (opts.directory) { inp.webkitdirectory = true; inp.multiple = true; }
			if (opts.accept) inp.accept = opts.accept;
			var done = false;
			function finish(files) {
				if (done) return;
				done = true;
				if (inp.parentNode) inp.parentNode.removeChild(inp);
				if (!files || files.length === 0) { resolve({ state: 2, paths: [], error: "" }); return; }
				var seq = ++w.uploadSeq, base = "/tmp/btrc-uploads/" + seq;
				w.ensureDir(base);
				var jobs = [], outPaths = [], rootDir = "";
				for (var i = 0; i < files.length; i++) {
					(function(file) {
						jobs.push(file.arrayBuffer().then(function(buf) {
							var rel = (opts.directory && file.webkitRelativePath) ? file.webkitRelativePath : w.cleanSeg(file.name);
							while (rel.charAt(0) === "/") rel = rel.slice(1); rel = rel.split("../").join("");
							if (opts.directory && !rootDir) {
								var s = rel.indexOf("/");
								rootDir = base + "/" + (s > 0 ? rel.slice(0, s) : "folder");
							}
							var full = base + "/" + rel;
							w.writeMemfs(full, new Uint8Array(buf));
							if (!opts.directory) outPaths.push(full);
						}));
					})(files[i]);
				}
				Promise.all(jobs).then(function() {
					if (opts.directory) { w.ensureDir(rootDir || base); resolve({ state: 1, paths: [rootDir || base], error: "" }); }
					else resolve({ state: 1, paths: outPaths, error: "" });
				}).catch(function(err) { resolve({ state: 3, paths: [], error: String(err && err.message || err) }); });
			}
			inp.addEventListener("change", function() { finish(inp.files); });
			inp.addEventListener("cancel", function() { finish(null); });
			document.body.appendChild(inp);
			inp.click();
		});
	};
});

EM_JS(void, btrcJsInstallPickerFileApis, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.pickFiles) return;
	async function walkDir(handle, targetDir, depth) {
		if (depth > 16) return;
		w.ensureDir(targetDir);
		for await (var entry of handle.values()) {
			var childPath = targetDir + "/" + w.cleanSeg(entry.name);
			if (entry.kind === "directory") await walkDir(entry, childPath, depth + 1);
			else if (entry.kind === "file") {
				var file = await entry.getFile();
				w.writeMemfs(childPath, new Uint8Array(await file.arrayBuffer()));
			}
		}
	}
	w.pickDirectory = async function() {
		try {
			if (typeof window.showDirectoryPicker === "function") {
				var handle = await window.showDirectoryPicker();
				var rootDir = "/tmp/btrc-uploads/" + (++w.uploadSeq) + "/" + w.cleanSeg(handle.name || "folder");
				await walkDir(handle, rootDir, 0);
				return { state: 1, paths: [rootDir], error: "" };
			}
			return await w.pickInputFallback({ directory: true, multiple: true, accept: "" });
		} catch (err) {
			if (err && err.name === "AbortError") return { state: 2, paths: [], error: "" };
			return { state: 3, paths: [], error: String(err && err.message || err) };
		}
	};
	w.pickFiles = async function(mode, defaultName, filtersEncoded) {
		if (mode === 3 || mode === 4) return await w.pickDirectory();
		var parsed = w.parseFilters(filtersEncoded);
		try {
			if (mode === 6) {
				var base = "/tmp/btrc-downloads/" + (++w.downloadSeq);
				w.ensureDir(base);
				if (typeof window.showSaveFilePicker === "function") {
					var opts = { suggestedName: defaultName || undefined };
					if (parsed.types.length > 0) opts.types = parsed.types;
					var handle = await window.showSaveFilePicker(opts);
					var spath = base + "/" + w.cleanSeg(handle.name || defaultName || "download.bin");
					w.saveHandles[spath] = { handle: handle, flushed: false };
					return { state: 1, paths: [spath], error: "" };
				}
				var fpath = base + "/" + w.cleanSeg(defaultName || "download.bin");
				w.saveHandles[fpath] = { handle: null, flushed: false };
				return { state: 1, paths: [fpath], error: "" };
			}
			var multiple = (mode === 2 || mode === 5);
			if (typeof window.showOpenFilePicker === "function") {
				var openOpts = { multiple: multiple };
				if (parsed.types.length > 0) openOpts.types = parsed.types;
				var handles = await window.showOpenFilePicker(openOpts);
				var ubase = "/tmp/btrc-uploads/" + (++w.uploadSeq);
				w.ensureDir(ubase);
				var paths = [];
				for (var i = 0; i < handles.length; i++) {
					var f = await handles[i].getFile();
					var full = ubase + "/" + w.cleanSeg(f.name);
					w.writeMemfs(full, new Uint8Array(await f.arrayBuffer()));
					paths.push(full);
				}
				return { state: 1, paths: paths, error: "" };
			}
			return await w.pickInputFallback({ directory: false, multiple: multiple, accept: parsed.accept });
		} catch (err) {
			if (err && err.name === "AbortError") return { state: 2, paths: [], error: "" };
			return { state: 3, paths: [], error: String(err && err.message || err) };
		}
	};
});

EM_JS(void, btrcJsInstallPickerDownloadHelper, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.flushDownload) return;
	w.flushDownload = function(path) {
		if (typeof FS === "undefined" || !path) return false;
		var bytes;
		try { bytes = FS.readFile(path); } catch (e) { return false; }
		var rec = w.saveHandles[path];
		if (rec) rec.flushed = true;
		var handle = rec ? rec.handle : null;
		if (handle && typeof handle.createWritable === "function") {
			handle.createWritable().then(function(wr) {
				return wr.write(bytes).then(function() { return wr.close(); });
			}).catch(function() {});
			return true;
		}
		if (typeof document === "undefined" || typeof Blob === "undefined" || typeof URL === "undefined") return false;
		var slash = path.lastIndexOf("/");
		var name = slash >= 0 ? path.slice(slash + 1) : path;
		var blob = new Blob([bytes], { type: "application/octet-stream" });
		var url = URL.createObjectURL(blob);
		var a = document.createElement("a");
		a.href = url;
		a.download = name || "download.bin";
		a.style.display = "none";
		document.body.appendChild(a);
		a.click();
		setTimeout(function() {
			if (a.parentNode) a.parentNode.removeChild(a);
			URL.revokeObjectURL(url);
		}, 100);
		return true;
	};
	if (typeof FS !== "undefined" && FS.trackingDelegate) {
		var prevClose = FS.trackingDelegate.onCloseFile;
		FS.trackingDelegate.onCloseFile = function(path) {
			if (prevClose) prevClose(path);
			var rec = path && w.saveHandles[path];
			if (rec && !rec.flushed) w.flushDownload(path);
		};
	}
});

EM_JS(void, btrcJsInstallMenuPopupBuilder, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.buildMenuPopup) return;
	w.clampPopup = function(el, x, y) {
		el.style.left = Math.max(0, x) + "px";
		el.style.top = Math.max(0, y) + "px";
		var rect = el.getBoundingClientRect();
		var maxX = Math.max(0, (window.innerWidth || 1280) - rect.width - 4);
		var maxY = Math.max(0, (window.innerHeight || 720) - rect.height - 4);
		el.style.left = Math.max(0, Math.min(x, maxX)) + "px";
		el.style.top = Math.max(0, Math.min(y, maxY)) + "px";
	};
	w.closeAllPopups = function(notifyContext) {
		var popups = document.querySelectorAll(".btrc-menu-popup");
		for (var i = 0; i < popups.length; i++) {
			if (popups[i].parentNode) popups[i].parentNode.removeChild(popups[i]);
		}
		if (w.openTopMenu) {
			w.openTopMenu.setAttribute("aria-expanded", "false");
			w.openTopMenu = null;
		}
		if (w.contextMenuEl) {
			if (w.contextMenuEl.parentNode) w.contextMenuEl.parentNode.removeChild(w.contextMenuEl);
			w.contextMenuEl = null;
			var cid = w.contextMenuId;
			w.contextMenuId = 0;
			if (notifyContext && cid > 0 && typeof Module !== "undefined" && Module._btrcWebDomMenuDismissedFromJs) {
				Module._btrcWebDomMenuDismissedFromJs(cid);
			}
		}
	};
	w.buildMenuPopup = function(menuId, items, parentRow, isContext) {
		var box = document.createElement("div");
		box.setAttribute("role", "menu");
		box.className = isContext ? "btrc-context-menu" : "btrc-menu-popup";
		var childPopup = null;
		function closeChild() {
			if (childPopup && childPopup.parentNode) childPopup.parentNode.removeChild(childPopup);
			childPopup = null;
		}
		for (var i = 0; i < items.length; i++) {
			var it = items[i];
			if (it.parentRow !== parentRow) continue;
			if (it.kind === 1) {
				var sep = document.createElement("div");
				sep.setAttribute("role", "separator");
				sep.className = "btrc-menu-sep";
				box.appendChild(sep);
				continue;
			}
			(function(item, rowIndex) {
				var row = document.createElement("div");
				row.setAttribute("role", item.checked ? "menuitemcheckbox" : "menuitem");
				row.className = "btrc-menu-item";
				if (!item.enabled) row.setAttribute("aria-disabled", "true");
				if (item.checked) row.setAttribute("aria-checked", "true");
				var chk = document.createElement("span");
				chk.className = "btrc-menu-check";
				chk.textContent = item.checked ? String.fromCharCode(0x2713) : "";
				var lbl = document.createElement("span");
				lbl.textContent = item.title;
				row.appendChild(chk);
				row.appendChild(lbl);
				if (item.kind === 2) {
					var arr = document.createElement("span");
					arr.className = "btrc-menu-shortcut";
					arr.textContent = String.fromCharCode(0x25B8);
					row.appendChild(arr);
					row.addEventListener("mouseenter", function() {
						closeChild();
						if (!item.enabled) return;
						childPopup = w.buildMenuPopup(menuId, items, rowIndex + 1, false);
						document.body.appendChild(childPopup);
						var r = row.getBoundingClientRect();
						w.clampPopup(childPopup, r.right - 2, r.top);
					});
				} else {
					if (item.shortcut) {
						var sc = document.createElement("span");
						sc.className = "btrc-menu-shortcut";
						sc.textContent = item.shortcut;
						row.appendChild(sc);
					}
					row.addEventListener("mouseenter", closeChild);
					row.addEventListener("click", function(ev) {
						ev.stopPropagation();
						if (!item.enabled) return;
						w.closeAllPopups(false);
						if (typeof Module !== "undefined" && Module._btrcWebDomMenuActivatedFromJs) {
							Module._btrcWebDomMenuActivatedFromJs(menuId, rowIndex);
						}
					});
				}
				box.appendChild(row);
			})(it, i);
		}
		return box;
	};
});

EM_JS(void, btrcJsInstallMenuPresenters, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.renderMenuBar) return;
	w.renderMenuBar = function(menuId) {
		var model = w.menus[menuId];
		if (!model || typeof document === "undefined" || !document.body) return;
		if (w.menuBarEl && w.menuBarEl.parentNode) w.menuBarEl.parentNode.removeChild(w.menuBarEl);
		w.closeAllPopups(false);
		var nav = document.createElement("nav");
		nav.setAttribute("role", "menubar");
		nav.className = "btrc-menubar";
		for (var i = 0; i < model.items.length; i++) {
			var it = model.items[i];
			if (it.parentRow !== 0) continue;
			(function(item, rowIndex) {
				var btn = document.createElement("div");
				btn.setAttribute("role", "menuitem");
				btn.setAttribute("aria-haspopup", "true");
				btn.setAttribute("aria-expanded", "false");
				btn.className = "btrc-menubar-btn";
				btn.textContent = item.title;
				function openDrop() {
					w.closeAllPopups(false);
					w.openTopMenu = btn;
					btn.setAttribute("aria-expanded", "true");
					var popup = w.buildMenuPopup(menuId, model.items, rowIndex + 1, false);
					document.body.appendChild(popup);
					var r = btn.getBoundingClientRect();
					w.clampPopup(popup, r.left, r.bottom + 1);
				}
				btn.addEventListener("click", function(ev) {
					ev.stopPropagation();
					if (w.openTopMenu === btn) w.closeAllPopups(false);
					else openDrop();
				});
				btn.addEventListener("mouseenter", function() {
					if (w.openTopMenu && w.openTopMenu !== btn) openDrop();
				});
				nav.appendChild(btn);
			})(it, i);
		}
		document.body.insertBefore(nav, document.body.firstChild);
		w.menuBarEl = nav;
		w.menuBarId = menuId;
	};
	w.showContextMenu = function(menuId, anchorId, x, y) {
		var model = w.menus[menuId];
		if (!model || typeof document === "undefined" || !document.body) return;
		w.closeAllPopups(true);
		var ox = 0, oy = 0;
		var anchor = w.nodes[anchorId];
		if (anchor && typeof anchor.getBoundingClientRect === "function") {
			var r = anchor.getBoundingClientRect();
			ox = r.left;
			oy = r.top;
		}
		var box = w.buildMenuPopup(menuId, model.items, 0, true);
		document.body.appendChild(box);
		w.clampPopup(box, ox + x, oy + y);
		w.contextMenuEl = box;
		w.contextMenuId = menuId;
	};
});

EM_JS(void, btrcJsInstallElementBindings, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.bindElementEvents) return;
	w.bindElementEvents = function(el, id, kind) {
		if (kind === 3) {
			el.addEventListener("click", function() { w.pushEvent(12, id, 0, 0, 0, 0, 0, 0, w.modifiers, 0, 0, ""); });
		} else if (kind === 5) {
			el.addEventListener("input", function() { w.pushEvent(13, id, 0, 0, 0, 0, 0, 0, w.modifiers, 0, 0, el.value); });
			el.addEventListener("keydown", function(ev) {
				if (ev.key === "Enter") w.pushEvent(14, id, 0, 0, 0, 0, 0, 13, w.modifiers, 0, 0, el.value);
				else if (ev.key === "Escape") w.pushEvent(15, id, 0, 0, 0, 0, 0, 27, w.modifiers, 0, 0, "");
			});
			el.addEventListener("blur", function() { w.pushEvent(14, id, 0, 0, 0, 0, 0, 0, w.modifiers, 0, 0, el.value); });
		} else if (kind === 10) {
			el.addEventListener("input", function() {
				w.updateSliderTrack(el);
				w.pushEvent(16, id, 0, 0, 0, 0, 0, 0, w.modifiers, parseFloat(el.value || "0"), 0, "");
			});
			el.addEventListener("change", function() {
				w.updateSliderTrack(el);
				w.pushEvent(17, id, 0, 0, 0, 0, 0, 0, w.modifiers, parseFloat(el.value || "0"), 0, "");
			});
			el.addEventListener("dblclick", function() {
				if (el.dataset.btrcHasDefault === "1") {
					w.pushEvent(32, id, 0, 0, 0, 0, 0, 0, w.modifiers, parseFloat(el.dataset.btrcDefaultValue || "0"), 0, "");
				}
			});
			el.addEventListener("pointerdown", function(ev) {
				if (ev.altKey && el.dataset.btrcHasDefault === "1") {
					ev.preventDefault();
					w.pushEvent(32, id, 0, 0, 0, 0, 0, 0, w.modifiers, parseFloat(el.dataset.btrcDefaultValue || "0"), 0, "");
				}
			});
		} else if (kind === 11) {
			el.addEventListener("change", function() { w.pushEvent(18, id, 0, 0, 0, 0, 0, 0, w.modifiers, 0, el.selectedIndex | 0, ""); });
		} else if (kind === 2) {
			el.addEventListener("scroll", function() { w.pushEvent(19, id, el.scrollLeft, el.scrollTop, 0, 0, 0, 0, 0, 0, 0, ""); });
		}
		function ptr(kindCode, ev) {
			var r = el.getBoundingClientRect();
			var isDirect = (ev.pointerType === "touch") ? 1 : 0;
			w.pushEvent(kindCode, id, ev.clientX - r.left, ev.clientY - r.top, 0, 0, ev.button | 0, 0, w.modifiers, 0, isDirect, "");
		}
		el.addEventListener("pointermove", function(ev) { if (!w.pointerLockOwner) ptr(4, ev); });
		el.addEventListener("pointerdown", function(ev) { ptr(5, ev); });
		el.addEventListener("pointerup", function(ev) { ptr(6, ev); });
		el.addEventListener("pointerenter", function(ev) { ptr(7, ev); });
		el.addEventListener("pointerleave", function(ev) { ptr(8, ev); });
		el.addEventListener("wheel", function(ev) {
			var r = el.getBoundingClientRect();
			var lx = ev.clientX - r.left;
			var ly = ev.clientY - r.top;
			if (ev.ctrlKey) {
				ev.preventDefault();
				var mag = Math.max(-0.5, Math.min(0.5, -ev.deltaY * 0.01));
				w.pushEvent(30, id, lx, ly, 0, 0, 0, 0, w.modifiers, mag, 2, "");
				if (Math.abs(ev.deltaX) > 0.01) {
					var preciseX = ev.deltaMode === 0 ? 1 : 0;
					w.pushEvent(9, id, lx, ly, ev.deltaX, 0, 0, 0, w.modifiers, 0, preciseX, "");
				}
				return;
			}
			var precise = ev.deltaMode === 0 ? 1 : 0;
			w.pushEvent(9, id, lx, ly, ev.deltaX, ev.deltaY, 0, 0, w.modifiers, 0, precise, "");
		}, { passive: false });
		if (w.bindGestureEvents) {
			w.bindGestureEvents(el, id);
		}
	};
});

EM_JS(void, btrcJsInstallGestureBindings, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.bindGestureEvents) return;
	w.bindGestureEvents = function(el, id) {
		var prevScale = 1.0;
		function emitGesture(phase, ev) {
			ev.preventDefault();
			var r = el.getBoundingClientRect();
			var scale = typeof ev.scale === "number" ? ev.scale : 1.0;
			var delta = phase === 1 ? 0.0 : (scale - prevScale);
			prevScale = phase === 3 ? 1.0 : scale;
			w.pushEvent(30, id, (ev.clientX || 0) - r.left, (ev.clientY || 0) - r.top, 0, 0, 0, 0, w.modifiers, delta, phase, "");
		}
		el.addEventListener("gesturestart", function(ev) { emitGesture(1, ev); });
		el.addEventListener("gesturechange", function(ev) { emitGesture(2, ev); });
		el.addEventListener("gestureend", function(ev) { emitGesture(3, ev); });
		function emitTouch(phase, ev) {
			var r = el.getBoundingClientRect();
			var changed = Object.create(null);
			var cl = ev.changedTouches || [];
			for (var i = 0; i < cl.length; i++) changed[cl[i].identifier] = true;
			var parts = [];
			var seen = Object.create(null);
			var all = ev.touches || [];
			for (var j = 0; j < all.length; j++) {
				var t = all[j];
				seen[t.identifier] = true;
				var p = changed[t.identifier] ? phase : 2;
				parts.push(t.identifier + "," + p + "," + (t.clientX - r.left).toFixed(2) + "," + (t.clientY - r.top).toFixed(2));
			}
			if (phase === 3 || phase === 4) {
				for (var k = 0; k < cl.length; k++) {
					var ct = cl[k];
					if (!seen[ct.identifier]) {
						parts.push(ct.identifier + "," + phase + "," + (ct.clientX - r.left).toFixed(2) + "," + (ct.clientY - r.top).toFixed(2));
					}
				}
			}
			w.pushEvent(31, id, r.width, r.height, 0, 0, 0, 0, w.modifiers, (ev.timeStamp || 0) * 0.001, phase, parts.join(";"));
		}
		el.addEventListener("touchstart", function(ev) { emitTouch(0, ev); }, { passive: true });
		el.addEventListener("touchmove", function(ev) { emitTouch(1, ev); }, { passive: true });
		el.addEventListener("touchend", function(ev) { emitTouch(3, ev); }, { passive: true });
		el.addEventListener("touchcancel", function(ev) { emitTouch(4, ev); }, { passive: true });
	};
});

EM_JS(void, btrcJsInstallDisplayLink, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.setDisplayFrameActive) return;
	w.setDisplayFrameActive = function(windowId, active) {
		var cur = w.displayLinks[windowId];
		if (!active) {
			if (cur) {
				cur.active = false;
				if (cur.rafId && typeof window.cancelAnimationFrame === "function") {
					window.cancelAnimationFrame(cur.rafId);
				}
				delete w.displayLinks[windowId];
			}
			return;
		}
		if (cur && cur.active) return;
		var state = { active: true, rafId: 0, prevMs: 0, emaDtMs: 16.666667 };
		w.displayLinks[windowId] = state;
		function step(nowMs) {
			if (!state.active) return;
			if (state.prevMs > 0) {
				var dt = nowMs - state.prevMs;
				if (dt >= 2.0 && dt <= 100.0) {
					state.emaDtMs = state.emaDtMs * 0.8 + dt * 0.2;
				}
			}
			state.prevMs = nowMs;
			var mhz = Math.max(10000, Math.min(500000, Math.round((1000.0 / state.emaDtMs) * 1000.0)));
			var targetMs = nowMs + state.emaDtMs;
			var dpr = window.devicePixelRatio || 1.0;
			if (typeof Module !== "undefined" && Module._btrcWebDomDisplayFrameFromJs) {
				Module._btrcWebDomDisplayFrameFromJs(windowId, nowMs, targetMs, mhz, dpr);
			}
			if (state.active && typeof window.requestAnimationFrame === "function") {
				state.rafId = window.requestAnimationFrame(step);
			}
		}
		if (typeof window.requestAnimationFrame === "function") {
			state.rafId = window.requestAnimationFrame(step);
		}
	};
});

EM_JS(void, btrcJsInstallCapturePrimitives, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.paintControlLeaf) return;
	w.drawRoundRect = function(ctx, x, y, width, height, radius) {
		var r = Math.max(0, Math.min(radius || 0, Math.min(width, height) * 0.5));
		ctx.beginPath();
		ctx.moveTo(x + r, y);
		ctx.arcTo(x + width, y, x + width, y + height, r);
		ctx.arcTo(x + width, y + height, x, y + height, r);
		ctx.arcTo(x, y + height, x, y, r);
		ctx.arcTo(x, y, x + width, y, r);
		ctx.closePath();
	};
	w.paintControlLeaf = function(ctx, el, cs, rx, ry, rw, rh) {
		var tag = el.tagName;
		if (tag === "BUTTON" || tag === "SPAN" || (tag === "INPUT" && el.type === "text") || tag === "SELECT") {
			var txt = tag === "INPUT" ? (el.value || el.placeholder || "") : (tag === "SELECT" && el.selectedIndex >= 0 && el.options[el.selectedIndex] ? el.options[el.selectedIndex].text : (el.textContent || ""));
			if (txt) {
				ctx.save();
				ctx.font = (cs && cs.font) ? cs.font : "14px system-ui, sans-serif";
				ctx.fillStyle = (cs && cs.color) ? cs.color : "#1d1d1f";
				ctx.textBaseline = "middle";
				var align = (cs && cs.textAlign) || (tag === "BUTTON" ? "center" : "left");
				ctx.textAlign = align === "right" ? "right" : (align === "center" ? "center" : "left");
				var tx = align === "center" ? (rx + rw * 0.5) : (align === "right" ? (rx + rw - 4) : (rx + 4));
				ctx.fillText(txt, tx, ry + rh * 0.5);
				ctx.restore();
			}
		} else if (tag === "INPUT" && el.type === "range" && rw > 0 && rh > 0) {
			var mn = parseFloat(el.min || "0"), mx = parseFloat(el.max || "100"), vl = parseFloat(el.value || "0");
			var frac = mx > mn ? Math.max(0, Math.min(1, (vl - mn) / (mx - mn))) : 0;
			var ty = ry + rh * 0.5;
			ctx.fillStyle = el.dataset.btrcSliderTrack || "#c8c8cc";
			ctx.fillRect(rx, ty - 2, rw, 4);
			ctx.fillStyle = el.dataset.btrcSliderAccent || "#0a84ff";
			ctx.fillRect(rx, ty - 2, rw * frac, 4);
			ctx.beginPath();
			ctx.arc(rx + rw * frac, ty, 6, 0, Math.PI * 2);
			ctx.fill();
		} else if ((tag === "PROGRESS" || tag === "METER") && rw > 0 && rh > 0) {
			ctx.fillStyle = "#d2d2d7";
			ctx.fillRect(rx, ry + rh * 0.3, rw, Math.max(4, rh * 0.4));
			ctx.fillStyle = el.style.getPropertyValue("--btrc-spinner-color") || "#0a84ff";
			var pfrac = tag === "METER" ? Math.max(0, Math.min(1, (parseFloat(el.value || "0") - parseFloat(el.min || "0")) / Math.max(1e-6, parseFloat(el.max || "1") - parseFloat(el.min || "0")))) : 0.45;
			ctx.fillRect(rx, ry + rh * 0.3, rw * pfrac, Math.max(4, rh * 0.4));
		}
	};
});

EM_JS(void, btrcJsInstallCaptureTreeWalker, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.paintDomTree) return;
	w.paintDomTree = function(ctx, el, rootRect, dpr) {
		if (!el || el.nodeType !== 1) return;
		var cs = window.getComputedStyle ? window.getComputedStyle(el) : null;
		if (cs && (cs.display === "none" || cs.visibility === "hidden")) return;
		var rect = el.getBoundingClientRect ? el.getBoundingClientRect() : { left: 0, top: 0, width: 0, height: 0 };
		var rx = rect.width > 0 ? (rect.left - rootRect.left) : (parseFloat(el.style.left) || 0);
		var ry = rect.height > 0 ? (rect.top - rootRect.top) : (parseFloat(el.style.top) || 0);
		var rw = rect.width > 0 ? rect.width : (parseFloat(el.style.width) || 0);
		var rh = rect.height > 0 ? rect.height : (parseFloat(el.style.height) || 0);
		var id = parseInt(el.dataset && el.dataset.btrcId || "0", 10);
		var layer = id > 0 ? w.captureLayers[id] : null;
		if (layer && rw > 0 && rh > 0) {
			var tmp = document.createElement("canvas");
			tmp.width = layer.width;
			tmp.height = layer.height;
			var tctx = tmp.getContext("2d");
			if (tctx) {
				tctx.putImageData(new ImageData(new Uint8ClampedArray(layer.pixels), layer.width, layer.height), 0, 0);
				ctx.drawImage(tmp, rx, ry, rw, rh);
			}
			return;
		}
		if (el.tagName === "CANVAS" && rw > 0 && rh > 0) {
			try { ctx.drawImage(el, rx, ry, rw, rh); } catch (e) {}
			return;
		}
		var rad = cs ? (parseFloat(cs.borderRadius) || 0) : 0;
		var bg = cs ? cs.backgroundColor : "";
		if (bg && bg !== "rgba(0, 0, 0, 0)" && bg !== "transparent" && rw > 0 && rh > 0) {
			ctx.save();
			w.drawRoundRect(ctx, rx, ry, rw, rh, rad);
			ctx.fillStyle = bg;
			ctx.fill();
			ctx.restore();
		}
		var bw = cs ? (parseFloat(cs.borderTopWidth) || 0) : 0;
		if (bw > 0 && rw > 0 && rh > 0) {
			ctx.save();
			w.drawRoundRect(ctx, rx + bw * 0.5, ry + bw * 0.5, Math.max(0, rw - bw), Math.max(0, rh - bw), rad);
			ctx.strokeStyle = cs.borderTopColor || "#888";
			ctx.lineWidth = bw;
			ctx.stroke();
			ctx.restore();
		}
		w.paintControlLeaf(ctx, el, cs, rx, ry, rw, rh);
		for (var i = 0; i < el.children.length; i++) {
			w.paintDomTree(ctx, el.children[i], rootRect, dpr);
		}
	};
});

/* Window modes in the page. The listeners tell the C state what the browser
 * says: which window's root element is the full-screen element or the
 * pointer-lock element now, and a request that failed. A browser whose request
 * returns a promise answers through it, so its error events are not read.
 *
 * A pointer lock the program did not end was ended by the person (Escape) or
 * by the document losing focus. The page tells them apart by asking whether
 * the document still has focus, when the browser reports the loss and, if it
 * has, once more 100 ms later, because a browser may report the loss before
 * it takes the focus away. This is a heuristic: a focus loss that comes later
 * than that is reported as the person's. */
EM_JS(void, btrcJsInstallWindowModes, (void), {
	if (typeof window === "undefined" || typeof document === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.modes || typeof document.addEventListener !== "function") return;
	var m = { serial: [0, 0, 0], byPromise: [false, false, false], leaving: false, lossTimer: 0 };
	w.modes = m;
	m.tell = function(name) {
		if (typeof Module !== "undefined" && Module[name]) Module[name].apply(null, Array.prototype.slice.call(arguments, 1));
	};
	m.windowOf = function(el) {
		if (!el || !el.dataset || !el.dataset.btrcId) return 0;
		var id = parseInt(el.dataset.btrcId, 10);
		return w.nodes[id] === el ? id : 0;
	};
	m.fullscreenElement = function() {
		return document.fullscreenElement || document.webkitFullscreenElement || null;
	};
	m.focused = function() {
		return typeof document.hasFocus !== "function" || document.hasFocus();
	};
	function fullscreenChanged() {
		m.tell("_btrcWebDomModeHolderFromJs", 0, m.windowOf(m.fullscreenElement()), 0);
	}
	function fullscreenFailed() {
		if (!m.byPromise[0]) m.tell("_btrcWebDomModeFailedFromJs", 0, m.serial[0]);
	}
	document.addEventListener("fullscreenchange", fullscreenChanged);
	document.addEventListener("webkitfullscreenchange", fullscreenChanged);
	document.addEventListener("fullscreenerror", fullscreenFailed);
	document.addEventListener("webkitfullscreenerror", fullscreenFailed);
	function lockHolder(id) {
		m.tell("_btrcWebDomModeHolderFromJs", 1, id, m.focused() ? 0 : 1);
	}
	document.addEventListener("pointerlockchange", function() {
		var id = m.windowOf(document.pointerLockElement);
		if (m.lossTimer) {
			window.clearTimeout(m.lossTimer);
			m.lossTimer = 0;
			lockHolder(0);
		}
		w.pointerLockOwner = id;
		if (id || m.leaving || !m.focused()) {
			m.leaving = false;
			lockHolder(id);
			return;
		}
		m.lossTimer = window.setTimeout(function() {
			m.lossTimer = 0;
			lockHolder(0);
		}, 100);
	});
	document.addEventListener("pointerlockerror", function() {
		if (!m.byPromise[1]) m.tell("_btrcWebDomModeFailedFromJs", 1, m.serial[1]);
	});
});

/* Input under a pointer lock. Movement comes from movementX and movementY of
 * the document's pointer-move events. The browser sends buttons and the wheel
 * to the locked root element, at the place the pointer was held, so the root
 * passes each on to the element under that place, where the ordinary
 * listeners of that element and its ancestors report it. The root's capture
 * listener stops the browser's own event there, so the root reports the
 * passed-on event once and not both. */
EM_JS(void, btrcJsInstallWindowModeInput, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.modes) return;
	var w = window.__btrcWebDom;
	var m = w.modes;
	if (m.bindRoot) return;
	document.addEventListener(window.PointerEvent ? "pointermove" : "mousemove", function(ev) {
		var el = w.pointerLockOwner ? w.nodes[w.pointerLockOwner] : null;
		if (!el || document.pointerLockElement !== el) return;
		var dx = ev.movementX || 0;
		var dy = ev.movementY || 0;
		if (dx || dy) m.tell("_btrcWebDomPointerLockMovedFromJs", dx, dy, ev.timeStamp || 0);
	}, true);
	window.addEventListener("blur", function() {
		m.tell("_btrcWebDomDocumentBlurredFromJs");
	});
	m.bindRoot = function(el) {
		function forward(ev) {
			if (!ev.isTrusted || document.pointerLockElement !== el || typeof document.elementFromPoint !== "function") return;
			var hit = document.elementFromPoint(ev.clientX, ev.clientY);
			if (!hit || hit === el || !el.contains(hit)) return;
			var init = {
				bubbles: true, cancelable: true, clientX: ev.clientX, clientY: ev.clientY,
				button: ev.button, buttons: ev.buttons,
				ctrlKey: ev.ctrlKey, shiftKey: ev.shiftKey, altKey: ev.altKey, metaKey: ev.metaKey
			};
			var sent;
			if (ev.type === "wheel") {
				init.deltaX = ev.deltaX;
				init.deltaY = ev.deltaY;
				init.deltaMode = ev.deltaMode;
				sent = new WheelEvent("wheel", init);
			} else {
				init.pointerId = ev.pointerId;
				init.pointerType = ev.pointerType;
				init.isPrimary = ev.isPrimary;
				sent = new PointerEvent(ev.type, init);
			}
			ev.stopImmediatePropagation();
			if (!hit.dispatchEvent(sent)) ev.preventDefault();
		}
		el.addEventListener("pointerdown", forward, true);
		el.addEventListener("pointerup", forward, true);
		el.addEventListener("wheel", forward, { capture: true, passive: false });
	};
});

static void btrcJsDomInit(void) {
	btrcJsInstallStyles();
	btrcJsDomInitState();
	btrcJsDomInitListeners();
	btrcJsInstallWindowModes();
	btrcJsInstallWindowModeInput();
	btrcJsInstallPickerFsHelpers();
	btrcJsInstallPickerFileApis();
	btrcJsInstallPickerDownloadHelper();
	btrcJsInstallMenuPopupBuilder();
	btrcJsInstallMenuPresenters();
	btrcJsInstallGestureBindings();
	btrcJsInstallDisplayLink();
	btrcJsInstallElementBindings();
	btrcJsInstallCapturePrimitives();
	btrcJsInstallCaptureTreeWalker();
}

EM_JS(double, btrcJsViewportWidth, (void), {
	return (typeof window !== "undefined" && window.innerWidth) ? window.innerWidth : 1280.0;
});

EM_JS(double, btrcJsViewportHeight, (void), {
	return (typeof window !== "undefined" && window.innerHeight) ? window.innerHeight : 720.0;
});

EM_JS(double, btrcJsDevicePixelRatio, (void), {
	return (typeof window !== "undefined" && window.devicePixelRatio) ? window.devicePixelRatio : 1.0;
});

EM_JS(int, btrcJsInputModality, (void), {
	if (typeof window === "undefined") return 0;
	var hasTouch = (typeof navigator !== "undefined" && navigator.maxTouchPoints > 0) || ("ontouchstart" in window);
	var hasFine = typeof window.matchMedia === "function" ? window.matchMedia("(any-pointer: fine)").matches : !hasTouch;
	if (hasTouch && hasFine) return 2;
	if (hasTouch) return 1;
	return 0;
});

EM_JS(double, btrcJsSafeAreaInset, (int side), {
	if (typeof document === "undefined" || typeof window === "undefined" || !window.getComputedStyle) return 0.0;
	var probe = window.__btrcSafeAreaProbe;
	if (!probe) {
		probe = document.createElement("div");
		probe.style.position = "fixed";
		probe.style.visibility = "hidden";
		probe.style.pointerEvents = "none";
		probe.style.paddingTop = "env(safe-area-inset-top, 0px)";
		probe.style.paddingBottom = "env(safe-area-inset-bottom, 0px)";
		probe.style.paddingLeft = "env(safe-area-inset-left, 0px)";
		probe.style.paddingRight = "env(safe-area-inset-right, 0px)";
		(document.body || document.documentElement).appendChild(probe);
		window.__btrcSafeAreaProbe = probe;
	}
	var cs = window.getComputedStyle(probe);
	var raw = side === 0 ? cs.paddingTop : (side === 1 ? cs.paddingBottom : (side === 2 ? cs.paddingLeft : cs.paddingRight));
	var val = parseFloat(raw || "0");
	return isFinite(val) && val > 0 ? val : 0.0;
});

EM_JS(void, btrcJsSetDocumentTitle, (const char* titlePtr), {
	if (typeof document !== "undefined") {
		document.title = UTF8ToString(titlePtr);
	}
});

EM_JS(int, btrcJsModifierState, (void), {
	if (typeof window !== "undefined" && window.__btrcWebDom) {
		return window.__btrcWebDom.modifiers | 0;
	}
	return 0;
});

EM_JS(void, btrcJsElementCreate, (int elementId, int kind, const char* textPtr, const char* selectorPtr), {
	if (typeof document === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var tag = "div";
	if (kind === 3) tag = "button";
	else if (kind === 4) tag = "span";
	else if (kind === 5) tag = "input";
	else if (kind === 6) tag = "canvas";
	else if (kind === 7) tag = "canvas";
	else if (kind === 8) tag = "progress";
	else if (kind === 9) tag = "meter";
	else if (kind === 10) tag = "input";
	else if (kind === 11) tag = "select";
	else if (kind === 12) tag = "iframe";
	var el = document.createElement(tag);
	el.dataset.btrcId = String(elementId);
	el.style.boxSizing = "border-box";
	if (kind === 5) {
		el.type = "text";
		el.value = UTF8ToString(textPtr);
	} else if (kind === 8) {
		el.className = "btrc-progress";
	} else if (kind === 10) {
		el.type = "range";
		el.className = "btrc-slider";
	} else if (kind === 6) {
		var sel = UTF8ToString(selectorPtr);
		if (sel.length > 0 && sel.charAt(0) === "#") {
			el.id = sel.slice(1);
		}
	} else if (kind === 3 || kind === 4) {
		el.textContent = UTF8ToString(textPtr);
	}
	if (kind === 1) {
		el.style.position = "relative";
		el.style.overflow = "hidden";
		el.dataset.btrcTheme = "system";
	} else {
		el.style.position = "absolute";
	}
	window.__btrcWebDom.nodes[elementId] = el;
	if (window.__btrcWebDom.bindElementEvents) {
		window.__btrcWebDom.bindElementEvents(el, elementId, kind);
	}
	if (kind === 1 && window.__btrcWebDom.modes && window.__btrcWebDom.modes.bindRoot) {
		window.__btrcWebDom.modes.bindRoot(el);
	}
});

EM_JS(void, btrcJsElementDestroy, (int elementId), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	if (window.__btrcWebDom.setDisplayFrameActive) {
		window.__btrcWebDom.setDisplayFrameActive(elementId, 0);
	}
	delete window.__btrcWebDom.iframeOrigins[elementId];
	var dlg = window.__btrcWebDom.dialogs[elementId];
	if (dlg) {
		if (dlg.open && typeof dlg.close === "function") dlg.close();
		if (dlg.parentNode) dlg.parentNode.removeChild(dlg);
		delete window.__btrcWebDom.dialogs[elementId];
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		if (el.parentNode) {
			el.parentNode.removeChild(el);
		}
		delete window.__btrcWebDom.nodes[elementId];
	}
});

EM_JS(void, btrcJsElementMountRoot, (int elementId, int visible), {
	if (typeof document === "undefined" || !window.__btrcWebDom || !document.body) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	if (visible) {
		if (!el.parentNode) {
			document.body.appendChild(el);
		}
		el.style.display = "";
	} else {
		el.style.display = "none";
	}
});

EM_JS(void, btrcJsWindowPresentSheet, (int windowId, int parentWindowId), {
	if (typeof document === "undefined" || !window.__btrcWebDom || !document.body) {
		return;
	}
	var w = window.__btrcWebDom;
	var el = w.nodes[windowId];
	if (!el) return;
	var parentEl = w.nodes[parentWindowId] || document.body;
	var dlg = w.dialogs[windowId];
	if (!dlg) {
		dlg = document.createElement("dialog");
		dlg.className = "btrc-sheet";
		dlg.dataset.btrcSheetWindow = String(windowId);
		dlg.addEventListener("cancel", function(ev) {
			ev.preventDefault();
			w.pushEvent(24, windowId, 0, 0, 0, 0, 0, 27, 0, 0, 0, "");
		});
		w.dialogs[windowId] = dlg;
	}
	dlg.dataset.btrcSheetFor = String(parentWindowId);
	if (el.dataset.btrcTheme === "system" && parentEl.dataset && parentEl.dataset.btrcTheme) {
		dlg.dataset.btrcTheme = parentEl.dataset.btrcTheme;
	} else if (el.dataset.btrcTheme) {
		dlg.dataset.btrcTheme = el.dataset.btrcTheme;
	}
	if (el.parentNode !== dlg) {
		dlg.appendChild(el);
	}
	el.style.display = "";
	el.style.visibility = "visible";
	var host = (parentEl && parentEl.isConnected) ? parentEl : document.body;
	if (dlg.parentNode !== host) {
		host.appendChild(dlg);
	}
	if (!dlg.open && typeof dlg.showModal === "function") {
		dlg.showModal();
	}
});

EM_JS(void, btrcJsWindowDismissSheet, (int windowId), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var dlg = window.__btrcWebDom.dialogs[windowId];
	if (!dlg) return;
	if (dlg.open && typeof dlg.close === "function") {
		dlg.close();
	}
	if (dlg.parentNode) {
		dlg.parentNode.removeChild(dlg);
	}
});

EM_JS(void, btrcJsWindowSetAppearance, (int elementId, int appearance), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var el = window.__btrcWebDom.nodes[elementId];
	var theme = appearance === 2 ? "dark" : (appearance === 1 ? "light" : "system");
	var scheme = appearance === 2 ? "dark" : (appearance === 1 ? "light" : "light dark");
	if (el) {
		el.dataset.btrcTheme = theme;
		el.style.colorScheme = scheme;
	}
	var dlg = window.__btrcWebDom.dialogs[elementId];
	if (dlg) {
		dlg.dataset.btrcTheme = theme;
		dlg.style.colorScheme = scheme;
	}
	if (typeof document !== "undefined" && document.documentElement) {
		document.documentElement.dataset.btrcTheme = theme;
		document.documentElement.style.colorScheme = scheme;
	}
});

EM_JS(void, btrcJsWindowSetDisplayFrameActive, (int windowId, int active), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.setDisplayFrameActive) {
		return;
	}
	window.__btrcWebDom.setDisplayFrameActive(windowId, active);
});

EM_JS(void, btrcJsElementInsertChild, (int parentId, int childId, int index), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var parent = window.__btrcWebDom.nodes[parentId];
	var child = window.__btrcWebDom.nodes[childId];
	if (!parent || !child) {
		return;
	}
	if (index < 0 || index >= parent.children.length) {
		parent.appendChild(child);
	} else {
		parent.insertBefore(child, parent.children[index]);
	}
});

EM_JS(void, btrcJsElementRemoveChild, (int parentId, int childId), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var parent = window.__btrcWebDom.nodes[parentId];
	var child = window.__btrcWebDom.nodes[childId];
	if (parent && child && child.parentNode === parent) {
		parent.removeChild(child);
	}
});

EM_JS(void, btrcJsElementSetRect, (int elementId, double x, double y, double w, double h), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.style.left = x + "px";
	el.style.top = y + "px";
	el.style.width = w + "px";
	el.style.height = h + "px";
});

EM_JS(void, btrcJsElementSetVisible, (int elementId, int visible), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.visibility = visible ? "visible" : "hidden";
	}
});

EM_JS(void, btrcJsElementSetEnabled, (int elementId, int enabled), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.disabled = !enabled;
		el.style.pointerEvents = enabled ? "" : "none";
	}
});

EM_JS(void, btrcJsElementSetCursor, (int elementId, const char* cssPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.cursor = UTF8ToString(cssPtr);
	}
});

EM_JS(void, btrcJsElementSetFont, (int elementId, double sizePoints, int bold), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.fontSize = sizePoints + "pt";
		el.style.fontWeight = bold ? "700" : "400";
	}
});

EM_JS(void, btrcJsElementSetText, (int elementId, int kind, const char* textPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	var text = UTF8ToString(textPtr);
	if (kind === 5) {
		el.value = text;
	} else if (kind === 3 && el.dataset.btrcSymbol) {
		var lbl = el.querySelector(".btrc-btn-label");
		if (text) {
			if (!lbl) {
				lbl = document.createElement("span");
				lbl.className = "btrc-btn-label";
				el.appendChild(lbl);
			}
			lbl.textContent = text;
		} else if (lbl && lbl.parentNode) {
			lbl.parentNode.removeChild(lbl);
		}
	} else {
		el.textContent = text;
	}
});

EM_JS(void, btrcJsElementSetButtonSymbol, (int elementId, const char* namePtr, const char* svgPtr, const char* titlePtr), {
	if (typeof window === "undefined" || typeof document === "undefined" || !window.__btrcWebDom) return;
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) return;
	var name = UTF8ToString(namePtr);
	var svg = UTF8ToString(svgPtr);
	var title = UTF8ToString(titlePtr);
	el.dataset.btrcSymbol = name;
	el.style.display = "inline-flex";
	el.style.alignItems = "center";
	el.style.justifyContent = "center";
	el.style.gap = "5px";
	while (el.firstChild) el.removeChild(el.firstChild);
	if (svg) {
		var icon = document.createElement("span");
		icon.className = "btrc-btn-icon";
		icon.setAttribute("aria-hidden", "true");
		icon.style.display = "inline-flex";
		icon.style.alignItems = "center";
		if (typeof DOMParser !== "undefined") {
			var parsed = new DOMParser().parseFromString(svg, "image/svg+xml");
			if (parsed && parsed.documentElement && parsed.documentElement.tagName.toLowerCase() === "svg") {
				icon.appendChild(document.importNode(parsed.documentElement, true));
			}
		}
		el.appendChild(icon);
	}
	if (title) {
		var lbl = document.createElement("span");
		lbl.className = "btrc-btn-label";
		lbl.textContent = title;
		el.appendChild(lbl);
	}
});

EM_JS(void, btrcJsElementSetPlaceholder, (int elementId, const char* textPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.placeholder = UTF8ToString(textPtr);
	}
});

EM_JS(void, btrcJsElementSetTooltip, (int elementId, const char* textPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.title = UTF8ToString(textPtr);
	}
});

EM_JS(void, btrcJsElementSetAccessibilityLabel, (int elementId, const char* labelPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	var label = UTF8ToString(labelPtr);
	if (label.length > 0) {
		el.setAttribute("aria-label", label);
	} else {
		el.removeAttribute("aria-label");
	}
});

EM_JS(void, btrcJsElementFocus, (int elementId), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el && typeof el.focus === "function") {
		el.focus();
	}
});

EM_JS(void, btrcJsElementSetButtonRole, (int elementId, int role), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.dataset.btrcRole = role === 1 ? "primary" : (role === 2 ? "destructive" : (role === 3 ? "subtle" : "default"));
	el.style.overflow = "hidden";
	el.style.textOverflow = "ellipsis";
	el.style.whiteSpace = "nowrap";
});

EM_JS(void, btrcJsElementSetMonospacedDigits, (int elementId, int enabled), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.fontVariantNumeric = enabled ? "tabular-nums" : "";
	}
});

EM_JS(void, btrcJsElementSetTextColor, (int elementId, int custom, int r, int g, int b, int a), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.color = custom ? ("rgba(" + r + "," + g + "," + b + "," + (a / 255.0) + ")") : "";
	}
});

EM_JS(void, btrcJsElementSetAlignment, (int elementId, int alignment), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.textAlign = alignment === 1 ? "center" : (alignment === 2 ? "right" : "left");
	}
});

EM_JS(void, btrcJsElementSetBordered, (int elementId, int bordered), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) return;
	if (bordered) {
		el.classList.remove("btrc-borderless");
	} else {
		el.classList.add("btrc-borderless");
	}
});

EM_JS(void, btrcJsElementSetTransparent, (int elementId, int transparent), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.background = transparent ? "transparent" : "";
	}
});

EM_JS(void, btrcJsElementSetSelected, (int elementId, int selected), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.setAttribute("aria-pressed", selected ? "true" : "false");
	}
});

EM_JS(void, btrcJsElementSetWrapping, (int elementId, int wrapping), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.whiteSpace = wrapping ? "normal" : "nowrap";
	}
});

EM_JS(void, btrcJsElementSetSecondary, (int elementId, int secondary), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.opacity = secondary ? "0.68" : "";
	}
});

EM_JS(void, btrcJsElementSetProgressColor, (int elementId, int custom, int r, int g, int b, int a), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) return;
	if (custom) {
		var css = "rgba(" + r + "," + g + "," + b + "," + (a / 255.0) + ")";
		el.style.setProperty("--btrc-spinner-color", css);
		el.style.accentColor = css;
		el.style.color = css;
	} else {
		el.style.removeProperty("--btrc-spinner-color");
		el.style.accentColor = "";
		el.style.color = "";
	}
});

EM_JS(void, btrcJsElementSetSliderAccentColor, (int elementId, int custom, int r, int g, int b, int a), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) return;
	if (custom) {
		var css = "rgba(" + r + "," + g + "," + b + "," + (a / 255.0) + ")";
		el.style.accentColor = css;
		el.dataset.btrcSliderAccent = css;
	} else {
		el.style.accentColor = "";
		delete el.dataset.btrcSliderAccent;
	}
	if (window.__btrcWebDom.updateSliderTrack) window.__btrcWebDom.updateSliderTrack(el);
});

EM_JS(void, btrcJsElementSetSliderTrackColor, (int elementId, int custom, int r, int g, int b, int a), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) return;
	if (custom) {
		el.dataset.btrcSliderTrack = "rgba(" + r + "," + g + "," + b + "," + (a / 255.0) + ")";
	} else {
		delete el.dataset.btrcSliderTrack;
	}
	if (window.__btrcWebDom.updateSliderTrack) window.__btrcWebDom.updateSliderTrack(el);
});

EM_JS(void, btrcJsElementSetPanelBorder, (int elementId, int r, int g, int b, int a, double width), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	if (width > 0.0) {
		el.style.border = width + "px solid rgba(" + r + "," + g + "," + b + "," + (a / 255.0) + ")";
	} else {
		el.style.border = "none";
	}
});

EM_JS(void, btrcJsElementSetScrollBars, (int elementId, int horizontal, int vertical, int autoHide), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.style.overflowX = horizontal ? (autoHide ? "auto" : "scroll") : "hidden";
	el.style.overflowY = vertical ? (autoHide ? "auto" : "scroll") : "hidden";
});

EM_JS(void, btrcJsElementSetFlexLayout, (int elementId, int vertical, double spacing, int alignment), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.style.display = "flex";
	el.style.flexDirection = vertical ? "column" : "row";
	el.style.gap = spacing + "px";
	el.style.alignItems = alignment === 1 ? "center" : (alignment === 2 ? "flex-end" : "flex-start");
});

EM_JS(void, btrcJsElementSetPadding, (int elementId, double top, double right, double bottom, double left), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.padding = top + "px " + right + "px " + bottom + "px " + left + "px";
	}
});

EM_JS(void, btrcJsElementSetPanelStyle, (int elementId, int r, int g, int b, int a, double radius, int appearance), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.style.backgroundColor = "rgba(" + r + "," + g + "," + b + "," + (a / 255.0) + ")";
	el.style.borderRadius = radius + "px";
	el.style.colorScheme = appearance === 2 ? "dark" : (appearance === 1 ? "light" : "");
	if (appearance === 2) el.dataset.btrcTheme = "dark";
	else if (appearance === 1) el.dataset.btrcTheme = "light";
	else delete el.dataset.btrcTheme;
});

EM_JS(void, btrcJsElementSetGridLayout, (int elementId, int cols, int rows, double colGap, double rowGap), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	el.style.display = "grid";
	el.style.gridTemplateColumns = "repeat(" + cols + ", auto)";
	el.style.gridTemplateRows = "repeat(" + rows + ", auto)";
	el.style.columnGap = colGap + "px";
	el.style.rowGap = rowGap + "px";
});

EM_JS(void, btrcJsElementSetGridTracks, (int elementId, const char* colsPtr, const char* rowsPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) return;
	var cols = UTF8ToString(colsPtr);
	var rows = UTF8ToString(rowsPtr);
	el.style.display = "grid";
	if (cols) el.style.gridTemplateColumns = cols;
	if (rows) el.style.gridTemplateRows = rows;
});

EM_JS(void, btrcJsElementSetGridCell, (int elementId, int column, int row, int hidden), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) return;
	el.style.position = "relative";
	el.style.left = "";
	el.style.top = "";
	el.style.gridColumn = String(column + 1);
	el.style.gridRow = String(row + 1);
	el.style.display = hidden ? "none" : "";
});

EM_JS(void, btrcJsElementSetSliderDefault, (int elementId, int hasDefault, double defaultValue), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) return;
	el.dataset.btrcHasDefault = hasDefault ? "1" : "0";
	el.dataset.btrcDefaultValue = String(defaultValue);
});

EM_JS(void, btrcJsElementSetScrollOffset, (int elementId, double x, double y), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.style.overflow = "auto";
		el.scrollLeft = x;
		el.scrollTop = y;
	}
});

EM_JS(void, btrcJsElementSetRange, (int elementId, double minVal, double maxVal, double stepVal), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.min = String(minVal);
		el.max = String(maxVal);
		el.step = stepVal > 0 ? String(stepVal) : "any";
		if (window.__btrcWebDom.updateSliderTrack) window.__btrcWebDom.updateSliderTrack(el);
	}
});

EM_JS(void, btrcJsElementSetValue, (int elementId, double value), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.value = String(value);
		if (window.__btrcWebDom.updateSliderTrack) window.__btrcWebDom.updateSliderTrack(el);
	}
});

EM_JS(void, btrcJsElementClearOptions, (int elementId), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.innerHTML = "";
	}
});

EM_JS(void, btrcJsElementAddOption, (int elementId, const char* keyPtr, const char* titlePtr, int enabled), {
	if (typeof document === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) {
		return;
	}
	var opt = document.createElement("option");
	opt.value = UTF8ToString(keyPtr);
	opt.textContent = UTF8ToString(titlePtr);
	opt.disabled = !enabled;
	el.appendChild(opt);
});

EM_JS(void, btrcJsElementSetSelectedIndex, (int elementId, int index), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.selectedIndex = index;
	}
});

EM_JS(void, btrcJsElementSetImageRGBA, (int elementId, int width, int height, const unsigned char* pixelsPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el || el.tagName !== "CANVAS") return;
	if (width <= 0 || height <= 0 || !pixelsPtr) {
		el.width = 1;
		el.height = 1;
		var clearCtx = el.getContext("2d");
		if (clearCtx) clearCtx.clearRect(0, 0, 1, 1);
		return;
	}
	el.width = width;
	el.height = height;
	var ctx = el.getContext("2d");
	if (!ctx) return;
	var byteLen = width * height * 4;
	var copy = new Uint8ClampedArray(HEAPU8.subarray(pixelsPtr, pixelsPtr + byteLen));
	ctx.putImageData(new ImageData(copy, width, height), 0, 0);
});

EM_JS(void, btrcJsElementSetIframeSrcDoc, (int elementId, const char* htmlPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el) {
		el.setAttribute("sandbox", "allow-scripts");
		el.srcdoc = UTF8ToString(htmlPtr);
	}
});

EM_JS(void, btrcJsElementSetIframeAllowedOrigins, (int elementId, const char* packedPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var packed = UTF8ToString(packedPtr);
	var list = [];
	if (packed) {
		var parts = packed.split("\n");
		for (var i = 0; i < parts.length; i++) {
			var s = parts[i].trim().toLowerCase();
			if (s) list.push(s);
		}
	}
	window.__btrcWebDom.iframeOrigins[elementId] = list;
});

EM_JS(void, btrcJsElementPostIframeMessage, (int elementId, const char* jsonPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return;
	}
	var el = window.__btrcWebDom.nodes[elementId];
	if (el && el.contentWindow) {
		var allow = window.__btrcWebDom.iframeOrigins[elementId] || [];
		var target = (el.src && allow.length === 1) ? allow[0] : "*";
		el.contentWindow.postMessage(UTF8ToString(jsonPtr), target);
	}
});

/* The run loop's wait: resolves on the next event the page queues for the
 * program (btrcJsWakeWaiter), or after timeoutMs when it is not negative.
 * Returns 1 when an event woke it, 0 on the timeout and -1 at once outside
 * a page, where no event can come. */
EM_ASYNC_JS(int, btrcJsWaitForEvents, (double timeoutMs), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return -1;
	var w = window.__btrcWebDom;
	if (w.eventsPending) {
		w.eventsPending = false;
		return 1;
	}
	return await new Promise(function(resolve) {
		var timer = 0;
		w.eventWaiter = function() {
			if (timer) window.clearTimeout(timer);
			w.eventWaiter = null;
			resolve(1);
		};
		if (timeoutMs >= 0) {
			timer = window.setTimeout(function() {
				w.eventWaiter = null;
				resolve(0);
			}, timeoutMs);
		}
	});
});

/* Wakes the run loop's wait, or tells the next wait not to sleep. */
EM_JS(void, btrcJsWakeWaiter, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.eventWaiter) {
		w.eventWaiter();
	} else {
		w.eventsPending = true;
	}
});

EM_JS(void, btrcJsScheduleWakeAt, (double delayMs), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (delayMs < 0) {
		if (w.wakeTimerId) {
			window.clearTimeout(w.wakeTimerId);
			w.wakeTimerId = 0;
			w.wakeDeadlineMs = 0;
		}
		return;
	}
	var clamped = delayMs > 0 ? delayMs : 0;
	var nowMs = (typeof performance !== "undefined" && performance.now) ? performance.now() : Date.now();
	var targetMs = nowMs + clamped;
	if (w.wakeTimerId && w.wakeDeadlineMs > 0 && w.wakeDeadlineMs <= targetMs + 0.5) {
		return;
	}
	if (w.wakeTimerId) {
		window.clearTimeout(w.wakeTimerId);
		w.wakeTimerId = 0;
	}
	w.wakeDeadlineMs = targetMs;
	w.wakeTimerId = window.setTimeout(function() {
		w.wakeTimerId = 0;
		w.wakeDeadlineMs = 0;
		w.pushEvent(2, 0, 0, 0, 0, 0, 0, 0, w.modifiers || 0, 0, 0, "");
	}, Math.ceil(clamped));
});

EM_JS(void, btrcJsClipboardWrite, (const char* textPtr), {
	var text = UTF8ToString(textPtr);
	if (typeof window !== "undefined" && window.__btrcWebDom) {
		window.__btrcWebDom.clipboard = text;
	}
	if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
		navigator.clipboard.writeText(text).catch(function() {});
	}
});

EM_JS(void, btrcJsAlert, (const char* titlePtr, const char* msgPtr), {
	if (typeof window !== "undefined" && typeof window.alert === "function") {
		var title = UTF8ToString(titlePtr);
		var message = UTF8ToString(msgPtr);
		window.alert(title ? (title + "\n\n" + message) : message);
	}
});

EM_JS(void, btrcJsWindowSetBatchActive, (int windowId, int active), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	var el = w.nodes[windowId];
	if (!el) return;
	el.style.contain = active ? "layout style" : "";
});

EM_ASYNC_JS(int, btrcJsConfirmButtons, (const char* titlePtr, const char* msgPtr, const char* packedPtr, int count), {
	var title = UTF8ToString(titlePtr);
	var message = UTF8ToString(msgPtr);
	var packed = UTF8ToString(packedPtr);
	var labels = (count > 0 && packed) ? packed.split("\x1f").slice(0, count) : ["OK"];
	if (typeof document === "undefined" || !document.body) {
		if (typeof window !== "undefined" && typeof window.confirm === "function") {
			return window.confirm(title ? (title + "\n\n" + message) : message) ? 0 : (labels.length > 1 ? 1 : -1);
		}
		return -1;
	}
	return await new Promise(function(resolve) {
		var resolved = false;
		var finish = function(idx) {
			if (resolved) return;
			resolved = true;
			if (dlg.open) dlg.close();
			if (dlg.parentNode) dlg.parentNode.removeChild(dlg);
			resolve(idx);
		};
		var dlg = document.createElement("dialog");
		dlg.className = "btrc-sheet";
		dlg.style.padding = "18px 20px";
		dlg.style.minWidth = "300px";
		dlg.style.maxWidth = "460px";
		dlg.style.fontFamily = "system-ui,-apple-system,sans-serif";
		if (title) {
			var h = document.createElement("div");
			h.textContent = title;
			h.style.fontWeight = "600";
			h.style.fontSize = "15px";
			h.style.marginBottom = "8px";
			dlg.appendChild(h);
		}
		if (message) {
			var p = document.createElement("div");
			p.textContent = message;
			p.style.fontSize = "13px";
			p.style.marginBottom = "16px";
			p.style.whiteSpace = "pre-wrap";
			dlg.appendChild(p);
		}
		var row = document.createElement("div");
		row.style.display = "flex";
		row.style.justifyContent = "flex-end";
		row.style.gap = "8px";
		for (var i = labels.length - 1; i >= 0; i--) {
			(function(idx) {
				var btn = document.createElement("button");
				btn.type = "button";
				btn.textContent = labels[idx];
				btn.style.padding = "6px 14px";
				btn.style.borderRadius = "6px";
				btn.style.border = "1px solid var(--btrc-border,#c8c8cc)";
				btn.style.cursor = "pointer";
				if (idx === 0) {
					btn.style.background = "var(--btrc-accent,#0a84ff)";
					btn.style.color = "#fff";
					btn.style.borderColor = "transparent";
				}
				btn.addEventListener("click", function() { finish(idx); });
				row.appendChild(btn);
			})(i);
		}
		dlg.appendChild(row);
		dlg.addEventListener("cancel", function(ev) { ev.preventDefault(); finish(-1); });
		document.body.appendChild(dlg);
		if (typeof dlg.showModal === "function") dlg.showModal();
		else dlg.setAttribute("open", "");
	});
});

EM_ASYNC_JS(int, btrcJsPrompt, (const char* titlePtr, const char* msgPtr, const char* defPtr, const char* phPtr, const char* okPtr, const char* cancelPtr), {
	var title = UTF8ToString(titlePtr);
	var message = UTF8ToString(msgPtr);
	var defVal = UTF8ToString(defPtr);
	var phVal = UTF8ToString(phPtr);
	var okLabel = UTF8ToString(okPtr) || "OK";
	var cancelLabel = UTF8ToString(cancelPtr) || "Cancel";
	var w = (typeof window !== "undefined") ? window.__btrcWebDom : null;
	if (typeof document === "undefined" || !document.body) {
		if (typeof window !== "undefined" && typeof window.prompt === "function") {
			var entered = window.prompt(title ? (title + "\n\n" + message) : message, defVal);
			if (entered === null) return 0;
			if (w && w.writeScratch) w.writeScratch(entered, false);
			return 1;
		}
		return 0;
	}
	return await new Promise(function(resolve) {
		var resolved = false;
		var finish = function(ok, text) {
			if (resolved) return;
			resolved = true;
			if (dlg.open) dlg.close();
			if (dlg.parentNode) dlg.parentNode.removeChild(dlg);
			if (ok && w && w.writeScratch) w.writeScratch(text || "", false);
			resolve(ok ? 1 : 0);
		};
		var dlg = document.createElement("dialog");
		dlg.className = "btrc-sheet";
		dlg.style.padding = "18px 20px";
		dlg.style.minWidth = "320px";
		dlg.style.maxWidth = "460px";
		dlg.style.fontFamily = "system-ui,-apple-system,sans-serif";
		if (title) {
			var h = document.createElement("div");
			h.textContent = title;
			h.style.fontWeight = "600";
			h.style.fontSize = "15px";
			h.style.marginBottom = "8px";
			dlg.appendChild(h);
		}
		if (message) {
			var p = document.createElement("div");
			p.textContent = message;
			p.style.fontSize = "13px";
			p.style.marginBottom = "12px";
			p.style.whiteSpace = "pre-wrap";
			dlg.appendChild(p);
		}
		var input = document.createElement("input");
		input.type = "text";
		input.value = defVal;
		if (phVal) input.placeholder = phVal;
		input.style.width = "100%";
		input.style.boxSizing = "border-box";
		input.style.padding = "6px 10px";
		input.style.marginBottom = "16px";
		input.style.borderRadius = "6px";
		input.style.border = "1px solid var(--btrc-border,#c8c8cc)";
		input.addEventListener("keydown", function(ev) {
			if (ev.key === "Enter") { ev.preventDefault(); finish(true, input.value); }
		});
		dlg.appendChild(input);
		var row = document.createElement("div");
		row.style.display = "flex";
		row.style.justifyContent = "flex-end";
		row.style.gap = "8px";
		var cancelBtn = document.createElement("button");
		cancelBtn.type = "button";
		cancelBtn.textContent = cancelLabel;
		cancelBtn.style.padding = "6px 14px";
		cancelBtn.style.borderRadius = "6px";
		cancelBtn.style.border = "1px solid var(--btrc-border,#c8c8cc)";
		cancelBtn.addEventListener("click", function() { finish(false, ""); });
		var okBtn = document.createElement("button");
		okBtn.type = "button";
		okBtn.textContent = okLabel;
		okBtn.style.padding = "6px 14px";
		okBtn.style.borderRadius = "6px";
		okBtn.style.border = "none";
		okBtn.style.background = "var(--btrc-accent,#0a84ff)";
		okBtn.style.color = "#fff";
		okBtn.addEventListener("click", function() { finish(true, input.value); });
		row.appendChild(cancelBtn);
		row.appendChild(okBtn);
		dlg.appendChild(row);
		dlg.addEventListener("cancel", function(ev) { ev.preventDefault(); finish(false, ""); });
		document.body.appendChild(dlg);
		if (typeof dlg.showModal === "function") dlg.showModal();
		else dlg.setAttribute("open", "");
		input.focus();
		input.select();
	});
});

EM_JS(int, btrcJsConfirm, (const char* titlePtr, const char* msgPtr), {
	if (typeof window !== "undefined" && typeof window.confirm === "function") {
		var title = UTF8ToString(titlePtr);
		var message = UTF8ToString(msgPtr);
		return window.confirm(title ? (title + "\n\n" + message) : message) ? 0 : 1;
	}
	return -1;
});

EM_JS(void, btrcJsMenuCreate, (int menuId, int isBar), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	window.__btrcWebDom.menus[menuId] = { isBar: !!isBar, items: [] };
});

EM_JS(void, btrcJsMenuAddItem, (int menuId, int parentRow, int kind, int actionId, const char* titlePtr, int enabled, int checked, const char* shortcutPtr, int standardAction), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var m = window.__btrcWebDom.menus[menuId];
	if (!m) return;
	m.items.push({
		parentRow: parentRow,
		kind: kind,
		actionId: actionId,
		title: UTF8ToString(titlePtr),
		enabled: !!enabled,
		checked: !!checked,
		shortcut: UTF8ToString(shortcutPtr),
		standardAction: standardAction
	});
});

EM_JS(void, btrcJsMenuInstallBar, (int menuId), {
	if (typeof window !== "undefined" && window.__btrcWebDom && window.__btrcWebDom.renderMenuBar) {
		window.__btrcWebDom.renderMenuBar(menuId);
	}
});

EM_JS(void, btrcJsMenuShowContext, (int menuId, int anchorId, double x, double y), {
	if (typeof window !== "undefined" && window.__btrcWebDom && window.__btrcWebDom.showContextMenu) {
		window.__btrcWebDom.showContextMenu(menuId, anchorId, x, y);
	}
});

EM_JS(void, btrcJsMenuDismiss, (int menuId), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var w = window.__btrcWebDom;
	if (w.menuBarId === menuId) {
		w.closeAllPopups(false);
		if (w.menuBarEl && w.menuBarEl.parentNode) w.menuBarEl.parentNode.removeChild(w.menuBarEl);
		w.menuBarEl = null;
		w.menuBarId = 0;
	}
	if (w.contextMenuId === menuId) {
		w.closeAllPopups(false);
	}
});

EM_JS(void, btrcJsMenuDestroy, (int menuId), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	delete window.__btrcWebDom.menus[menuId];
});

EM_JS(int, btrcJsPerformStandardEdit, (int action), {
	if (typeof document === "undefined") return 0;
	var el = document.activeElement;
	var isEditable = el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA");
	if (action === 4) {
		if (isEditable && typeof el.select === "function") { el.select(); return 1; }
		if (typeof document.execCommand === "function") return document.execCommand("selectAll") ? 1 : 0;
		return 0;
	}
	var cmd = action === 1 ? "cut" : (action === 2 ? "copy" : (action === 3 ? "paste" : ""));
	if (!cmd) return 0;
	if (action === 3 && isEditable && typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.readText) {
		navigator.clipboard.readText().then(function(txt) {
			var s = el.selectionStart || 0, e = el.selectionEnd || 0;
			el.value = el.value.slice(0, s) + txt + el.value.slice(e);
			el.selectionStart = el.selectionEnd = s + txt.length;
			el.dispatchEvent(new Event("input", { bubbles: true }));
		}).catch(function() {});
		return 1;
	}
	if (typeof document.execCommand === "function" && document.execCommand(cmd)) return 1;
	if ((action === 1 || action === 2) && isEditable) {
		var start = el.selectionStart || 0, end = el.selectionEnd || 0;
		var slice = el.value.slice(start, end);
		if (window.__btrcWebDom) window.__btrcWebDom.clipboard = slice;
		if (typeof navigator !== "undefined" && navigator.clipboard && navigator.clipboard.writeText) {
			navigator.clipboard.writeText(slice).catch(function() {});
		}
		if (action === 1 && end > start) {
			el.value = el.value.slice(0, start) + el.value.slice(end);
			el.selectionStart = el.selectionEnd = start;
			el.dispatchEvent(new Event("input", { bubbles: true }));
		}
		return 1;
	}
	return 0;
});

EM_ASYNC_JS(int, btrcJsChooseFileSync, (int requestId, int mode, const char* defaultNamePtr, const char* filtersPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.pickFiles) {
		return 4;
	}
	var w = window.__btrcWebDom;
	var res = await w.pickFiles(mode, UTF8ToString(defaultNamePtr), UTF8ToString(filtersPtr));
	w.writeScratch((res.paths || []).join("\n"), false);
	w.writeScratch(res.error || "", true);
	if (typeof Module !== "undefined" && Module._btrcWebDomPickerFinishFromJs) {
		Module._btrcWebDomPickerFinishFromJs(requestId, (mode === 3 || mode === 4) ? 1 : 0, 0, res.state | 0);
	}
	return res.state | 0;
});

EM_ASYNC_JS(int, btrcJsChooseDirectorySync, (int requestId), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.pickDirectory) {
		return 4;
	}
	var w = window.__btrcWebDom;
	var res = await w.pickDirectory();
	w.writeScratch((res.paths || []).join("\n"), false);
	w.writeScratch(res.error || "", true);
	if (typeof Module !== "undefined" && Module._btrcWebDomPickerFinishFromJs) {
		Module._btrcWebDomPickerFinishFromJs(requestId, 1, 0, res.state | 0);
	}
	return res.state | 0;
});

EM_JS(void, btrcJsChooseFileAsync, (int requestId, int mode, const char* defaultNamePtr, const char* filtersPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.pickFiles) {
		return;
	}
	var w = window.__btrcWebDom;
	var defaultName = UTF8ToString(defaultNamePtr);
	var filters = UTF8ToString(filtersPtr);
	var isDir = (mode === 3 || mode === 4) ? 1 : 0;
	w.pickFiles(mode, defaultName, filters).then(function(res) {
		w.writeScratch((res.paths || []).join("\n"), false);
		w.writeScratch(res.error || "", true);
		if (typeof Module !== "undefined" && Module._btrcWebDomPickerFinishFromJs) {
			Module._btrcWebDomPickerFinishFromJs(requestId, isDir, 1, res.state | 0);
		}
	});
});

EM_JS(void, btrcJsChooseDirectoryAsync, (int requestId), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.pickDirectory) {
		return;
	}
	var w = window.__btrcWebDom;
	w.pickDirectory().then(function(res) {
		w.writeScratch((res.paths || []).join("\n"), false);
		w.writeScratch(res.error || "", true);
		if (typeof Module !== "undefined" && Module._btrcWebDomPickerFinishFromJs) {
			Module._btrcWebDomPickerFinishFromJs(requestId, 1, 1, res.state | 0);
		}
	});
});

EM_JS(int, btrcJsDownloadFile, (const char* pathPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.flushDownload) {
		return 0;
	}
	return window.__btrcWebDom.flushDownload(UTF8ToString(pathPtr)) ? 1 : 0;
});

EM_JS(int, btrcJsMeasureText, (const char* textPtr, double pixelSize, int weight, int lineHeight, int* outW, int* outH), {
	if (typeof document === "undefined" && typeof OffscreenCanvas === "undefined") return 0;
	var canvas = typeof OffscreenCanvas !== "undefined" ? new OffscreenCanvas(1, 1) : document.createElement("canvas");
	var ctx = canvas.getContext("2d");
	if (!ctx) return 0;
	var text = UTF8ToString(textPtr);
	ctx.font = weight + " " + pixelSize + "px system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", Roboto, sans-serif";
	var m = ctx.measureText(text);
	var left = Math.max(0, m.actualBoundingBoxLeft || 0);
	var right = Math.max(m.width || 0, m.actualBoundingBoxRight || 0);
	var ascent = m.actualBoundingBoxAscent || pixelSize * 0.8;
	var descent = m.actualBoundingBoxDescent || pixelSize * 0.2;
	var w = Math.max(1, Math.min(4096, Math.ceil(left + right)));
	var h = Math.max(lineHeight > 0 ? lineHeight : 1, Math.min(4096, Math.ceil(ascent + descent)));
	HEAP32[outW >> 2] = w;
	HEAP32[outH >> 2] = h;
	return 1;
});

EM_JS(int, btrcJsRasterizeTextInto, (const char* textPtr, double pixelSize, int weight, int width, int height, unsigned char* dstPtr), {
	if (typeof document === "undefined" && typeof OffscreenCanvas === "undefined") return 0;
	var canvas = typeof OffscreenCanvas !== "undefined" ? new OffscreenCanvas(width, height) : document.createElement("canvas");
	canvas.width = width;
	canvas.height = height;
	var ctx = canvas.getContext("2d", { willReadFrequently: true });
	if (!ctx) return 0;
	var text = UTF8ToString(textPtr);
	ctx.clearRect(0, 0, width, height);
	ctx.font = weight + " " + pixelSize + "px system-ui, -apple-system, BlinkMacSystemFont, \"Segoe UI\", Roboto, sans-serif";
	var m = ctx.measureText(text);
	var left = Math.max(0, m.actualBoundingBoxLeft || 0);
	var ascent = m.actualBoundingBoxAscent || pixelSize * 0.8;
	var descent = m.actualBoundingBoxDescent || pixelSize * 0.2;
	var baselineY = Math.round((height - (ascent + descent)) * 0.5 + ascent);
	ctx.fillStyle = "#ffffff";
	ctx.textBaseline = "alphabetic";
	ctx.fillText(text, Math.ceil(left), baselineY);
	var src = ctx.getImageData(0, 0, width, height).data;
	var pixels = width * height;
	for (var i = 0; i < pixels; i++) {
		var off = dstPtr + (i * 4);
		HEAPU8[off] = 255;
		HEAPU8[off + 1] = 255;
		HEAPU8[off + 2] = 255;
		HEAPU8[off + 3] = src[(i * 4) + 3];
	}
	return 1;
});

EM_JS(void, btrcJsCaptureSetLayer, (int elementId, int width, int height, const unsigned char* pixelsPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	var len = width * height * 4;
	window.__btrcWebDom.captureLayers[elementId] = {
		width: width,
		height: height,
		pixels: new Uint8Array(HEAPU8.subarray(pixelsPtr, pixelsPtr + len))
	};
});

EM_JS(void, btrcJsCaptureClearLayers, (void), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return;
	window.__btrcWebDom.captureLayers = Object.create(null);
});

EM_JS(int, btrcJsCaptureMeasure, (int elementId, double fallbackW, double fallbackH, int* outW, int* outH), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return 0;
	var el = window.__btrcWebDom.nodes[elementId];
	if (!el) return 0;
	var dpr = window.devicePixelRatio || 1.0;
	var r = el.getBoundingClientRect ? el.getBoundingClientRect() : { width: 0, height: 0 };
	var lw = r.width > 0 ? r.width : (fallbackW > 0 ? fallbackW : 1);
	var lh = r.height > 0 ? r.height : (fallbackH > 0 ? fallbackH : 1);
	var pw = Math.max(1, Math.min(4096, Math.ceil(lw * dpr)));
	var ph = Math.max(1, Math.min(4096, Math.ceil(lh * dpr)));
	HEAP32[outW >> 2] = pw;
	HEAP32[outH >> 2] = ph;
	return 1;
});

EM_JS(int, btrcJsCaptureRenderInto, (int elementId, int pxW, int pxH, unsigned char* dstPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom || !window.__btrcWebDom.paintDomTree) return 0;
	var w = window.__btrcWebDom;
	var el = w.nodes[elementId];
	if (!el) return 0;
	var canvas = document.createElement("canvas");
	canvas.width = pxW;
	canvas.height = pxH;
	var ctx = canvas.getContext("2d", { willReadFrequently: true });
	if (!ctx) return 0;
	var dpr = window.devicePixelRatio || 1.0;
	var r = el.getBoundingClientRect ? el.getBoundingClientRect() : { left: 0, top: 0, width: pxW / dpr, height: pxH / dpr };
	ctx.scale(dpr, dpr);
	w.paintDomTree(ctx, el, r, dpr);
	var data = ctx.getImageData(0, 0, pxW, pxH).data;
	HEAPU8.set(data, dstPtr);
	return 1;
});

EM_JS(int, btrcJsCanvasConfigureWebGPU, (int elementId, int pixelWidth, int pixelHeight, int hdr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) {
		return 0;
	}
	var canvas = window.__btrcWebDom.nodes[elementId];
	if (!canvas) {
		return 0;
	}
	var wantWidth = pixelWidth > 0 ? pixelWidth : 1;
	var wantHeight = pixelHeight > 0 ? pixelHeight : 1;
	if (canvas.width !== wantWidth) { canvas.width = wantWidth; }
	if (canvas.height !== wantHeight) { canvas.height = wantHeight; }
	if (canvas.dataset.btrcCanvasMode !== "2d" && typeof navigator !== "undefined" && navigator.gpu) {
		var ctx = canvas.getContext("webgpu");
		if (ctx) {
			canvas.dataset.btrcWebgpuHdr = hdr ? "1" : "0";
			canvas.dataset.btrcCanvasMode = "webgpu";
			return 2;
		}
	}
	var ctx2d = canvas.getContext("2d");
	if (!ctx2d) {
		return 0;
	}
	canvas.dataset.btrcWebgpuHdr = "0";
	canvas.dataset.btrcCanvasMode = "2d";
	return 1;
});

EM_JS(int, btrcJsCanvasUse2D, (int elementId), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return 0;
	var canvas = window.__btrcWebDom.nodes[elementId];
	if (!canvas || canvas.tagName !== "CANVAS" || canvas.dataset.btrcCanvasMode === "webgpu") return 0;
	if (!canvas.getContext("2d")) return 0;
	canvas.dataset.btrcCanvasMode = "2d";
	return 1;
});

EM_JS(int, btrcJsCanvasClearRGBA, (int elementId, int r, int g, int b, int a), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return 0;
	var canvas = window.__btrcWebDom.nodes[elementId];
	if (!canvas || canvas.tagName !== "CANVAS") return 0;
	var ctx = canvas.getContext("2d");
	if (!ctx) return 1;
	ctx.clearRect(0, 0, canvas.width, canvas.height);
	ctx.fillStyle = "rgba(" + r + "," + g + "," + b + "," + (a / 255.0) + ")";
	ctx.fillRect(0, 0, canvas.width, canvas.height);
	return 1;
});

EM_JS(int, btrcJsCanvasPresentRGBA, (int elementId, int width, int height, const unsigned char* pixelsPtr), {
	if (typeof window === "undefined" || !window.__btrcWebDom) return 0;
	var canvas = window.__btrcWebDom.nodes[elementId];
	if (!canvas || canvas.tagName !== "CANVAS" || width <= 0 || height <= 0 || !pixelsPtr) return 0;
	canvas.width = width;
	canvas.height = height;
	var ctx = canvas.getContext("2d");
	if (!ctx) return 0;
	var copy = new Uint8ClampedArray(HEAPU8.subarray(pixelsPtr, pixelsPtr + width * height * 4));
	ctx.putImageData(new ImageData(copy, width, height), 0, 0);
	return 1;
});

EM_JS(int, btrcJsCanvasSupportsHDR, (void), {
	if (typeof window !== "undefined" && typeof window.matchMedia === "function") {
		return window.matchMedia("(dynamic-range: high)").matches ? 1 : 0;
	}
	return 0;
});

EM_JS(double, btrcJsWebLinearMemoryMb, (void), {
	if (typeof HEAP8 !== "undefined" && HEAP8 && HEAP8.buffer) {
		return HEAP8.buffer.byteLength / 1048576.0;
	}
	if (typeof wasmMemory !== "undefined" && wasmMemory && wasmMemory.buffer) {
		return wasmMemory.buffer.byteLength / 1048576.0;
	}
	return 0.0;
});

EM_JS(void, btrcJsDriverInstall, (void), {
	if (typeof window === "undefined") return;
	window.__btrcDriver = {
		send: function(jsonRpc) {
			var text = (typeof jsonRpc === "string") ? jsonRpc : JSON.stringify(jsonRpc);
			if (typeof Module === "undefined" || !Module._btrcWebDriverHandleJs) {
				return JSON.stringify({ok: false, error: "btrc web driver unavailable"});
			}
			var te = (typeof TextEncoder !== "undefined") ? new TextEncoder() : null;
			var bytes = te ? te.encode(text) : null;
			var len = bytes ? bytes.length : text.length;
			var ptr = Module._malloc(len + 1);
			if (!ptr) return JSON.stringify({ok: false, error: "out of memory"});
			if (bytes && typeof HEAPU8 !== "undefined") {
				HEAPU8.set(bytes, ptr);
				HEAPU8[ptr + len] = 0;
			} else if (typeof stringToUTF8 === "function") {
				stringToUTF8(text, ptr, len + 1);
			}
			var respPtr = Module._btrcWebDriverHandleJs(ptr);
			Module._free(ptr);
			return respPtr ? UTF8ToString(respPtr) : JSON.stringify({ok: false, error: "empty response"});
		}
	};
});

EM_JS(void, btrcJsDriverUninstall, (void), {
	if (typeof window !== "undefined" && window.__btrcDriver) {
		delete window.__btrcDriver;
	}
});

EM_JS(int, btrcJsModeSupported, (int mode), {
	if (typeof window === "undefined" || typeof document === "undefined") return 0;
	if (!window.__btrcWebDom || !window.__btrcWebDom.modes) return 0;
	var fullscreen = !!(document.fullscreenEnabled || document.webkitFullscreenEnabled);
	if (mode === 0) return fullscreen ? 1 : 0;
	if (mode === 1) {
		if (typeof Element === "undefined" || typeof Element.prototype.requestPointerLock !== "function") return 0;
		return typeof document.exitPointerLock === "function" ? 1 : 0;
	}
	if (typeof navigator === "undefined" || !navigator.keyboard) return 0;
	if (typeof navigator.keyboard.lock !== "function" || typeof navigator.keyboard.unlock !== "function") return 0;
	return fullscreen ? 1 : 0;
});

/* Ask the browser to turn a mode on for a window: 1 when the request went
 * out, 0 when it could not be made. The answer is a full-screen or
 * pointer-lock change event, a granted keyboard lock, or a failure told
 * under the request's serial. A pointer lock is asked for without pointer
 * acceleration first, and again as an ordinary lock when the browser says it
 * cannot do that. A keyboard lock is not asked for while the document has no
 * focus, because the keys would not reach the page. */
EM_JS(int, btrcJsModeEnter, (int mode, int windowId, int serial), {
	var w = (typeof window !== "undefined") ? window.__btrcWebDom : null;
	var el = (w && w.modes) ? w.nodes[windowId] : null;
	if (!el) return 0;
	var m = w.modes;
	var p = null;
	try {
		if (mode === 0) {
			var ask = el.requestFullscreen || el.webkitRequestFullscreen;
			if (!ask) return 0;
			p = ask.call(el);
		} else if (mode === 1) {
			if (!el.requestPointerLock) return 0;
			p = el.requestPointerLock({ unadjustedMovement: true });
			if (p && p.then) {
				p = p.catch(function(err) {
					if (!err || err.name !== "NotSupportedError") throw err;
					return el.requestPointerLock();
				});
			}
		} else {
			if (typeof navigator === "undefined" || !navigator.keyboard || !navigator.keyboard.lock || !m.focused()) return 0;
			p = navigator.keyboard.lock();
		}
	} catch (err) {
		return 0;
	}
	var promised = !!(p && p.then);
	if (mode === 2 && !promised) return 0;
	m.serial[mode] = serial;
	m.byPromise[mode] = promised;
	if (promised) {
		p.then(function() {
			if (mode === 2) m.tell("_btrcWebDomModeGrantedFromJs", mode, serial);
		}, function() {
			m.tell("_btrcWebDomModeFailedFromJs", mode, serial);
		});
	}
	return 1;
});

/* Ask the browser to turn a mode off for a window that holds it. A full
 * screen or pointer lock that this window's root element no longer holds is
 * left alone and told as a failed exit, so the request does not wait for an
 * answer that never comes: the change event already on its way says what
 * happened. An exit that fails is told under the serial, when it has one. */
EM_JS(void, btrcJsModeLeave, (int mode, int windowId, int serial), {
	var w = (typeof window !== "undefined") ? window.__btrcWebDom : null;
	if (!w || !w.modes || typeof document === "undefined") return;
	var m = w.modes;
	var el = w.nodes[windowId];
	function failed() {
		if (serial) m.tell("_btrcWebDomModeFailedFromJs", mode, serial);
	}
	try {
		if (mode === 0) {
			if (!el || m.fullscreenElement() !== el) { failed(); return; }
			var leave = document.exitFullscreen || document.webkitExitFullscreen;
			var p = leave.call(document);
			if (p && p.then) p.then(function() {}, failed);
		} else if (mode === 1) {
			if (!el || document.pointerLockElement !== el) { failed(); return; }
			m.leaving = true;
			document.exitPointerLock();
		} else if (typeof navigator !== "undefined" && navigator.keyboard && navigator.keyboard.unlock) {
			navigator.keyboard.unlock();
		}
	} catch (err) {
		failed();
	}
});

/* Draw the element's cursor from RGBA pixels. At scale 1 the image is the
 * cursor. At another scale the image goes into image-set() with its
 * resolution, so the browser draws it width / scale CSS pixels wide from all
 * of its pixels; a browser that takes neither spelling of image-set() gets
 * the image resampled to that size. The standard cursor follows as the
 * keyword CSS requires after an image. 1 when the browser took a value. */
EM_JS(int, btrcJsElementSetPixelCursor, (int elementId, const unsigned char* pixelsPtr, int width, int height, int drawnWidth, int drawnHeight, int hotX, int hotY, int drawnHotX, int drawnHotY, double scale, const char* fallbackPtr), {
	var w = (typeof window !== "undefined") ? window.__btrcWebDom : null;
	var el = w ? w.nodes[elementId] : null;
	if (!el || typeof document === "undefined") return 0;
	var fallback = UTF8ToString(fallbackPtr);
	var canvas = document.createElement("canvas");
	canvas.width = width;
	canvas.height = height;
	var ctx = canvas.getContext("2d");
	if (!ctx) return 0;
	var copy = new Uint8ClampedArray(HEAPU8.subarray(pixelsPtr, pixelsPtr + width * height * 4));
	ctx.putImageData(new ImageData(copy, width, height), 0, 0);
	var url = canvas.toDataURL("image/png");
	function take(value) {
		el.style.cursor = "";
		el.style.cursor = value;
		return !!el.style.cursor;
	}
	if (scale === 1) {
		return take("url(\"" + url + "\") " + hotX + " " + hotY + ", " + fallback) ? 1 : 0;
	}
	var tail = "(url(\"" + url + "\") " + scale + "x) " + drawnHotX + " " + drawnHotY + ", " + fallback;
	if (take("image-set" + tail) || take("-webkit-image-set" + tail)) return 1;
	var small = document.createElement("canvas");
	small.width = drawnWidth;
	small.height = drawnHeight;
	var smallCtx = small.getContext("2d");
	if (!smallCtx) return 0;
	smallCtx.drawImage(canvas, 0, 0, drawnWidth, drawnHeight);
	return take("url(\"" + small.toDataURL("image/png") + "\") " + drawnHotX + " " + drawnHotY + ", " + fallback) ? 1 : 0;
});

#else /* !__EMSCRIPTEN__ : host C11 deterministic bitmap text rasterizer & software compositor */

static int btrcWebDomCeilPositive(double value) {
	if (value <= 0.0) {
		return 0;
	}
	int truncated = (int)value;
	return ((double)truncated < value) ? (truncated + 1) : truncated;
}

/* Compact 5x7 glyph masks for printable ASCII 0x20..0x7E (5 MSBs used in low 5 bits). */
static const uint8_t kHostGlyph5x7[95][7] = {
	{0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00}, /* ' ' */
	{0x04, 0x04, 0x04, 0x04, 0x04, 0x00, 0x04}, /* '!' */
	{0x0A, 0x0A, 0x0A, 0x00, 0x00, 0x00, 0x00}, /* '"' */
	{0x0A, 0x1F, 0x0A, 0x0A, 0x1F, 0x0A, 0x00}, /* '#' */
	{0x04, 0x0F, 0x14, 0x0E, 0x05, 0x1E, 0x04}, /* '$' */
	{0x18, 0x19, 0x02, 0x04, 0x08, 0x13, 0x03}, /* '%' */
	{0x0C, 0x12, 0x14, 0x08, 0x15, 0x12, 0x0D}, /* '&' */
	{0x04, 0x04, 0x08, 0x00, 0x00, 0x00, 0x00}, /* ''' */
	{0x02, 0x04, 0x08, 0x08, 0x08, 0x04, 0x02}, /* '(' */
	{0x08, 0x04, 0x02, 0x02, 0x02, 0x04, 0x08}, /* ')' */
	{0x00, 0x04, 0x15, 0x0E, 0x15, 0x04, 0x00}, /* '*' */
	{0x00, 0x04, 0x04, 0x1F, 0x04, 0x04, 0x00}, /* '+' */
	{0x00, 0x00, 0x00, 0x00, 0x04, 0x04, 0x08}, /* ',' */
	{0x00, 0x00, 0x00, 0x1F, 0x00, 0x00, 0x00}, /* '-' */
	{0x00, 0x00, 0x00, 0x00, 0x00, 0x06, 0x06}, /* '.' */
	{0x01, 0x02, 0x02, 0x04, 0x08, 0x08, 0x10}, /* '/' */
	{0x0E, 0x11, 0x13, 0x15, 0x19, 0x11, 0x0E}, /* '0' */
	{0x04, 0x0C, 0x04, 0x04, 0x04, 0x04, 0x0E}, /* '1' */
	{0x0E, 0x11, 0x01, 0x06, 0x08, 0x10, 0x1F}, /* '2' */
	{0x1F, 0x02, 0x04, 0x06, 0x01, 0x11, 0x0E}, /* '3' */
	{0x02, 0x06, 0x0A, 0x12, 0x1F, 0x02, 0x02}, /* '4' */
	{0x1F, 0x10, 0x1E, 0x01, 0x01, 0x11, 0x0E}, /* '5' */
	{0x06, 0x08, 0x10, 0x1E, 0x11, 0x11, 0x0E}, /* '6' */
	{0x1F, 0x01, 0x02, 0x04, 0x08, 0x08, 0x08}, /* '7' */
	{0x0E, 0x11, 0x11, 0x0E, 0x11, 0x11, 0x0E}, /* '8' */
	{0x0E, 0x11, 0x11, 0x0F, 0x01, 0x02, 0x0C}, /* '9' */
	{0x00, 0x06, 0x06, 0x00, 0x06, 0x06, 0x00}, /* ':' */
	{0x00, 0x06, 0x06, 0x00, 0x06, 0x04, 0x08}, /* ';' */
	{0x02, 0x04, 0x08, 0x10, 0x08, 0x04, 0x02}, /* '<' */
	{0x00, 0x00, 0x1F, 0x00, 0x1F, 0x00, 0x00}, /* '=' */
	{0x08, 0x04, 0x02, 0x01, 0x02, 0x04, 0x08}, /* '>' */
	{0x0E, 0x11, 0x01, 0x02, 0x04, 0x00, 0x04}, /* '?' */
	{0x0E, 0x11, 0x17, 0x15, 0x17, 0x10, 0x0E}, /* '@' */
	{0x0E, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11}, /* 'A' */
	{0x1E, 0x11, 0x11, 0x1E, 0x11, 0x11, 0x1E}, /* 'B' */
	{0x0E, 0x11, 0x10, 0x10, 0x10, 0x11, 0x0E}, /* 'C' */
	{0x1C, 0x12, 0x11, 0x11, 0x11, 0x12, 0x1C}, /* 'D' */
	{0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x1F}, /* 'E' */
	{0x1F, 0x10, 0x10, 0x1E, 0x10, 0x10, 0x10}, /* 'F' */
	{0x0E, 0x11, 0x10, 0x17, 0x11, 0x11, 0x0F}, /* 'G' */
	{0x11, 0x11, 0x11, 0x1F, 0x11, 0x11, 0x11}, /* 'H' */
	{0x0E, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E}, /* 'I' */
	{0x07, 0x02, 0x02, 0x02, 0x02, 0x12, 0x0C}, /* 'J' */
	{0x11, 0x12, 0x14, 0x18, 0x14, 0x12, 0x11}, /* 'K' */
	{0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x1F}, /* 'L' */
	{0x11, 0x1B, 0x15, 0x15, 0x11, 0x11, 0x11}, /* 'M' */
	{0x11, 0x19, 0x15, 0x13, 0x11, 0x11, 0x11}, /* 'N' */
	{0x0E, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E}, /* 'O' */
	{0x1E, 0x11, 0x11, 0x1E, 0x10, 0x10, 0x10}, /* 'P' */
	{0x0E, 0x11, 0x11, 0x11, 0x15, 0x12, 0x0D}, /* 'Q' */
	{0x1E, 0x11, 0x11, 0x1E, 0x14, 0x12, 0x11}, /* 'R' */
	{0x0F, 0x10, 0x10, 0x0E, 0x01, 0x01, 0x1E}, /* 'S' */
	{0x1F, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04}, /* 'T' */
	{0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x0E}, /* 'U' */
	{0x11, 0x11, 0x11, 0x11, 0x11, 0x0A, 0x04}, /* 'V' */
	{0x11, 0x11, 0x11, 0x15, 0x15, 0x1B, 0x11}, /* 'W' */
	{0x11, 0x11, 0x0A, 0x04, 0x0A, 0x11, 0x11}, /* 'X' */
	{0x11, 0x11, 0x0A, 0x04, 0x04, 0x04, 0x04}, /* 'Y' */
	{0x1F, 0x01, 0x02, 0x04, 0x08, 0x10, 0x1F}, /* 'Z' */
	{0x0E, 0x08, 0x08, 0x08, 0x08, 0x08, 0x0E}, /* '[' */
	{0x10, 0x08, 0x08, 0x04, 0x02, 0x02, 0x01}, /* '\' */
	{0x0E, 0x02, 0x02, 0x02, 0x02, 0x02, 0x0E}, /* ']' */
	{0x04, 0x0A, 0x11, 0x00, 0x00, 0x00, 0x00}, /* '^' */
	{0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x1F}, /* '_' */
	{0x08, 0x04, 0x02, 0x00, 0x00, 0x00, 0x00}, /* '`' */
	{0x00, 0x00, 0x0E, 0x01, 0x0F, 0x11, 0x0F}, /* 'a' */
	{0x10, 0x10, 0x1E, 0x11, 0x11, 0x11, 0x1E}, /* 'b' */
	{0x00, 0x00, 0x0E, 0x10, 0x10, 0x11, 0x0E}, /* 'c' */
	{0x01, 0x01, 0x0F, 0x11, 0x11, 0x11, 0x0F}, /* 'd' */
	{0x00, 0x00, 0x0E, 0x11, 0x1F, 0x10, 0x0E}, /* 'e' */
	{0x06, 0x09, 0x08, 0x1C, 0x08, 0x08, 0x08}, /* 'f' */
	{0x00, 0x0F, 0x11, 0x11, 0x0F, 0x01, 0x0E}, /* 'g' */
	{0x10, 0x10, 0x1E, 0x11, 0x11, 0x11, 0x11}, /* 'h' */
	{0x04, 0x00, 0x0C, 0x04, 0x04, 0x04, 0x0E}, /* 'i' */
	{0x02, 0x00, 0x06, 0x02, 0x02, 0x12, 0x0C}, /* 'j' */
	{0x10, 0x10, 0x12, 0x14, 0x18, 0x14, 0x12}, /* 'k' */
	{0x0C, 0x04, 0x04, 0x04, 0x04, 0x04, 0x0E}, /* 'l' */
	{0x00, 0x00, 0x1A, 0x15, 0x15, 0x15, 0x15}, /* 'm' */
	{0x00, 0x00, 0x1E, 0x11, 0x11, 0x11, 0x11}, /* 'n' */
	{0x00, 0x00, 0x0E, 0x11, 0x11, 0x11, 0x0E}, /* 'o' */
	{0x00, 0x00, 0x1E, 0x11, 0x1E, 0x10, 0x10}, /* 'p' */
	{0x00, 0x00, 0x0F, 0x11, 0x0F, 0x01, 0x01}, /* 'q' */
	{0x00, 0x00, 0x16, 0x19, 0x10, 0x10, 0x10}, /* 'r' */
	{0x00, 0x00, 0x0F, 0x10, 0x0E, 0x01, 0x1E}, /* 's' */
	{0x08, 0x08, 0x1C, 0x08, 0x08, 0x09, 0x06}, /* 't' */
	{0x00, 0x00, 0x11, 0x11, 0x11, 0x13, 0x0D}, /* 'u' */
	{0x00, 0x00, 0x11, 0x11, 0x11, 0x0A, 0x04}, /* 'v' */
	{0x00, 0x00, 0x11, 0x11, 0x15, 0x15, 0x0A}, /* 'w' */
	{0x00, 0x00, 0x11, 0x0A, 0x04, 0x0A, 0x11}, /* 'x' */
	{0x00, 0x00, 0x11, 0x11, 0x0F, 0x01, 0x0E}, /* 'y' */
	{0x00, 0x00, 0x1F, 0x02, 0x04, 0x08, 0x1F}, /* 'z' */
	{0x02, 0x04, 0x04, 0x08, 0x04, 0x04, 0x02}, /* '{' */
	{0x04, 0x04, 0x04, 0x04, 0x04, 0x04, 0x04}, /* '|' */
	{0x08, 0x04, 0x04, 0x02, 0x04, 0x04, 0x08}, /* '}' */
	{0x00, 0x08, 0x15, 0x02, 0x00, 0x00, 0x00}  /* '~' */
};

static const uint8_t kHostGlyphFallback[7] = {0x1F, 0x11, 0x11, 0x11, 0x11, 0x11, 0x1F};

static int btrcHostCountUtf8Codepoints(const char* text) {
	int count = 0;
	const unsigned char* p = (const unsigned char*)text;
	while (*p != '\0') {
		if ((*p & 0xC0U) != 0x80U) {
			count++;
		}
		p++;
	}
	return count;
}

static unsigned int btrcHostNextCodepoint(const char** cursor) {
	const unsigned char* p = (const unsigned char*)(*cursor);
	unsigned char b0 = *p;
	if (b0 == '\0') {
		return 0U;
	}
	if (b0 < 0x80U) {
		*cursor += 1;
		return (unsigned int)b0;
	}
	unsigned int cp = 0xFFFD;
	int extra = 0;
	if ((b0 & 0xE0U) == 0xC0U) {
		cp = (unsigned int)(b0 & 0x1FU);
		extra = 1;
	} else if ((b0 & 0xF0U) == 0xE0U) {
		cp = (unsigned int)(b0 & 0x0FU);
		extra = 2;
	} else if ((b0 & 0xF8U) == 0xF0U) {
		cp = (unsigned int)(b0 & 0x07U);
		extra = 3;
	}
	*cursor += 1;
	for (int i = 0; i < extra; i++) {
		unsigned char bx = (unsigned char)(**cursor);
		if ((bx & 0xC0U) != 0x80U) {
			break;
		}
		cp = (cp << 6) | (unsigned int)(bx & 0x3FU);
		*cursor += 1;
	}
	return cp;
}

static void btrcHostBlendPixel(
	unsigned char* buf,
	int width,
	int height,
	int x,
	int y,
	int r,
	int g,
	int b,
	int a
) {
	if (x < 0 || y < 0 || x >= width || y >= height || a <= 0) {
		return;
	}
	size_t idx = ((size_t)y * (size_t)width + (size_t)x) * 4U;
	if (a >= 255) {
		buf[idx] = (unsigned char)r;
		buf[idx + 1U] = (unsigned char)g;
		buf[idx + 2U] = (unsigned char)b;
		buf[idx + 3U] = 255U;
		return;
	}
	int dstR = buf[idx];
	int dstG = buf[idx + 1U];
	int dstB = buf[idx + 2U];
	int dstA = buf[idx + 3U];
	int invA = 255 - a;
	int outA = a + ((dstA * invA + 127) / 255);
	if (outA <= 0) {
		return;
	}
	int outR = (r * a + ((dstR * dstA * invA + 127) / 255)) / outA;
	int outG = (g * a + ((dstG * dstA * invA + 127) / 255)) / outA;
	int outB = (b * a + ((dstB * dstA * invA + 127) / 255)) / outA;
	buf[idx] = (unsigned char)btrcWebDomClampByte(outR);
	buf[idx + 1U] = (unsigned char)btrcWebDomClampByte(outG);
	buf[idx + 2U] = (unsigned char)btrcWebDomClampByte(outB);
	buf[idx + 3U] = (unsigned char)btrcWebDomClampByte(outA);
}

static void btrcHostFillRect(
	unsigned char* buf,
	int width,
	int height,
	int rx,
	int ry,
	int rw,
	int rh,
	int r,
	int g,
	int b,
	int a
) {
	if (rw <= 0 || rh <= 0 || a <= 0) {
		return;
	}
	int x0 = rx < 0 ? 0 : rx;
	int y0 = ry < 0 ? 0 : ry;
	int x1 = (rx + rw) > width ? width : (rx + rw);
	int y1 = (ry + rh) > height ? height : (ry + rh);
	for (int py = y0; py < y1; py++) {
		for (int px = x0; px < x1; px++) {
			btrcHostBlendPixel(buf, width, height, px, py, r, g, b, a);
		}
	}
}

static void btrcHostStrokeRect(
	unsigned char* buf,
	int width,
	int height,
	int rx,
	int ry,
	int rw,
	int rh,
	int stroke,
	int r,
	int g,
	int b,
	int a
) {
	if (stroke <= 0 || rw <= 0 || rh <= 0 || a <= 0) {
		return;
	}
	if (stroke * 2 >= rw || stroke * 2 >= rh) {
		btrcHostFillRect(buf, width, height, rx, ry, rw, rh, r, g, b, a);
		return;
	}
	btrcHostFillRect(buf, width, height, rx, ry, rw, stroke, r, g, b, a);
	btrcHostFillRect(buf, width, height, rx, ry + rh - stroke, rw, stroke, r, g, b, a);
	btrcHostFillRect(buf, width, height, rx, ry + stroke, stroke, rh - stroke * 2, r, g, b, a);
	btrcHostFillRect(buf, width, height, rx + rw - stroke, ry + stroke, stroke, rh - stroke * 2, r, g, b, a);
}

static void btrcHostBlitRGBA(
	unsigned char* dst,
	int dstW,
	int dstH,
	int rx,
	int ry,
	int rw,
	int rh,
	const unsigned char* src,
	int srcW,
	int srcH
) {
	if (src == NULL || srcW <= 0 || srcH <= 0 || rw <= 0 || rh <= 0) {
		return;
	}
	int x0 = rx < 0 ? 0 : rx;
	int y0 = ry < 0 ? 0 : ry;
	int x1 = (rx + rw) > dstW ? dstW : (rx + rw);
	int y1 = (ry + rh) > dstH ? dstH : (ry + rh);
	for (int py = y0; py < y1; py++) {
		int sy = (int)(((long long)(py - ry) * (long long)srcH) / (long long)rh);
		if (sy >= srcH) sy = srcH - 1;
		for (int px = x0; px < x1; px++) {
			int sx = (int)(((long long)(px - rx) * (long long)srcW) / (long long)rw);
			if (sx >= srcW) sx = srcW - 1;
			size_t sidx = ((size_t)sy * (size_t)srcW + (size_t)sx) * 4U;
			btrcHostBlendPixel(dst, dstW, dstH, px, py, src[sidx], src[sidx + 1U], src[sidx + 2U], src[sidx + 3U]);
		}
	}
}

static void btrcHostDrawText(
	unsigned char* dst,
	int dstW,
	int dstH,
	const char* text,
	int boxX,
	int boxY,
	int boxW,
	int boxH,
	double pixelSize,
	bool bold,
	int alignment,
	int r,
	int g,
	int b,
	int a
) {
	if (text == NULL || text[0] == '\0' || dstW <= 0 || dstH <= 0) {
		return;
	}
	int glyphH = btrcWebDomCeilPositive(pixelSize > 7.0 ? pixelSize * 0.72 : 7.0);
	if (glyphH < 7) glyphH = 7;
	int glyphW = btrcWebDomCeilPositive((double)glyphH * 5.0 / 7.0);
	if (glyphW < 5) glyphW = 5;
	int stepX = glyphW + (glyphW / 4 > 0 ? glyphW / 4 : 1);
	int count = btrcHostCountUtf8Codepoints(text);
	int textW = count > 0 ? (count * stepX - (stepX - glyphW)) : 0;
	int startX = boxX;
	if (alignment == 1) {
		startX = boxX + (boxW - textW) / 2;
	} else if (alignment == 2) {
		startX = boxX + boxW - textW;
	}
	int startY = boxY + (boxH - glyphH) / 2;
	const char* cursor = text;
	int penX = startX;
	while (*cursor != '\0') {
		unsigned int cp = btrcHostNextCodepoint(&cursor);
		const uint8_t* mask = (cp >= 32U && cp <= 126U) ? kHostGlyph5x7[cp - 32U] : kHostGlyphFallback;
		for (int gy = 0; gy < glyphH; gy++) {
			int row = (gy * 7) / glyphH;
			uint8_t bits = mask[row];
			if (bits == 0U) {
				continue;
			}
			for (int gx = 0; gx < glyphW; gx++) {
				int col = (gx * 5) / glyphW;
				bool on = (bits & (1U << (4 - col))) != 0U;
				if (!on && bold && col > 0) {
					on = (bits & (1U << (5 - col))) != 0U;
				}
				if (on) {
					btrcHostBlendPixel(dst, dstW, dstH, penX + gx, startY + gy, r, g, b, a);
				}
			}
		}
		penX += stepX;
	}
}

static const BtrcWebDomCaptureLayer* btrcHostFindCaptureLayer(int elementId) {
	for (int i = 0; i < gWebDomState.captureLayerCount; i++) {
		if (gWebDomState.captureLayers[i].elementId == elementId) {
			return &gWebDomState.captureLayers[i];
		}
	}
	return NULL;
}

static void btrcHostCompositeSubtree(
	unsigned char* dst,
	int dstW,
	int dstH,
	int elementId,
	double originX,
	double originY,
	double scale,
	bool isRoot,
	bool darkTheme
) {
	const BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL || !node->visible || node->gridHidden) {
		return;
	}
	bool nodeDark = darkTheme;
	if (node->appearance == BTRC_WEB_DOM_APPEARANCE_DARK) {
		nodeDark = true;
	} else if (node->appearance == BTRC_WEB_DOM_APPEARANCE_LIGHT) {
		nodeDark = false;
	}
	double lx = isRoot ? 0.0 : (originX + node->x);
	double ly = isRoot ? 0.0 : (originY + node->y);
	int rx = (int)(lx * scale);
	int ry = (int)(ly * scale);
	int rw = btrcWebDomCeilPositive(node->width * scale);
	int rh = btrcWebDomCeilPositive(node->height * scale);
	if (isRoot && (rw <= 0 || rh <= 0)) {
		rw = dstW;
		rh = dstH;
	}

	const BtrcWebDomCaptureLayer* layer = btrcHostFindCaptureLayer(elementId);
	if (layer != NULL && layer->pixels != NULL && rw > 0 && rh > 0) {
		btrcHostBlitRGBA(dst, dstW, dstH, rx, ry, rw, rh, layer->pixels, layer->width, layer->height);
		return;
	}

	int fgR = nodeDark ? 245 : 29;
	int fgG = nodeDark ? 245 : 29;
	int fgB = nodeDark ? 247 : 31;
	int fgA = 255;
	if (node->hasTextColor) {
		fgR = btrcWebDomClampByte(node->textColor[0]);
		fgG = btrcWebDomClampByte(node->textColor[1]);
		fgB = btrcWebDomClampByte(node->textColor[2]);
		fgA = btrcWebDomClampByte(node->textColor[3]);
	}

	if (node->kind == BTRC_WEB_DOM_ELEMENT_WINDOW) {
		if (nodeDark) {
			btrcHostFillRect(dst, dstW, dstH, rx, ry, rw, rh, 28, 28, 30, 255);
		} else {
			btrcHostFillRect(dst, dstW, dstH, rx, ry, rw, rh, 245, 245, 247, 255);
		}
	} else if (node->kind == BTRC_WEB_DOM_ELEMENT_CONTAINER) {
		if (node->hasPanelFill && rw > 0 && rh > 0) {
			btrcHostFillRect(
				dst,
				dstW,
				dstH,
				rx,
				ry,
				rw,
				rh,
				btrcWebDomClampByte(node->panelFill[0]),
				btrcWebDomClampByte(node->panelFill[1]),
				btrcWebDomClampByte(node->panelFill[2]),
				btrcWebDomClampByte(node->panelFill[3])
			);
		}
		if (node->borderWidth > 0.0 && rw > 0 && rh > 0) {
			int sw = btrcWebDomCeilPositive(node->borderWidth * scale);
			if (sw < 1) sw = 1;
			btrcHostStrokeRect(
				dst,
				dstW,
				dstH,
				rx,
				ry,
				rw,
				rh,
				sw,
				btrcWebDomClampByte(node->borderColor[0]),
				btrcWebDomClampByte(node->borderColor[1]),
				btrcWebDomClampByte(node->borderColor[2]),
				btrcWebDomClampByte(node->borderColor[3])
			);
		}
	} else if (node->kind == BTRC_WEB_DOM_ELEMENT_IMAGE || node->kind == BTRC_WEB_DOM_ELEMENT_CANVAS) {
		if (node->imagePixels != NULL && node->pixelWidth > 0 && node->pixelHeight > 0 && rw > 0 && rh > 0) {
			btrcHostBlitRGBA(dst, dstW, dstH, rx, ry, rw, rh, node->imagePixels, node->pixelWidth, node->pixelHeight);
		} else if (rw > 0 && rh > 0) {
			btrcHostFillRect(dst, dstW, dstH, rx, ry, rw, rh, 20, 24, 32, 255);
		}
	} else if (node->kind == BTRC_WEB_DOM_ELEMENT_BUTTON && rw > 0 && rh > 0) {
		if (!node->transparent) {
			int br = 224, bg = 224, bb = 228;
			if (node->buttonRole == 1) {
				br = 10; bg = 132; bb = 255;
				fgR = 255; fgG = 255; fgB = 255;
			} else if (node->buttonRole == 2) {
				br = 255; bg = 69; bb = 58;
				fgR = 255; fgG = 255; fgB = 255;
			} else if (nodeDark) {
				br = 58; bg = 58; bb = 62;
			}
			btrcHostFillRect(dst, dstW, dstH, rx, ry, rw, rh, br, bg, bb, 255);
		}
		if (node->bordered) {
			btrcHostStrokeRect(dst, dstW, dstH, rx, ry, rw, rh, 1, 120, 120, 128, 255);
		}
		btrcHostDrawText(dst, dstW, dstH, node->text, rx + 2, ry, rw > 4 ? rw - 4 : rw, rh, node->fontSize * scale, node->bold, 1, fgR, fgG, fgB, fgA);
	} else if (node->kind == BTRC_WEB_DOM_ELEMENT_LABEL && rw > 0 && rh > 0) {
		int la = node->secondary ? (fgA * 170) / 255 : fgA;
		btrcHostDrawText(dst, dstW, dstH, node->text, rx, ry, rw, rh, node->fontSize * scale, node->bold, node->textAlignment, fgR, fgG, fgB, la);
	} else if (node->kind == BTRC_WEB_DOM_ELEMENT_TEXT_INPUT && rw > 0 && rh > 0) {
		if (node->bordered) {
			if (nodeDark) {
				btrcHostFillRect(dst, dstW, dstH, rx, ry, rw, rh, 44, 44, 46, 255);
			} else {
				btrcHostFillRect(dst, dstW, dstH, rx, ry, rw, rh, 255, 255, 255, 255);
			}
			btrcHostStrokeRect(dst, dstW, dstH, rx, ry, rw, rh, 1, 140, 140, 148, 255);
		}
		const char* shown = node->text[0] != '\0' ? node->text : node->placeholder;
		int ta = node->text[0] != '\0' ? fgA : (fgA / 2);
		btrcHostDrawText(dst, dstW, dstH, shown, rx + 4, ry, rw > 8 ? rw - 8 : rw, rh, node->fontSize * scale, false, node->textAlignment, fgR, fgG, fgB, ta);
	} else if (node->kind == BTRC_WEB_DOM_ELEMENT_SLIDER && rw > 0 && rh > 0) {
		int tr = node->hasSliderTrackColor ? btrcWebDomClampByte(node->sliderTrackColor[0]) : 196;
		int tg = node->hasSliderTrackColor ? btrcWebDomClampByte(node->sliderTrackColor[1]) : 196;
		int tb = node->hasSliderTrackColor ? btrcWebDomClampByte(node->sliderTrackColor[2]) : 204;
		int ta = node->hasSliderTrackColor ? btrcWebDomClampByte(node->sliderTrackColor[3]) : 255;
		int ar = node->hasSliderAccentColor ? btrcWebDomClampByte(node->sliderAccentColor[0]) : 10;
		int ag = node->hasSliderAccentColor ? btrcWebDomClampByte(node->sliderAccentColor[1]) : 132;
		int ab = node->hasSliderAccentColor ? btrcWebDomClampByte(node->sliderAccentColor[2]) : 255;
		int aa = node->hasSliderAccentColor ? btrcWebDomClampByte(node->sliderAccentColor[3]) : 255;
		double span = node->maximum - node->minimum;
		double frac = span > 0.0 ? (node->value - node->minimum) / span : 0.0;
		if (frac < 0.0) frac = 0.0;
		if (frac > 1.0) frac = 1.0;
		int th = rh / 4;
		if (th < 4) th = 4;
		int ty = ry + (rh - th) / 2;
		int fillW = (int)((double)rw * frac);
		btrcHostFillRect(dst, dstW, dstH, rx, ty, rw, th, tr, tg, tb, ta);
		if (fillW > 0) {
			btrcHostFillRect(dst, dstW, dstH, rx, ty, fillW, th, ar, ag, ab, aa);
		}
		int knob = th + 4;
		btrcHostFillRect(dst, dstW, dstH, rx + fillW - knob / 2, ry + (rh - knob) / 2, knob, knob, ar, ag, ab, aa);
	} else if ((node->kind == BTRC_WEB_DOM_ELEMENT_PROGRESS || node->kind == BTRC_WEB_DOM_ELEMENT_METER) && rw > 0 && rh > 0) {
		int pr = node->hasProgressColor ? btrcWebDomClampByte(node->progressColor[0]) : 10;
		int pg = node->hasProgressColor ? btrcWebDomClampByte(node->progressColor[1]) : 132;
		int pb = node->hasProgressColor ? btrcWebDomClampByte(node->progressColor[2]) : 255;
		int pa = node->hasProgressColor ? btrcWebDomClampByte(node->progressColor[3]) : 255;
		btrcHostFillRect(dst, dstW, dstH, rx, ry, rw, rh, 210, 210, 215, 255);
		double span = node->maximum - node->minimum;
		double frac = (node->kind == BTRC_WEB_DOM_ELEMENT_METER && span > 0.0) ? ((node->value - node->minimum) / span) : 0.5;
		if (frac < 0.0) frac = 0.0;
		if (frac > 1.0) frac = 1.0;
		btrcHostFillRect(dst, dstW, dstH, rx, ry, (int)((double)rw * frac), rh, pr, pg, pb, pa);
	} else if (node->kind == BTRC_WEB_DOM_ELEMENT_SELECT && rw > 0 && rh > 0) {
		btrcHostFillRect(dst, dstW, dstH, rx, ry, rw, rh, nodeDark ? 50 : 250, nodeDark ? 50 : 250, nodeDark ? 54 : 252, 255);
		btrcHostStrokeRect(dst, dstW, dstH, rx, ry, rw, rh, 1, 140, 140, 148, 255);
	}

	for (int i = 0; i < node->childCount; i++) {
		btrcHostCompositeSubtree(dst, dstW, dstH, node->children[i], lx, ly, scale, false, nodeDark);
	}
}

#endif /* __EMSCRIPTEN__ */

/* Window modes.
 *
 * The browser decides. A request goes to the page and waits; what the page
 * then reports (which window holds the full screen or the pointer lock, a
 * granted keyboard lock, a failed request) is compared with what was asked
 * for, and every difference from what the window was last told becomes one
 * queued change with its reason. A window is told a mode is on only after the
 * browser said so.
 *
 * The keyboard grab is the Keyboard Lock API, which holds the keys only for
 * a document in full screen and never says when it stops holding them. So
 * the grab is on only for the window that is in full screen, after
 * navigator.keyboard.lock() resolved for it, and it ends, with the keys
 * unlocked so that it cannot come back by itself, when that window leaves
 * full screen or the document loses focus. */

static bool btrcWebDomModeValid(int mode) {
	return mode >= 0 && mode < BTRC_WEB_DOM_MODE_COUNT;
}

static bool btrcWebDomModeReported(int windowId, int mode) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	return node != NULL && node->modeReported[mode];
}

static void btrcWebDomModeDropMotion(void) {
	gWebDomState.modes.motionX = 0.0;
	gWebDomState.modes.motionY = 0.0;
	gWebDomState.modes.moved = false;
}

/* Queue one change for the window and make it what the window was last told.
 * When the queue is full the oldest change gives way: the newest ones say
 * what is true now. */
static void btrcWebDomModeEmit(int windowId, int mode, bool on, int reason) {
	BtrcWebDomModes* modes = &gWebDomState.modes;
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	if (node == NULL) {
		return;
	}
	node->modeReported[mode] = on;
	if (mode == BTRC_WEB_DOM_WINDOW_MODE_POINTER_LOCK) {
		btrcWebDomModeDropMotion();
	}
	if (modes->changeCount >= BTRC_WEB_DOM_MODE_CHANGE_CAPACITY) {
		modes->changeHead = (modes->changeHead + 1) % BTRC_WEB_DOM_MODE_CHANGE_CAPACITY;
		modes->changeCount--;
	}
	BtrcWebDomModeChange* change = &modes->changes[(modes->changeHead + modes->changeCount) % BTRC_WEB_DOM_MODE_CHANGE_CAPACITY];
	change->windowId = windowId;
	change->mode = mode;
	change->on = on;
	change->reason = reason;
	modes->changeCount++;
	btrcWebDomEventQueued();
}

static void btrcWebDomModeClearPending(int mode) {
	gWebDomState.modes.pendingWindow[mode] = 0;
	gWebDomState.modes.pendingOn[mode] = false;
	gWebDomState.modes.pendingSerial[mode] = 0;
}

/* Send a request to turn the mode on to the browser; false when the browser
 * does not have the mode or the request cannot be made at all. */
static bool btrcWebDomModeBrowserEnter(int mode, int windowId, int serial) {
#ifdef __EMSCRIPTEN__
	return btrcJsModeSupported(mode) != 0 && btrcJsModeEnter(mode, windowId, serial) != 0;
#else
	(void)windowId;
	(void)serial;
	return ((gWebDomState.modes.hostSupport >> mode) & 1) != 0;
#endif
}

/* Send a request to turn the mode off to the browser. A host test's browser
 * holds nothing itself: the test answers the request. */
static void btrcWebDomModeBrowserLeave(int mode, int windowId, int serial) {
#ifdef __EMSCRIPTEN__
	btrcJsModeLeave(mode, windowId, serial);
#else
	(void)mode;
	(void)windowId;
	(void)serial;
#endif
}

/* Make the window's request the one waiting for the browser, and send it. */
static void btrcWebDomModeAskOn(int mode, int windowId) {
	BtrcWebDomModes* modes = &gWebDomState.modes;
	modes->nextSerial++;
	modes->pendingWindow[mode] = windowId;
	modes->pendingOn[mode] = true;
	modes->pendingSerial[mode] = modes->nextSerial;
	if (!btrcWebDomModeBrowserEnter(mode, windowId, modes->nextSerial)) {
		btrcWebDomModeClearPending(mode);
		btrcWebDomModeEmit(windowId, mode, false, BTRC_WEB_DOM_WINDOW_MODE_REFUSED);
	}
}

/* Another window's request that the browser has not answered gives way to a
 * new one. If it asked for the mode, it is answered as declined. */
static void btrcWebDomModeSupersede(int mode, int windowId) {
	BtrcWebDomModes* modes = &gWebDomState.modes;
	int other = modes->pendingWindow[mode];
	if (other == 0 || other == windowId) {
		return;
	}
	bool asked = modes->pendingOn[mode];
	btrcWebDomModeClearPending(mode);
	if (asked) {
		btrcWebDomModeEmit(other, mode, false, BTRC_WEB_DOM_WINDOW_MODE_REFUSED);
	}
}

/* The window can no longer have the keyboard grab: unlock the keys, and say
 * so if it had the grab or was waiting for it. */
static void btrcWebDomKeyboardGrabEnd(int windowId, int reason) {
	const int mode = BTRC_WEB_DOM_WINDOW_MODE_KEYBOARD_GRAB;
	BtrcWebDomModes* modes = &gWebDomState.modes;
	if (modes->pendingWindow[mode] == windowId) {
		bool asked = modes->pendingOn[mode];
		btrcWebDomModeClearPending(mode);
		btrcWebDomModeBrowserLeave(mode, windowId, 0);
		if (asked) {
			btrcWebDomModeEmit(windowId, mode, false, BTRC_WEB_DOM_WINDOW_MODE_REFUSED);
		}
	}
	if (modes->holder[mode] == windowId) {
		modes->holder[mode] = 0;
		btrcWebDomModeBrowserLeave(mode, windowId, 0);
		btrcWebDomModeEmit(windowId, mode, false, reason);
	}
}

/* The browser says which window holds the full screen or the pointer lock
 * now, 0 for none. focusLost says the document had no focus when a pointer
 * lock ended. */
static void btrcWebDomModeHolderChanged(int mode, int holderId, bool focusLost) {
	BtrcWebDomModes* modes = &gWebDomState.modes;
	BtrcWebDomNode* holder = btrcWebDomNodeLookup(holderId);
	if (holder == NULL || holder->kind != BTRC_WEB_DOM_ELEMENT_WINDOW) {
		holderId = 0;
	}
	int old = modes->holder[mode];
	if (old == holderId) {
		return;
	}
	modes->holder[mode] = holderId;
	bool askedOnForNew = holderId != 0 && modes->pendingWindow[mode] == holderId && modes->pendingOn[mode];
	if (old != 0) {
		bool pendingForOld = modes->pendingWindow[mode] == old;
		int reason = BTRC_WEB_DOM_WINDOW_MODE_USER;
		if (pendingForOld || askedOnForNew) {
			reason = BTRC_WEB_DOM_WINDOW_MODE_REQUESTED;
		} else if (mode == BTRC_WEB_DOM_WINDOW_MODE_POINTER_LOCK && focusLost) {
			reason = BTRC_WEB_DOM_WINDOW_MODE_FOCUS_LOST;
		}
		/* Off was asked for and then on again before the exit landed. */
		bool askAgain = pendingForOld && modes->pendingOn[mode] && holderId == 0;
		if (pendingForOld) {
			btrcWebDomModeClearPending(mode);
		}
		if (mode == BTRC_WEB_DOM_WINDOW_MODE_FULL_SCREEN) {
			btrcWebDomKeyboardGrabEnd(old, reason);
		}
		if (btrcWebDomModeReported(old, mode)) {
			btrcWebDomModeEmit(old, mode, false, reason);
		}
		if (askAgain) {
			btrcWebDomModeAskOn(mode, old);
		}
	}
	if (holderId != 0) {
		if (modes->pendingWindow[mode] != holderId) {
			btrcWebDomModeEmit(holderId, mode, true, BTRC_WEB_DOM_WINDOW_MODE_USER);
		} else if (modes->pendingOn[mode]) {
			btrcWebDomModeClearPending(mode);
			btrcWebDomModeEmit(holderId, mode, true, BTRC_WEB_DOM_WINDOW_MODE_REQUESTED);
		} else {
			/* Off was asked for while the request was on its way: leave again,
			 * and the window is told nothing. */
			btrcWebDomModeBrowserLeave(mode, holderId, modes->pendingSerial[mode]);
		}
	}
}

/* The browser failed the request sent under this serial. A request to turn
 * the mode on is answered as declined. A failed exit, and a request taken
 * back before the answer, leave the window with what it was last told. */
static void btrcWebDomModeRequestFailed(int mode, int serial) {
	BtrcWebDomModes* modes = &gWebDomState.modes;
	int windowId = modes->pendingWindow[mode];
	if (windowId == 0 || serial == 0 || modes->pendingSerial[mode] != serial) {
		return;
	}
	bool asked = modes->pendingOn[mode];
	bool holds = modes->holder[mode] == windowId;
	btrcWebDomModeClearPending(mode);
	if (asked && !holds) {
		btrcWebDomModeEmit(windowId, mode, false, BTRC_WEB_DOM_WINDOW_MODE_REFUSED);
	}
}

/* navigator.keyboard.lock() resolved for the request sent under this serial.
 * The grab is on if the window still wants it and is still in full screen;
 * otherwise the keys are unlocked again. */
static void btrcWebDomKeyboardLockGranted(int serial) {
	const int mode = BTRC_WEB_DOM_WINDOW_MODE_KEYBOARD_GRAB;
	BtrcWebDomModes* modes = &gWebDomState.modes;
	int windowId = modes->pendingWindow[mode];
	if (windowId == 0 || serial == 0 || modes->pendingSerial[mode] != serial) {
		if (modes->holder[mode] == 0 && modes->pendingWindow[mode] == 0) {
			btrcWebDomModeBrowserLeave(mode, 0, 0);
		}
		return;
	}
	bool asked = modes->pendingOn[mode];
	btrcWebDomModeClearPending(mode);
	if (!asked || modes->holder[BTRC_WEB_DOM_WINDOW_MODE_FULL_SCREEN] != windowId) {
		btrcWebDomModeBrowserLeave(mode, windowId, 0);
		if (asked) {
			btrcWebDomModeEmit(windowId, mode, false, BTRC_WEB_DOM_WINDOW_MODE_REFUSED);
		}
		return;
	}
	modes->holder[mode] = windowId;
	btrcWebDomModeEmit(windowId, mode, true, BTRC_WEB_DOM_WINDOW_MODE_REQUESTED);
}

/* The document lost focus, which ends a keyboard grab. The browser ends a
 * pointer lock itself and reports that as a change of holder. */
static void btrcWebDomDocumentBlurred(void) {
	const int mode = BTRC_WEB_DOM_WINDOW_MODE_KEYBOARD_GRAB;
	BtrcWebDomModes* modes = &gWebDomState.modes;
	int windowId = modes->holder[mode] != 0 ? modes->holder[mode] : modes->pendingWindow[mode];
	if (windowId != 0) {
		btrcWebDomKeyboardGrabEnd(windowId, BTRC_WEB_DOM_WINDOW_MODE_FOCUS_LOST);
	}
}

/* The pointer moved under the lock: add the distance to what the next poll
 * hands over. timeMs is the event's time on the clock of
 * btrcWebDomMonotonicNowNs, or 0. */
static void btrcWebDomPointerLockMoved(double deltaX, double deltaY, double timeMs) {
	BtrcWebDomModes* modes = &gWebDomState.modes;
	int windowId = modes->holder[BTRC_WEB_DOM_WINDOW_MODE_POINTER_LOCK];
	if (windowId == 0 || !btrcWebDomModeReported(windowId, BTRC_WEB_DOM_WINDOW_MODE_POINTER_LOCK)) {
		return;
	}
	if (deltaX == 0.0 && deltaY == 0.0) {
		return;
	}
	modes->motionX += deltaX;
	modes->motionY += deltaY;
	modes->motionTimestampNs = timeMs > 0.0 ? (uint64_t)(timeMs * 1000000.0) : btrcWebDomMonotonicNowNs();
	modes->moved = true;
	btrcWebDomEventQueued();
}

/* A window is going away: end what it holds in the browser and forget what
 * was queued for it, without events. */
static void btrcWebDomModesForgetWindow(int windowId) {
	BtrcWebDomModes* modes = &gWebDomState.modes;
	for (int mode = BTRC_WEB_DOM_MODE_COUNT - 1; mode >= 0; mode--) {
		bool involved = modes->holder[mode] == windowId || modes->pendingWindow[mode] == windowId;
		if (modes->pendingWindow[mode] == windowId) {
			btrcWebDomModeClearPending(mode);
		}
		if (modes->holder[mode] == windowId) {
			modes->holder[mode] = 0;
			if (mode == BTRC_WEB_DOM_WINDOW_MODE_POINTER_LOCK) {
				btrcWebDomModeDropMotion();
			}
		}
		if (involved) {
			btrcWebDomModeBrowserLeave(mode, windowId, 0);
		}
	}
	int kept = 0;
	for (int index = 0; index < modes->changeCount; index++) {
		BtrcWebDomModeChange change = modes->changes[(modes->changeHead + index) % BTRC_WEB_DOM_MODE_CHANGE_CAPACITY];
		if (change.windowId != windowId) {
			modes->changes[(modes->changeHead + kept) % BTRC_WEB_DOM_MODE_CHANGE_CAPACITY] = change;
			kept++;
		}
	}
	modes->changeCount = kept;
}

/* The next mode change, or the movement under the pointer lock, as an event
 * record; false when there is neither. */
static bool btrcWebDomModeTakeEvent(BtrcWebDomEventRecord* record) {
	BtrcWebDomModes* modes = &gWebDomState.modes;
	if (modes->changeCount > 0) {
		BtrcWebDomModeChange change = modes->changes[modes->changeHead];
		modes->changeHead = (modes->changeHead + 1) % BTRC_WEB_DOM_MODE_CHANGE_CAPACITY;
		modes->changeCount--;
		memset(record, 0, sizeof(*record));
		record->kind = BTRC_WEB_DOM_EVENT_WINDOW_MODE_CHANGED;
		record->targetId = change.windowId;
		record->intData = change.mode;
		record->button = change.on ? 1 : 0;
		record->keyCode = change.reason;
		record->timestampNs = btrcWebDomMonotonicNowNs();
		return true;
	}
	if (modes->moved) {
		memset(record, 0, sizeof(*record));
		record->kind = BTRC_WEB_DOM_EVENT_POINTER_MOTION_RELATIVE;
		record->targetId = modes->holder[BTRC_WEB_DOM_WINDOW_MODE_POINTER_LOCK];
		record->deltaX = modes->motionX;
		record->deltaY = modes->motionY;
		record->timestampNs = modes->motionTimestampNs;
		btrcWebDomModeDropMotion();
		return true;
	}
	return false;
}

bool btrcWebDomWindowSupportsMode(int windowId, int mode) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	if (node == NULL || node->kind != BTRC_WEB_DOM_ELEMENT_WINDOW || !btrcWebDomModeValid(mode)) {
		return false;
	}
#ifdef __EMSCRIPTEN__
	return btrcJsModeSupported(mode) != 0;
#else
	int support = gWebDomState.modes.hostSupport;
	if (mode == BTRC_WEB_DOM_WINDOW_MODE_KEYBOARD_GRAB && (support & (1 << BTRC_WEB_DOM_WINDOW_MODE_FULL_SCREEN)) == 0) {
		return false;
	}
	return ((support >> mode) & 1) != 0;
#endif
}

static void btrcWebDomKeyboardGrabRequest(int windowId, bool on) {
	const int mode = BTRC_WEB_DOM_WINDOW_MODE_KEYBOARD_GRAB;
	BtrcWebDomModes* modes = &gWebDomState.modes;
	if (modes->pendingWindow[mode] == windowId) {
		/* lock() has not answered: it is told then what is wanted now. */
		modes->pendingOn[mode] = on;
		return;
	}
	if (!on) {
		if (modes->holder[mode] == windowId) {
			btrcWebDomKeyboardGrabEnd(windowId, BTRC_WEB_DOM_WINDOW_MODE_REQUESTED);
		}
		return;
	}
	if (modes->holder[mode] == windowId) {
		return;
	}
	if (modes->holder[BTRC_WEB_DOM_WINDOW_MODE_FULL_SCREEN] != windowId
		|| !btrcWebDomModeReported(windowId, BTRC_WEB_DOM_WINDOW_MODE_FULL_SCREEN)) {
		btrcWebDomModeEmit(windowId, mode, false, BTRC_WEB_DOM_WINDOW_MODE_REFUSED);
		return;
	}
	btrcWebDomModeSupersede(mode, windowId);
	btrcWebDomModeAskOn(mode, windowId);
}

void btrcWebDomWindowRequestMode(int windowId, int mode, bool on) {
	BtrcWebDomModes* modes = &gWebDomState.modes;
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	if (node == NULL || node->kind != BTRC_WEB_DOM_ELEMENT_WINDOW || !btrcWebDomModeValid(mode)) {
		return;
	}
	if (mode == BTRC_WEB_DOM_WINDOW_MODE_KEYBOARD_GRAB) {
		btrcWebDomKeyboardGrabRequest(windowId, on);
		return;
	}
	if (modes->pendingWindow[mode] == windowId) {
		/* The browser has not answered this window's last request: the answer
		 * is met with what is wanted now. */
		modes->pendingOn[mode] = on;
		return;
	}
	bool holds = modes->holder[mode] == windowId;
	if (on) {
		if (holds) {
			if (!node->modeReported[mode]) {
				btrcWebDomModeEmit(windowId, mode, true, BTRC_WEB_DOM_WINDOW_MODE_REQUESTED);
			}
			return;
		}
		btrcWebDomModeSupersede(mode, windowId);
		btrcWebDomModeAskOn(mode, windowId);
		return;
	}
	if (!holds) {
		return;
	}
	btrcWebDomModeSupersede(mode, windowId);
	modes->nextSerial++;
	modes->pendingWindow[mode] = windowId;
	modes->pendingOn[mode] = false;
	modes->pendingSerial[mode] = modes->nextSerial;
	btrcWebDomModeBrowserLeave(mode, windowId, modes->nextSerial);
}

bool btrcWebDomWindowModeActive(int windowId, int mode) {
	return btrcWebDomModeValid(mode) && btrcWebDomModeReported(windowId, mode);
}

#ifdef __EMSCRIPTEN__
BTRC_WEB_KEEPALIVE void btrcWebDomModeHolderFromJs(int mode, int windowId, int focusLost) {
	if (mode == BTRC_WEB_DOM_WINDOW_MODE_FULL_SCREEN || mode == BTRC_WEB_DOM_WINDOW_MODE_POINTER_LOCK) {
		btrcWebDomModeHolderChanged(mode, windowId, focusLost != 0);
	}
}

BTRC_WEB_KEEPALIVE void btrcWebDomModeFailedFromJs(int mode, int serial) {
	if (btrcWebDomModeValid(mode)) {
		btrcWebDomModeRequestFailed(mode, serial);
	}
}

BTRC_WEB_KEEPALIVE void btrcWebDomModeGrantedFromJs(int mode, int serial) {
	if (mode == BTRC_WEB_DOM_WINDOW_MODE_KEYBOARD_GRAB) {
		btrcWebDomKeyboardLockGranted(serial);
	}
}

BTRC_WEB_KEEPALIVE void btrcWebDomDocumentBlurredFromJs(void) {
	btrcWebDomDocumentBlurred();
}

BTRC_WEB_KEEPALIVE void btrcWebDomPointerLockMovedFromJs(double deltaX, double deltaY, double timeMs) {
	btrcWebDomPointerLockMoved(deltaX, deltaY, timeMs);
}
#else
void btrcWebDomTestSetModeSupport(int modeMask) {
	gWebDomState.modes.hostSupport = modeMask & ((1 << BTRC_WEB_DOM_MODE_COUNT) - 1);
}

void btrcWebDomTestAnswerModeRequest(int mode, bool granted) {
	BtrcWebDomModes* modes = &gWebDomState.modes;
	if (!btrcWebDomModeValid(mode) || modes->pendingWindow[mode] == 0) {
		return;
	}
	int windowId = modes->pendingWindow[mode];
	int serial = modes->pendingSerial[mode];
	if (!granted) {
		btrcWebDomModeRequestFailed(mode, serial);
	} else if (mode == BTRC_WEB_DOM_WINDOW_MODE_KEYBOARD_GRAB) {
		btrcWebDomKeyboardLockGranted(serial);
	} else {
		/* A window that holds the mode is waiting for its exit; one that does
		 * not is waiting to get it. */
		btrcWebDomModeHolderChanged(mode, modes->holder[mode] == windowId ? 0 : windowId, false);
	}
}

void btrcWebDomTestEndMode(int mode) {
	if (mode == BTRC_WEB_DOM_WINDOW_MODE_FULL_SCREEN || mode == BTRC_WEB_DOM_WINDOW_MODE_POINTER_LOCK) {
		btrcWebDomModeHolderChanged(mode, 0, false);
	}
}

void btrcWebDomTestBlurDocument(void) {
	btrcWebDomModeHolderChanged(BTRC_WEB_DOM_WINDOW_MODE_POINTER_LOCK, 0, true);
	btrcWebDomDocumentBlurred();
}

void btrcWebDomTestMoveLockedPointer(double deltaX, double deltaY) {
	btrcWebDomPointerLockMoved(deltaX, deltaY, 0.0);
}
#endif

bool btrcWebDomInit(void) {
	if (!gWebDomState.initialized) {
		memset(&gWebDomState, 0, sizeof(gWebDomState));
		gWebDomState.initialized = true;
		gWebDomState.nextElementId = 1;
		gWebDomState.nextMenuId = 1;
		gWebDomState.nextPickerId = 1;
		gWebDomState.viewportWidth = 1280.0;
		gWebDomState.viewportHeight = 720.0;
		gWebDomState.devicePixelRatio = 1.0;
		gWebDomState.wakeTimerDelayMs = -1.0;
#ifdef __EMSCRIPTEN__
		btrcJsDomInit();
		gWebDomState.viewportWidth = btrcJsViewportWidth();
		gWebDomState.viewportHeight = btrcJsViewportHeight();
		gWebDomState.devicePixelRatio = btrcJsDevicePixelRatio();
#endif
	}
	return true;
}

void btrcWebDomShutdown(void) {
	btrcWebDriverStop();
#ifdef __EMSCRIPTEN__
	btrcJsScheduleWakeAt(-1.0);
#endif
	(void)btrcWebUiDrainDestructors(1024);
	btrcWebDomCaptureClearLayers();
	for (int id = 1; id < BTRC_WEB_DOM_MAX_MENUS; id++) {
		if (gWebDomState.menus[id].active) {
			btrcWebDomMenuDestroy(id);
		}
	}
	for (int id = 1; id < BTRC_WEB_DOM_MAX_PICKERS; id++) {
		if (gWebDomState.pickers[id].active) {
			btrcWebDomPickerRelease(id);
		}
	}
	for (int id = 1; id < BTRC_WEB_DOM_MAX_ELEMENTS; id++) {
		if (gWebDomState.nodes[id].active) {
			free(gWebDomState.nodes[id].imagePixels);
			gWebDomState.nodes[id].imagePixels = NULL;
			if (gWebDomState.nodes[id].kind == BTRC_WEB_DOM_ELEMENT_WINDOW) {
				btrcWebDomModesForgetWindow(id);
			}
#ifdef __EMSCRIPTEN__
			btrcJsElementDestroy(id);
#endif
		}
	}
	memset(&gWebDomState, 0, sizeof(gWebDomState));
}

bool btrcWebDomIsInitialized(void) {
	return gWebDomState.initialized;
}

double btrcWebDomViewportWidth(void) {
#ifdef __EMSCRIPTEN__
	if (gWebDomState.initialized) {
		gWebDomState.viewportWidth = btrcJsViewportWidth();
	}
#endif
	return gWebDomState.viewportWidth > 0.0 ? gWebDomState.viewportWidth : 1280.0;
}

double btrcWebDomViewportHeight(void) {
#ifdef __EMSCRIPTEN__
	if (gWebDomState.initialized) {
		gWebDomState.viewportHeight = btrcJsViewportHeight();
	}
#endif
	return gWebDomState.viewportHeight > 0.0 ? gWebDomState.viewportHeight : 720.0;
}

double btrcWebDomDevicePixelRatio(void) {
#ifdef __EMSCRIPTEN__
	if (gWebDomState.initialized) {
		gWebDomState.devicePixelRatio = btrcJsDevicePixelRatio();
	}
#endif
	return gWebDomState.devicePixelRatio > 0.0 ? gWebDomState.devicePixelRatio : 1.0;
}

int btrcWebDomInputModality(void) {
#ifdef __EMSCRIPTEN__
	if (gWebDomState.initialized) {
		gWebDomState.inputModality = btrcJsInputModality();
	}
#endif
	return gWebDomState.inputModality;
}

double btrcWebDomSafeAreaInset(int side) {
#ifdef __EMSCRIPTEN__
	if (gWebDomState.initialized) {
		return btrcJsSafeAreaInset(side);
	}
#endif
	if (side == 0) { return gWebDomState.safeAreaTop; }
	if (side == 1) { return gWebDomState.safeAreaBottom; }
	if (side == 2) { return gWebDomState.safeAreaLeft; }
	if (side == 3) { return gWebDomState.safeAreaRight; }
	return 0.0;
}

void btrcWebDomTestSetInputModality(int modality) {
	if (modality < 0 || modality > 2) { modality = 0; }
	gWebDomState.inputModality = modality;
}

void btrcWebDomTestSetSafeAreaInsets(double top, double bottom, double left, double right) {
	gWebDomState.safeAreaTop = top > 0.0 ? top : 0.0;
	gWebDomState.safeAreaBottom = bottom > 0.0 ? bottom : 0.0;
	gWebDomState.safeAreaLeft = left > 0.0 ? left : 0.0;
	gWebDomState.safeAreaRight = right > 0.0 ? right : 0.0;
}

void btrcWebDomSetDocumentTitle(const char* title) {
	btrcWebDomCopyString(gWebDomState.documentTitle, sizeof(gWebDomState.documentTitle), title);
#ifdef __EMSCRIPTEN__
	btrcJsSetDocumentTitle(gWebDomState.documentTitle);
#endif
}

const char* btrcWebDomDocumentTitle(void) {
	return gWebDomState.documentTitle;
}

uint64_t btrcWebDomMonotonicNowNs(void) {
#ifdef __EMSCRIPTEN__
	double ms = emscripten_get_now();
	return ms > 0.0 ? (uint64_t)(ms * 1000000.0) : 0ULL;
#else
	struct timespec ts;
	if (timespec_get(&ts, TIME_UTC) != TIME_UTC) {
		return 0ULL;
	}
	return (uint64_t)ts.tv_sec * 1000000000ULL + (uint64_t)ts.tv_nsec;
#endif
}

int btrcWebDomModifierState(void) {
#ifdef __EMSCRIPTEN__
	if (gWebDomState.initialized) {
		gWebDomState.modifiers = btrcJsModifierState();
	}
#endif
	return gWebDomState.modifiers;
}

bool btrcWebDomRequestWake(void) {
	if (!gWebDomState.initialized) {
		return false;
	}
	gWebDomState.wakeCount++;
	return btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_WAKE, 0, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, "");
}

void btrcWebDomScheduleWakeAt(double delayMs) {
	if (!gWebDomState.initialized) {
		return;
	}
	if (delayMs < 0.0) {
		gWebDomState.wakeTimerScheduled = false;
		gWebDomState.wakeTimerDelayMs = -1.0;
		gWebDomState.wakeTimerDeadlineNs = 0ULL;
#ifdef __EMSCRIPTEN__
		btrcJsScheduleWakeAt(-1.0);
#endif
		return;
	}
	double clamped = delayMs > 0.0 ? delayMs : 0.0;
	uint64_t now = btrcWebDomMonotonicNowNs();
	uint64_t targetNs = now + (uint64_t)(clamped * 1000000.0);
	if (gWebDomState.wakeTimerScheduled && gWebDomState.wakeTimerDeadlineNs > now && gWebDomState.wakeTimerDeadlineNs <= targetNs) {
		return;
	}
	gWebDomState.wakeTimerScheduled = true;
	gWebDomState.wakeTimerDelayMs = clamped;
	gWebDomState.wakeTimerDeadlineNs = targetNs;
#ifdef __EMSCRIPTEN__
	btrcJsScheduleWakeAt(clamped);
#endif
}

int btrcWebDomTestWakeCount(void) {
	return gWebDomState.wakeCount;
}

double btrcWebDomTestScheduledWakeDelayMs(void) {
	return gWebDomState.wakeTimerScheduled ? gWebDomState.wakeTimerDelayMs : -1.0;
}

void btrcWebDomTestResetWakeMetrics(void) {
	gWebDomState.wakeCount = 0;
	gWebDomState.wakeTimerScheduled = false;
	gWebDomState.wakeTimerDelayMs = -1.0;
	gWebDomState.wakeTimerDeadlineNs = 0ULL;
}

void btrcWebDomRequestQuit(void) {
	gWebDomState.quitRequested = true;
	(void)btrcWebDomPushEvent(BTRC_WEB_DOM_EVENT_QUIT, 0, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, 0, "");
}

bool btrcWebDomQuitRequested(void) {
	return gWebDomState.quitRequested;
}

int btrcWebDomElementCreate(int kind, const char* text) {
	if (!gWebDomState.initialized) {
		btrcWebDomInit();
	}
	int id = 0;
	for (int probe = 0; probe < BTRC_WEB_DOM_MAX_ELEMENTS - 1; probe++) {
		int candidate = ((gWebDomState.nextElementId - 1 + probe) % (BTRC_WEB_DOM_MAX_ELEMENTS - 1)) + 1;
		if (!gWebDomState.nodes[candidate].active) {
			id = candidate;
			gWebDomState.nextElementId = (candidate % (BTRC_WEB_DOM_MAX_ELEMENTS - 1)) + 1;
			break;
		}
	}
	if (id == 0) {
		return 0;
	}
	BtrcWebDomNode* node = &gWebDomState.nodes[id];
	memset(node, 0, sizeof(*node));
	node->active = true;
	node->kind = kind;
	node->visible = true;
	node->enabled = true;
	node->bordered = true;
	node->scrollBarHorizontal = true;
	node->scrollBarVertical = true;
	node->scrollBarAutoHide = true;
	node->fontSize = 14.0;
	node->selectedIndex = -1;
	node->refreshRateMillihertz = 60000;
	node->gridColumn = -1;
	node->gridRow = -1;
	btrcWebDomCopyString(node->text, sizeof(node->text), text);
	if (kind == BTRC_WEB_DOM_ELEMENT_CANVAS) {
		snprintf(node->selector, sizeof(node->selector), "#btrc-gpu-canvas-%d", id);
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementCreate(id, kind, node->text, node->selector);
#endif
	return id;
}

void btrcWebDomElementDestroy(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	if (node->isSheet) {
		btrcWebDomWindowDismissSheet(elementId);
	}
	if (node->displayFrameActive) {
		btrcWebDomWindowSetDisplayFrameActive(elementId, false);
	}
	if (node->kind == BTRC_WEB_DOM_ELEMENT_WINDOW) {
		btrcWebDomModesForgetWindow(elementId);
	}
	if (node->parentId > 0) {
		btrcWebDomElementRemoveChild(node->parentId, elementId);
	}
	for (int i = 0; i < node->childCount; i++) {
		BtrcWebDomNode* child = btrcWebDomNodeLookup(node->children[i]);
		if (child != NULL && child->parentId == elementId) {
			child->parentId = 0;
		}
	}
	free(node->imagePixels);
	node->imagePixels = NULL;
#ifdef __EMSCRIPTEN__
	btrcJsElementDestroy(elementId);
#endif
	memset(node, 0, sizeof(*node));
}

bool btrcWebDomElementExists(int elementId) {
	return btrcWebDomNodeLookup(elementId) != NULL;
}

void btrcWebDomElementMountRoot(int elementId, bool visible) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->visible = visible;
#ifdef __EMSCRIPTEN__
	btrcJsElementMountRoot(elementId, visible ? 1 : 0);
#endif
}

bool btrcWebDomWindowPresentSheet(int windowId, int parentWindowId) {
	BtrcWebDomNode* sheet = btrcWebDomNodeLookup(windowId);
	BtrcWebDomNode* parent = btrcWebDomNodeLookup(parentWindowId);
	if (sheet == NULL || parent == NULL || windowId == parentWindowId) {
		return false;
	}
	sheet->isSheet = true;
	sheet->sheetParentId = parentWindowId;
	sheet->visible = true;
#ifdef __EMSCRIPTEN__
	btrcJsWindowPresentSheet(windowId, parentWindowId);
#endif
	return true;
}

void btrcWebDomWindowDismissSheet(int windowId) {
	BtrcWebDomNode* sheet = btrcWebDomNodeLookup(windowId);
	if (sheet == NULL) {
		return;
	}
	sheet->isSheet = false;
	sheet->sheetParentId = 0;
#ifdef __EMSCRIPTEN__
	btrcJsWindowDismissSheet(windowId);
#endif
}

bool btrcWebDomWindowIsSheet(int windowId) {
	BtrcWebDomNode* sheet = btrcWebDomNodeLookup(windowId);
	return sheet != NULL && sheet->isSheet;
}

int btrcWebDomWindowSheetParent(int windowId) {
	BtrcWebDomNode* sheet = btrcWebDomNodeLookup(windowId);
	return (sheet != NULL && sheet->isSheet) ? sheet->sheetParentId : 0;
}

void btrcWebDomWindowSetAppearance(int elementId, int appearance) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	if (appearance < BTRC_WEB_DOM_APPEARANCE_SYSTEM || appearance > BTRC_WEB_DOM_APPEARANCE_DARK) {
		appearance = BTRC_WEB_DOM_APPEARANCE_SYSTEM;
	}
	node->appearance = appearance;
#ifdef __EMSCRIPTEN__
	btrcJsWindowSetAppearance(elementId, appearance);
#endif
}

int btrcWebDomWindowAppearance(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->appearance : BTRC_WEB_DOM_APPEARANCE_SYSTEM;
}

void btrcWebDomWindowSetDisplayFrameActive(int windowId, bool active) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	if (node == NULL) {
		return;
	}
	if (node->displayFrameActive == active) {
		return;
	}
	node->displayFrameActive = active;
#ifdef __EMSCRIPTEN__
	btrcJsWindowSetDisplayFrameActive(windowId, active ? 1 : 0);
#endif
}

bool btrcWebDomWindowIsDisplayFrameActive(int windowId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	return node != NULL && node->displayFrameActive;
}

int btrcWebDomWindowRefreshRateMillihertz(int windowId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	if (node != NULL && node->refreshRateMillihertz > 0) {
		return node->refreshRateMillihertz;
	}
	return 60000;
}

void btrcWebDomWindowBeginBatchUpdates(int windowId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	if (node == NULL) {
		return;
	}
	if (node->batchDepth == 0) {
#ifdef __EMSCRIPTEN__
		btrcJsWindowSetBatchActive(windowId, 1);
#endif
	}
	node->batchDepth++;
}

void btrcWebDomWindowEndBatchUpdates(int windowId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	if (node == NULL || node->batchDepth <= 0) {
		return;
	}
	node->batchDepth--;
	if (node->batchDepth == 0) {
#ifdef __EMSCRIPTEN__
		btrcJsWindowSetBatchActive(windowId, 0);
#endif
	}
}

int btrcWebDomWindowBatchDepth(int windowId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	return node != NULL ? node->batchDepth : 0;
}

bool btrcWebDomPushDisplayFrame(
	int windowId,
	uint64_t timestampNs,
	uint64_t targetTimestampNs,
	int refreshRateMillihertz,
	double displayScale,
	uint64_t sequence
) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(windowId);
	if (node != NULL && refreshRateMillihertz > 0) {
		node->refreshRateMillihertz = refreshRateMillihertz;
	}
	if (gWebDomState.eventCount >= BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY) {
		return false;
	}
	int slot = (gWebDomState.eventHead + gWebDomState.eventCount) % BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY;
	BtrcWebDomEventRecord* record = &gWebDomState.events[slot];
	memset(record, 0, sizeof(*record));
	record->kind = BTRC_WEB_DOM_EVENT_DISPLAY_FRAME;
	record->targetId = windowId;
	record->value = displayScale > 0.0 ? displayScale : btrcWebDomDevicePixelRatio();
	record->intData = refreshRateMillihertz > 0 ? refreshRateMillihertz : 60000;
	record->timestampNs = timestampNs;
	record->targetTimestampNs = targetTimestampNs;
	record->sequence = sequence;
	gWebDomState.eventCount++;
	btrcWebDomEventQueued();
	btrcWebTelemetryRecordRafFrame(timestampNs, 0.0, record->intData);
	return true;
}

void btrcWebDomElementAppendChild(int parentId, int childId) {
	BtrcWebDomNode* parent = btrcWebDomNodeLookup(parentId);
	if (parent == NULL) {
		return;
	}
	btrcWebDomElementInsertBefore(parentId, childId, parent->childCount);
}

void btrcWebDomElementInsertBefore(int parentId, int childId, int index) {
	BtrcWebDomNode* parent = btrcWebDomNodeLookup(parentId);
	BtrcWebDomNode* child = btrcWebDomNodeLookup(childId);
	if (parent == NULL || child == NULL || parentId == childId) {
		return;
	}
	if (child->parentId > 0) {
		btrcWebDomElementRemoveChild(child->parentId, childId);
	}
	if (parent->childCount >= BTRC_WEB_DOM_MAX_CHILDREN) {
		return;
	}
	int clamped = index;
	if (clamped < 0) {
		clamped = 0;
	}
	if (clamped > parent->childCount) {
		clamped = parent->childCount;
	}
	for (int i = parent->childCount; i > clamped; i--) {
		parent->children[i] = parent->children[i - 1];
	}
	parent->children[clamped] = childId;
	parent->childCount++;
	child->parentId = parentId;
#ifdef __EMSCRIPTEN__
	btrcJsElementInsertChild(parentId, childId, clamped);
#endif
}

void btrcWebDomElementRemoveChild(int parentId, int childId) {
	BtrcWebDomNode* parent = btrcWebDomNodeLookup(parentId);
	BtrcWebDomNode* child = btrcWebDomNodeLookup(childId);
	if (parent == NULL) {
		return;
	}
	int found = -1;
	for (int i = 0; i < parent->childCount; i++) {
		if (parent->children[i] == childId) {
			found = i;
			break;
		}
	}
	if (found >= 0) {
		for (int i = found; i + 1 < parent->childCount; i++) {
			parent->children[i] = parent->children[i + 1];
		}
		parent->childCount--;
		parent->children[parent->childCount] = 0;
	}
	if (child != NULL && child->parentId == parentId) {
		child->parentId = 0;
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementRemoveChild(parentId, childId);
#endif
}

int btrcWebDomElementChildCount(int parentId) {
	BtrcWebDomNode* parent = btrcWebDomNodeLookup(parentId);
	return parent != NULL ? parent->childCount : 0;
}

void btrcWebDomElementSetRect(int elementId, double x, double y, double width, double height) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->x = x;
	node->y = y;
	node->width = width > 0.0 ? width : 0.0;
	node->height = height > 0.0 ? height : 0.0;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetRect(elementId, node->x, node->y, node->width, node->height);
#endif
}

void btrcWebDomElementSetVisible(int elementId, bool visible) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->visible = visible;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetVisible(elementId, visible ? 1 : 0);
#endif
}

void btrcWebDomElementSetEnabled(int elementId, bool enabled) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->enabled = enabled;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetEnabled(elementId, enabled ? 1 : 0);
#endif
}

void btrcWebDomElementSetCursor(int elementId, int cursorKind) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->cursorKind = cursorKind;
	node->pixelCursor = false;
	const char* css = btrcWebDomCursorCss(cursorKind);
	(void)css;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetCursor(elementId, css);
#endif
}

bool btrcWebDomElementSetPixelCursor(int elementId, const unsigned char* rgba, int width, int height, int hotX, int hotY, double scale) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return false;
	}
	if (rgba == NULL) {
		btrcWebDomElementSetCursor(elementId, BTRC_WEB_DOM_CURSOR_DEFAULT);
		return true;
	}
	bool taken = width > 0 && height > 0 && width <= BTRC_WEB_DOM_MAX_CURSOR_PIXELS && height <= BTRC_WEB_DOM_MAX_CURSOR_PIXELS
		&& isfinite(scale) && scale > 0.0;
	double drawnWidth = taken ? (double)width / scale : 0.0;
	double drawnHeight = taken ? (double)height / scale : 0.0;
	if (!taken || drawnWidth < 1.0 || drawnHeight < 1.0 || drawnWidth > BTRC_WEB_DOM_MAX_CURSOR_CSS || drawnHeight > BTRC_WEB_DOM_MAX_CURSOR_CSS) {
		btrcWebDomElementSetCursor(elementId, node->cursorKind);
		return false;
	}
#ifdef __EMSCRIPTEN__
	/* The hot spot is kept inside the image. With image-set() and for the
	 * resampled image it is given in the drawn cursor's CSS pixels. */
	int imageHotX = hotX < 0 ? 0 : (hotX >= width ? width - 1 : hotX);
	int imageHotY = hotY < 0 ? 0 : (hotY >= height ? height - 1 : hotY);
	int wholeWidth = (int)(drawnWidth + 0.5);
	int wholeHeight = (int)(drawnHeight + 0.5);
	int drawnHotX = (int)((double)imageHotX / scale + 0.5);
	int drawnHotY = (int)((double)imageHotY / scale + 0.5);
	if (drawnHotX >= wholeWidth) {
		drawnHotX = wholeWidth - 1;
	}
	if (drawnHotY >= wholeHeight) {
		drawnHotY = wholeHeight - 1;
	}
	const char* standard = btrcWebDomCursorCss(node->cursorKind);
	if (!btrcJsElementSetPixelCursor(elementId, rgba, width, height, wholeWidth, wholeHeight, imageHotX, imageHotY, drawnHotX, drawnHotY, scale, standard)) {
		btrcWebDomElementSetCursor(elementId, node->cursorKind);
		return false;
	}
#else
	(void)hotX;
	(void)hotY;
#endif
	node->pixelCursor = true;
	node->pixelCursorWidth = drawnWidth;
	node->pixelCursorHeight = drawnHeight;
	return true;
}

bool btrcWebDomElementPixelCursorSize(int elementId, double* width, double* height) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL || !node->pixelCursor) {
		return false;
	}
	if (width != NULL) {
		*width = node->pixelCursorWidth;
	}
	if (height != NULL) {
		*height = node->pixelCursorHeight;
	}
	return true;
}

void btrcWebDomElementSetFont(int elementId, double sizePoints, bool bold) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->fontSize = sizePoints;
	node->bold = bold;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetFont(elementId, sizePoints, bold ? 1 : 0);
#endif
}

void btrcWebDomElementSetText(int elementId, const char* text) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->text, sizeof(node->text), text);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetText(elementId, node->kind, node->text);
#endif
}

const char* btrcWebDomElementText(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->text : "";
}

void btrcWebDomElementSetPlaceholder(int elementId, const char* placeholder) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->placeholder, sizeof(node->placeholder), placeholder);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetPlaceholder(elementId, node->placeholder);
#endif
}

void btrcWebDomElementSetTooltip(int elementId, const char* tooltip) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->tooltip, sizeof(node->tooltip), tooltip);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetTooltip(elementId, node->tooltip);
#endif
}

void btrcWebDomElementSetAccessibilityLabel(int elementId, const char* label) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->accessibilityLabel, sizeof(node->accessibilityLabel), label);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetAccessibilityLabel(elementId, node->accessibilityLabel);
#endif
}

void btrcWebDomElementFocus(int elementId) {
	if (btrcWebDomNodeLookup(elementId) == NULL) {
		return;
	}
	gWebDomState.focusedElementId = elementId;
#ifdef __EMSCRIPTEN__
	btrcJsElementFocus(elementId);
#endif
}

void btrcWebDomElementSetButtonRole(int elementId, int role) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->buttonRole = (role >= 0 && role <= 3) ? role : 0;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetButtonRole(elementId, node->buttonRole);
#endif
}

void btrcWebDomElementSetButtonSymbol(int elementId, const char* symbolName, const char* svgMarkup) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->symbolName, sizeof(node->symbolName), symbolName);
	btrcWebDomCopyString(node->symbolSvg, sizeof(node->symbolSvg), svgMarkup);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetButtonSymbol(elementId, node->symbolName, node->symbolSvg, node->text);
#endif
}

const char* btrcWebDomElementButtonSymbol(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->symbolName : "";
}

const char* btrcWebDomElementButtonSvg(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->symbolSvg : "";
}

void btrcWebDomElementSetMonospacedDigits(int elementId, bool enabled) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->monospacedDigits = enabled;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetMonospacedDigits(elementId, enabled ? 1 : 0);
#endif
}

void btrcWebDomElementSetTextColor(int elementId, bool custom, int red, int green, int blue, int alpha) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->hasTextColor = custom;
	node->textColor[0] = btrcWebDomClampByte(red);
	node->textColor[1] = btrcWebDomClampByte(green);
	node->textColor[2] = btrcWebDomClampByte(blue);
	node->textColor[3] = btrcWebDomClampByte(alpha);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetTextColor(elementId, custom ? 1 : 0, node->textColor[0], node->textColor[1], node->textColor[2], node->textColor[3]);
#endif
}

void btrcWebDomElementSetAlignment(int elementId, int alignment) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->textAlignment = (alignment >= 0 && alignment <= 2) ? alignment : 0;
	node->centered = node->textAlignment == 1;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetAlignment(elementId, node->textAlignment);
#endif
}

int btrcWebDomElementAlignment(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->textAlignment : 0;
}

void btrcWebDomElementSetSelected(int elementId, bool selected) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->selected = selected;
#ifdef __EMSCRIPTEN__
		btrcJsElementSetSelected(elementId, selected ? 1 : 0);
#endif
	}
}

void btrcWebDomElementSetCentered(int elementId, bool centered) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->centered = centered;
		node->textAlignment = centered ? 1 : 0;
#ifdef __EMSCRIPTEN__
		btrcJsElementSetAlignment(elementId, node->textAlignment);
#endif
	}
}

void btrcWebDomElementSetWrapping(int elementId, bool wrapping) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->wrapping = wrapping;
#ifdef __EMSCRIPTEN__
		btrcJsElementSetWrapping(elementId, wrapping ? 1 : 0);
#endif
	}
}

void btrcWebDomElementSetSecondary(int elementId, bool secondary) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->secondary = secondary;
#ifdef __EMSCRIPTEN__
		btrcJsElementSetSecondary(elementId, secondary ? 1 : 0);
#endif
	}
}

void btrcWebDomElementSetBordered(int elementId, bool bordered) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->bordered = bordered;
#ifdef __EMSCRIPTEN__
		btrcJsElementSetBordered(elementId, bordered ? 1 : 0);
#endif
	}
}

bool btrcWebDomElementIsBordered(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL && node->bordered;
}

void btrcWebDomElementSetTransparent(int elementId, bool transparent) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node != NULL) {
		node->transparent = transparent;
#ifdef __EMSCRIPTEN__
		btrcJsElementSetTransparent(elementId, transparent ? 1 : 0);
#endif
	}
}

void btrcWebDomElementSetProgressColor(int elementId, bool custom, int red, int green, int blue, int alpha) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->hasProgressColor = custom;
	node->progressColor[0] = btrcWebDomClampByte(red);
	node->progressColor[1] = btrcWebDomClampByte(green);
	node->progressColor[2] = btrcWebDomClampByte(blue);
	node->progressColor[3] = btrcWebDomClampByte(alpha);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetProgressColor(
		elementId,
		custom ? 1 : 0,
		node->progressColor[0],
		node->progressColor[1],
		node->progressColor[2],
		node->progressColor[3]
	);
#endif
}

bool btrcWebDomElementHasProgressColor(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL && node->hasProgressColor;
}

void btrcWebDomElementSetSliderAccentColor(int elementId, bool custom, int red, int green, int blue, int alpha) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->hasSliderAccentColor = custom;
	node->sliderAccentColor[0] = btrcWebDomClampByte(red);
	node->sliderAccentColor[1] = btrcWebDomClampByte(green);
	node->sliderAccentColor[2] = btrcWebDomClampByte(blue);
	node->sliderAccentColor[3] = btrcWebDomClampByte(alpha);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetSliderAccentColor(
		elementId,
		custom ? 1 : 0,
		node->sliderAccentColor[0],
		node->sliderAccentColor[1],
		node->sliderAccentColor[2],
		node->sliderAccentColor[3]
	);
#endif
}

bool btrcWebDomElementHasSliderAccentColor(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL && node->hasSliderAccentColor;
}

void btrcWebDomElementSetSliderTrackColor(int elementId, bool custom, int red, int green, int blue, int alpha) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->hasSliderTrackColor = custom;
	node->sliderTrackColor[0] = btrcWebDomClampByte(red);
	node->sliderTrackColor[1] = btrcWebDomClampByte(green);
	node->sliderTrackColor[2] = btrcWebDomClampByte(blue);
	node->sliderTrackColor[3] = btrcWebDomClampByte(alpha);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetSliderTrackColor(
		elementId,
		custom ? 1 : 0,
		node->sliderTrackColor[0],
		node->sliderTrackColor[1],
		node->sliderTrackColor[2],
		node->sliderTrackColor[3]
	);
#endif
}

bool btrcWebDomElementHasSliderTrackColor(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL && node->hasSliderTrackColor;
}

void btrcWebDomElementSetFlexLayout(int elementId, bool vertical, double spacing, int alignment) {
	if (btrcWebDomNodeLookup(elementId) == NULL) {
		return;
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementSetFlexLayout(elementId, vertical ? 1 : 0, spacing, alignment);
#else
	(void)vertical;
	(void)spacing;
	(void)alignment;
#endif
}

void btrcWebDomElementSetPadding(int elementId, double top, double right, double bottom, double left) {
	if (btrcWebDomNodeLookup(elementId) == NULL) {
		return;
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementSetPadding(elementId, top, right, bottom, left);
#else
	(void)top;
	(void)right;
	(void)bottom;
	(void)left;
#endif
}

void btrcWebDomElementSetPanelStyle(int elementId, int red, int green, int blue, int alpha, double radius, int appearance) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->hasPanelFill = true;
	node->panelFill[0] = btrcWebDomClampByte(red);
	node->panelFill[1] = btrcWebDomClampByte(green);
	node->panelFill[2] = btrcWebDomClampByte(blue);
	node->panelFill[3] = btrcWebDomClampByte(alpha);
	node->panelRadius = radius > 0.0 ? radius : 0.0;
	node->appearance = (appearance >= 0 && appearance <= 2) ? appearance : 0;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetPanelStyle(
		elementId,
		node->panelFill[0],
		node->panelFill[1],
		node->panelFill[2],
		node->panelFill[3],
		node->panelRadius,
		node->appearance
	);
#endif
}

void btrcWebDomElementSetPanelBorder(int elementId, int red, int green, int blue, int alpha, double width) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->borderColor[0] = btrcWebDomClampByte(red);
	node->borderColor[1] = btrcWebDomClampByte(green);
	node->borderColor[2] = btrcWebDomClampByte(blue);
	node->borderColor[3] = btrcWebDomClampByte(alpha);
	node->borderWidth = width > 0.0 ? width : 0.0;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetPanelBorder(
		elementId,
		node->borderColor[0],
		node->borderColor[1],
		node->borderColor[2],
		node->borderColor[3],
		node->borderWidth
	);
#endif
}

void btrcWebDomElementSetGridLayout(int elementId, int columns, int rows, double columnSpacing, double rowSpacing) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	if (node->gridColumns[0] == '\0' && columns > 0) {
		snprintf(node->gridColumns, sizeof(node->gridColumns), "repeat(%d, auto)", columns);
	}
	if (node->gridRows[0] == '\0' && rows > 0) {
		snprintf(node->gridRows, sizeof(node->gridRows), "repeat(%d, auto)", rows);
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementSetGridLayout(elementId, columns, rows, columnSpacing, rowSpacing);
#else
	(void)columnSpacing;
	(void)rowSpacing;
#endif
}

void btrcWebDomElementSetGridTracks(int elementId, const char* columnTemplate, const char* rowTemplate) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->gridColumns, sizeof(node->gridColumns), columnTemplate);
	btrcWebDomCopyString(node->gridRows, sizeof(node->gridRows), rowTemplate);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetGridTracks(elementId, node->gridColumns, node->gridRows);
#endif
}

void btrcWebDomElementSetGridCell(int elementId, int column, int row, bool hidden) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->gridColumn = column;
	node->gridRow = row;
	node->gridHidden = hidden;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetGridCell(elementId, column, row, hidden ? 1 : 0);
#endif
}

const char* btrcWebDomElementGridColumns(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->gridColumns : "";
}

const char* btrcWebDomElementGridRows(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->gridRows : "";
}

int btrcWebDomElementGridColumn(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->gridColumn : -1;
}

int btrcWebDomElementGridRow(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->gridRow : -1;
}

bool btrcWebDomElementGridHidden(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL && node->gridHidden;
}

void btrcWebDomElementSetScrollSize(int elementId, double width, double height) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->scrollWidth = width > 0.0 ? width : 0.0;
	node->scrollHeight = height > 0.0 ? height : 0.0;
}

void btrcWebDomElementSetScrollOffset(int elementId, double x, double y) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->scrollX = x > 0.0 ? x : 0.0;
	node->scrollY = y > 0.0 ? y : 0.0;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetScrollOffset(elementId, node->scrollX, node->scrollY);
#endif
}

void btrcWebDomElementSetScrollBars(int elementId, bool horizontal, bool vertical, bool autoHide) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->scrollBarHorizontal = horizontal;
	node->scrollBarVertical = vertical;
	node->scrollBarAutoHide = autoHide;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetScrollBars(elementId, horizontal ? 1 : 0, vertical ? 1 : 0, autoHide ? 1 : 0);
#endif
}

void btrcWebDomElementSetRange(int elementId, double minimum, double maximum, double step) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->minimum = minimum;
	node->maximum = maximum;
	node->step = step;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetRange(elementId, minimum, maximum, step);
#endif
}

void btrcWebDomElementSetValue(int elementId, double value) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->value = value;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetValue(elementId, value);
#endif
}

void btrcWebDomElementSetSliderDefault(int elementId, bool hasDefault, double defaultValue) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->hasSliderDefault = hasDefault;
	node->sliderDefaultValue = hasDefault ? defaultValue : 0.0;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetSliderDefault(elementId, hasDefault ? 1 : 0, node->sliderDefaultValue);
#endif
}

bool btrcWebDomElementHasSliderDefault(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL && node->hasSliderDefault;
}

double btrcWebDomElementSliderDefault(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return (node != NULL && node->hasSliderDefault) ? node->sliderDefaultValue : 0.0;
}

void btrcWebDomElementClearOptions(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->optionCount = 0;
	node->selectedIndex = -1;
#ifdef __EMSCRIPTEN__
	btrcJsElementClearOptions(elementId);
#endif
}

void btrcWebDomElementAddOption(int elementId, const char* key, const char* title, bool enabled) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->optionCount++;
#ifdef __EMSCRIPTEN__
	btrcJsElementAddOption(elementId, key != NULL ? key : "", title != NULL ? title : "", enabled ? 1 : 0);
#else
	(void)key;
	(void)title;
	(void)enabled;
#endif
}

void btrcWebDomElementSetSelectedIndex(int elementId, int index) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->selectedIndex = index;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetSelectedIndex(elementId, index);
#endif
}

void btrcWebDomElementSetImageRGBA(int elementId, int width, int height, const unsigned char* pixels) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	free(node->imagePixels);
	node->imagePixels = NULL;
	node->imagePixelBytes = 0U;
	if (width <= 0 || height <= 0 || pixels == NULL || width > BTRC_WEB_DOM_MAX_RASTER_DIM || height > BTRC_WEB_DOM_MAX_RASTER_DIM) {
		node->pixelWidth = 0;
		node->pixelHeight = 0;
#ifdef __EMSCRIPTEN__
		btrcJsElementSetImageRGBA(elementId, 0, 0, NULL);
#endif
		return;
	}
	size_t byteCount = (size_t)width * (size_t)height * 4U;
	unsigned char* copy = (unsigned char*)malloc(byteCount);
	if (copy != NULL) {
		memcpy(copy, pixels, byteCount);
		node->imagePixels = copy;
		node->imagePixelBytes = byteCount;
	}
	node->pixelWidth = width;
	node->pixelHeight = height;
#ifdef __EMSCRIPTEN__
	btrcJsElementSetImageRGBA(elementId, width, height, pixels);
#endif
}

void btrcWebDomElementSetIframeSrcDoc(int elementId, const char* htmlDocument) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->text, sizeof(node->text), htmlDocument);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetIframeSrcDoc(elementId, node->text);
#endif
}

void btrcWebDomElementSetIframeAllowedOrigins(int elementId, const char* packedOrigins) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	btrcWebDomCopyString(node->allowedOrigins, sizeof(node->allowedOrigins), packedOrigins);
#ifdef __EMSCRIPTEN__
	btrcJsElementSetIframeAllowedOrigins(elementId, node->allowedOrigins);
#endif
}

const char* btrcWebDomElementIframeAllowedOrigins(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->allowedOrigins : "";
}

void btrcWebDomElementPostIframeMessage(int elementId, const char* json) {
	if (btrcWebDomNodeLookup(elementId) == NULL) {
		return;
	}
#ifdef __EMSCRIPTEN__
	btrcJsElementPostIframeMessage(elementId, json != NULL ? json : "null");
#else
	(void)json;
#endif
}

bool btrcWebDomClipboardWrite(const char* text) {
	btrcWebDomCopyString(gWebDomState.clipboard, sizeof(gWebDomState.clipboard), text);
	gWebDomState.clipboardHasText = true;
#ifdef __EMSCRIPTEN__
	btrcJsClipboardWrite(gWebDomState.clipboard);
#endif
	return true;
}

const char* btrcWebDomClipboardRead(void) {
	return gWebDomState.clipboard;
}

bool btrcWebDomClipboardHasText(void) {
	return gWebDomState.clipboardHasText || gWebDomState.clipboard[0] != '\0';
}

void btrcWebDomAlert(const char* title, const char* message) {
#ifdef __EMSCRIPTEN__
	btrcJsAlert(title != NULL ? title : "", message != NULL ? message : "");
#else
	(void)title;
	(void)message;
#endif
}

int btrcWebDomConfirm(const char* title, const char* message) {
	return btrcWebDomConfirmButtons(title, message, "OK\x1f" "Cancel", 2);
}

int btrcWebDomConfirmButtons(const char* title, const char* message, const char* packedButtons, int count) {
	gWebDomState.mock.lastConfirmButtonCount = count;
	btrcWebDomCopyString(gWebDomState.mock.lastConfirmButtons, sizeof(gWebDomState.mock.lastConfirmButtons), packedButtons != NULL ? packedButtons : "");
#ifdef __EMSCRIPTEN__
	return btrcJsConfirmButtons(
		title != NULL ? title : "",
		message != NULL ? message : "",
		packedButtons != NULL ? packedButtons : "OK",
		count > 0 ? count : 1
	);
#else
	(void)title;
	(void)message;
	if (gWebDomState.mock.dialogConfigured) {
		int idx = gWebDomState.mock.confirmIndex;
		return (idx >= 0 && idx < count) ? idx : -1;
	}
	return count > 0 ? 0 : -1;
#endif
}

char* btrcWebDomPrompt(
	const char* title,
	const char* message,
	const char* defaultValue,
	const char* placeholder,
	const char* confirmLabel,
	const char* cancelLabel
) {
	btrcWebDomCopyString(gWebDomState.mock.lastPromptDefault, sizeof(gWebDomState.mock.lastPromptDefault), defaultValue != NULL ? defaultValue : "");
#ifdef __EMSCRIPTEN__
	int ok = btrcJsPrompt(
		title != NULL ? title : "",
		message != NULL ? message : "",
		defaultValue != NULL ? defaultValue : "",
		placeholder != NULL ? placeholder : "",
		(confirmLabel != NULL && confirmLabel[0] != '\0') ? confirmLabel : "OK",
		(cancelLabel != NULL && cancelLabel[0] != '\0') ? cancelLabel : "Cancel"
	);
	if (ok == 0) {
		return NULL;
	}
	return btrcWebDomDupString(gWebDomJsScratch, strlen(gWebDomJsScratch));
#else
	(void)title;
	(void)message;
	(void)placeholder;
	(void)confirmLabel;
	(void)cancelLabel;
	if (gWebDomState.mock.dialogConfigured) {
		if (!gWebDomState.mock.promptConfirmed) {
			return NULL;
		}
		return btrcWebDomDupString(gWebDomState.mock.promptText, strlen(gWebDomState.mock.promptText));
	}
	const char* fallback = defaultValue != NULL ? defaultValue : "";
	return btrcWebDomDupString(fallback, strlen(fallback));
#endif
}

void btrcWebDomFreeString(char* text) {
	free(text);
}

void btrcWebDomTestSetDialogMock(int confirmIndex, bool promptConfirmed, const char* promptText) {
	gWebDomState.mock.dialogConfigured = true;
	gWebDomState.mock.confirmIndex = confirmIndex;
	gWebDomState.mock.promptConfirmed = promptConfirmed;
	btrcWebDomCopyString(gWebDomState.mock.promptText, sizeof(gWebDomState.mock.promptText), promptText != NULL ? promptText : "");
}

void btrcWebDomTestResetDialogMock(void) {
	gWebDomState.mock.dialogConfigured = false;
	gWebDomState.mock.confirmIndex = 0;
	gWebDomState.mock.promptConfirmed = true;
	gWebDomState.mock.promptText[0] = '\0';
	gWebDomState.mock.lastConfirmButtonCount = 0;
	gWebDomState.mock.lastConfirmButtons[0] = '\0';
	gWebDomState.mock.lastPromptDefault[0] = '\0';
}

int btrcWebDomTestLastConfirmButtonCount(void) { return gWebDomState.mock.lastConfirmButtonCount; }
const char* btrcWebDomTestLastConfirmButtons(void) { return gWebDomState.mock.lastConfirmButtons; }
const char* btrcWebDomTestLastPromptDefault(void) { return gWebDomState.mock.lastPromptDefault; }

/* DOM MenuBar, ContextMenu, shortcut dispatch and standard edit responder. */

int btrcWebDomMenuCreate(int token, bool isBar) {
	if (!gWebDomState.initialized) {
		btrcWebDomInit();
	}
	int id = 0;
	for (int probe = 0; probe < BTRC_WEB_DOM_MAX_MENUS - 1; probe++) {
		int candidate = ((gWebDomState.nextMenuId - 1 + probe) % (BTRC_WEB_DOM_MAX_MENUS - 1)) + 1;
		if (candidate <= 0) {
			candidate = 1;
		}
		if (!gWebDomState.menus[candidate].active) {
			id = candidate;
			gWebDomState.nextMenuId = (candidate % (BTRC_WEB_DOM_MAX_MENUS - 1)) + 1;
			break;
		}
	}
	if (id == 0) {
		return 0;
	}
	BtrcWebDomMenu* menu = &gWebDomState.menus[id];
	memset(menu, 0, sizeof(*menu));
	menu->active = true;
	menu->isBar = isBar;
	menu->token = token;
#ifdef __EMSCRIPTEN__
	btrcJsMenuCreate(id, isBar ? 1 : 0);
#endif
	return id;
}

int btrcWebDomMenuAddItem(
	int menuId,
	int parentRow,
	int kind,
	int actionId,
	const char* title,
	bool enabled,
	bool checked,
	const char* key,
	int modifiers,
	const char* shortcut,
	int standardAction
) {
	BtrcWebDomMenu* menu = btrcWebDomMenuLookup(menuId);
	if (menu == NULL || parentRow < 0 || parentRow > menu->itemCount) {
		return 0;
	}
	if (kind < BTRC_WEB_DOM_MENU_ITEM_ACTION || kind > BTRC_WEB_DOM_MENU_ITEM_STANDARD_EDIT) {
		return 0;
	}
	if (parentRow > 0 && menu->items[parentRow - 1].kind != BTRC_WEB_DOM_MENU_ITEM_SUBMENU) {
		return 0;
	}
	if (menu->itemCount >= menu->itemCapacity) {
		int nextCap = menu->itemCapacity > 0 ? menu->itemCapacity * 2 : 16;
		BtrcWebDomMenuItem* grown = (BtrcWebDomMenuItem*)realloc(menu->items, (size_t)nextCap * sizeof(BtrcWebDomMenuItem));
		if (grown == NULL) {
			return 0;
		}
		menu->items = grown;
		menu->itemCapacity = nextCap;
	}
	BtrcWebDomMenuItem* row = &menu->items[menu->itemCount];
	memset(row, 0, sizeof(*row));
	row->parentRow = parentRow;
	row->kind = kind;
	row->actionId = actionId;
	row->enabled = enabled;
	row->checked = checked;
	row->modifiers = modifiers;
	row->keyCode = btrcWebDomKeyCodeFromName(key);
	row->standardAction = standardAction;
	btrcWebDomCopyString(row->title, sizeof(row->title), title);
	btrcWebDomCopyString(row->key, sizeof(row->key), key);
	btrcWebDomCopyString(row->shortcut, sizeof(row->shortcut), shortcut);
	menu->itemCount++;
#ifdef __EMSCRIPTEN__
	btrcJsMenuAddItem(
		menuId,
		parentRow,
		kind,
		actionId,
		row->title,
		enabled ? 1 : 0,
		checked ? 1 : 0,
		row->shortcut,
		standardAction
	);
#endif
	return menu->itemCount;
}

bool btrcWebDomMenuInstallBar(int menuId) {
	BtrcWebDomMenu* menu = btrcWebDomMenuLookup(menuId);
	if (menu == NULL || !menu->isBar) {
		return false;
	}
	if (gWebDomState.activeMenuBarId > 0 && gWebDomState.activeMenuBarId != menuId) {
		BtrcWebDomMenu* prev = btrcWebDomMenuLookup(gWebDomState.activeMenuBarId);
		if (prev != NULL) {
			prev->presented = false;
		}
	}
	gWebDomState.activeMenuBarId = menuId;
	menu->presented = true;
#ifdef __EMSCRIPTEN__
	btrcJsMenuInstallBar(menuId);
#endif
	return true;
}

bool btrcWebDomMenuShowContext(int menuId, int anchorElementId, double x, double y) {
	BtrcWebDomMenu* menu = btrcWebDomMenuLookup(menuId);
	if (menu == NULL || menu->isBar) {
		return false;
	}
	if (gWebDomState.activeContextMenuId > 0 && gWebDomState.activeContextMenuId != menuId) {
		BtrcWebDomMenu* prev = btrcWebDomMenuLookup(gWebDomState.activeContextMenuId);
		if (prev != NULL) {
			prev->presented = false;
		}
	}
	gWebDomState.activeContextMenuId = menuId;
	menu->presented = true;
	menu->anchorElementId = anchorElementId;
	menu->anchorX = x;
	menu->anchorY = y;
#ifdef __EMSCRIPTEN__
	btrcJsMenuShowContext(menuId, anchorElementId, x, y);
#endif
	return true;
}

void btrcWebDomMenuDismiss(int menuId) {
	BtrcWebDomMenu* menu = btrcWebDomMenuLookup(menuId);
	if (menu == NULL) {
		return;
	}
	menu->presented = false;
	if (gWebDomState.activeMenuBarId == menuId) {
		gWebDomState.activeMenuBarId = 0;
	}
	if (gWebDomState.activeContextMenuId == menuId) {
		gWebDomState.activeContextMenuId = 0;
	}
#ifdef __EMSCRIPTEN__
	btrcJsMenuDismiss(menuId);
#endif
}

void btrcWebDomMenuDestroy(int menuId) {
	BtrcWebDomMenu* menu = btrcWebDomMenuLookup(menuId);
	if (menu == NULL) {
		return;
	}
	btrcWebDomMenuDismiss(menuId);
#ifdef __EMSCRIPTEN__
	btrcJsMenuDestroy(menuId);
#endif
	free(menu->items);
	memset(menu, 0, sizeof(*menu));
}

int btrcWebDomMenuItemCount(int menuId) {
	BtrcWebDomMenu* menu = btrcWebDomMenuLookup(menuId);
	return menu != NULL ? menu->itemCount : 0;
}

bool btrcWebDomMenuIsActive(int menuId) {
	BtrcWebDomMenu* menu = btrcWebDomMenuLookup(menuId);
	return menu != NULL && menu->presented;
}

int btrcWebDomMenuActiveBarId(void) {
	return gWebDomState.activeMenuBarId;
}

int btrcWebDomMenuActiveContextId(void) {
	return gWebDomState.activeContextMenuId;
}

bool btrcWebDomMenuTriggerShortcut(int keyCode, int modifiers) {
	if (keyCode <= 0 || gWebDomState.activeMenuBarId <= 0) {
		return false;
	}
	BtrcWebDomMenu* bar = btrcWebDomMenuLookup(gWebDomState.activeMenuBarId);
	if (bar == NULL || !bar->presented) {
		return false;
	}
	for (int i = 0; i < bar->itemCount; i++) {
		const BtrcWebDomMenuItem* item = &bar->items[i];
		if (item->keyCode != keyCode || item->modifiers != modifiers) {
			continue;
		}
		if (!btrcWebDomMenuRowEffectivelyEnabled(bar, i)) {
			continue;
		}
		if (item->kind == BTRC_WEB_DOM_MENU_ITEM_STANDARD_EDIT) {
			return btrcWebDomPerformStandardEdit(item->standardAction);
		}
		if (item->kind == BTRC_WEB_DOM_MENU_ITEM_ACTION && item->actionId > 0) {
			return btrcWebDomPushEvent(
				BTRC_WEB_DOM_EVENT_MENU_CHOSEN,
				bar->token,
				0.0,
				0.0,
				0.0,
				0.0,
				0,
				keyCode,
				modifiers,
				0.0,
				item->actionId,
				""
			);
		}
	}
	return false;
}

bool btrcWebDomPerformStandardEdit(int standardAction) {
	if (standardAction < BTRC_WEB_DOM_STANDARD_EDIT_CUT || standardAction > BTRC_WEB_DOM_STANDARD_EDIT_SELECT_ALL) {
		return false;
	}
	gWebDomState.mock.lastStandardEditAction = standardAction;
#ifdef __EMSCRIPTEN__
	return btrcJsPerformStandardEdit(standardAction) != 0;
#else
	BtrcWebDomNode* focused = btrcWebDomNodeLookup(gWebDomState.focusedElementId);
	if (focused != NULL && focused->kind == BTRC_WEB_DOM_ELEMENT_TEXT_INPUT) {
		if (standardAction == BTRC_WEB_DOM_STANDARD_EDIT_COPY) {
			btrcWebDomCopyString(gWebDomState.clipboard, sizeof(gWebDomState.clipboard), focused->text);
		} else if (standardAction == BTRC_WEB_DOM_STANDARD_EDIT_CUT) {
			btrcWebDomCopyString(gWebDomState.clipboard, sizeof(gWebDomState.clipboard), focused->text);
			focused->text[0] = '\0';
		} else if (standardAction == BTRC_WEB_DOM_STANDARD_EDIT_PASTE) {
			btrcWebDomCopyString(focused->text, sizeof(focused->text), gWebDomState.clipboard);
		}
	}
	return true;
#endif
}

/* Browser File & Directory Pickers (sync Asyncify + async nonblocking) and download flush. */

static void btrcWebDomRecordPickerRequest(
	int mode,
	const char* title,
	const char* initialDirectory,
	const char* defaultName,
	const char* filters,
	bool canCreateDirectories
) {
	gWebDomState.mock.lastMode = mode;
	btrcWebDomCopyString(gWebDomState.mock.lastTitle, sizeof(gWebDomState.mock.lastTitle), title);
	btrcWebDomCopyString(gWebDomState.mock.lastInitialDir, sizeof(gWebDomState.mock.lastInitialDir), initialDirectory);
	btrcWebDomCopyString(gWebDomState.mock.lastDefaultName, sizeof(gWebDomState.mock.lastDefaultName), defaultName);
	btrcWebDomCopyString(gWebDomState.mock.lastFilters, sizeof(gWebDomState.mock.lastFilters), filters);
	gWebDomState.mock.lastCanCreateDirs = canCreateDirectories;
}

#ifndef __EMSCRIPTEN__
static void btrcWebDomCompletePickerFromMock(int requestId, bool isDirectory, bool pushAsyncEvent) {
	BtrcWebDomPickerSlot* slot = btrcWebDomPickerLookup(requestId);
	if (slot == NULL) {
		return;
	}
	if (!gWebDomState.mock.configured) {
		slot->state = BTRC_WEB_DOM_PICKER_CANCELLED;
		slot->error[0] = '\0';
		btrcWebDomPickerClearSlotPaths(slot);
	} else {
		slot->state = gWebDomState.mock.state;
		btrcWebDomCopyString(slot->error, sizeof(slot->error), gWebDomState.mock.errorMessage);
		if (slot->state == BTRC_WEB_DOM_PICKER_SELECTED) {
			btrcWebDomPickerPopulatePackedPaths(slot, gWebDomState.mock.packedPaths);
		} else {
			btrcWebDomPickerClearSlotPaths(slot);
		}
	}
	if (pushAsyncEvent) {
		int eventKind = isDirectory ? BTRC_WEB_DOM_EVENT_DIRECTORY_PICKER_DONE : BTRC_WEB_DOM_EVENT_FILE_PICKER_DONE;
		(void)btrcWebDomPushEvent(eventKind, requestId, 0.0, 0.0, 0.0, 0.0, 0, 0, 0, 0.0, slot->state, "");
	}
}
#endif

int btrcWebDomChooseFileSync(
	int mode,
	const char* title,
	const char* initialDirectory,
	const char* defaultName,
	const char* filters,
	bool canCreateDirectories
) {
	bool isDir = (mode == 3 || mode == 4);
	int requestId = btrcWebDomPickerAllocateSlot(isDir);
	if (requestId <= 0) {
		return 0;
	}
	btrcWebDomRecordPickerRequest(mode, title, initialDirectory, defaultName, filters, canCreateDirectories);
#ifdef __EMSCRIPTEN__
	int state = btrcJsChooseFileSync(
		requestId,
		mode,
		defaultName != NULL ? defaultName : "",
		filters != NULL ? filters : ""
	);
	BtrcWebDomPickerSlot* slot = btrcWebDomPickerLookup(requestId);
	if (slot != NULL && slot->state == BTRC_WEB_DOM_PICKER_PENDING) {
		slot->state = state;
	}
#else
	btrcWebDomCompletePickerFromMock(requestId, isDir, false);
#endif
	return requestId;
}

int btrcWebDomChooseDirectorySync(const char* title, const char* initialDirectory) {
	int requestId = btrcWebDomPickerAllocateSlot(true);
	if (requestId <= 0) {
		return 0;
	}
	btrcWebDomRecordPickerRequest(3, title, initialDirectory, "", "", true);
#ifdef __EMSCRIPTEN__
	int state = btrcJsChooseDirectorySync(requestId);
	BtrcWebDomPickerSlot* slot = btrcWebDomPickerLookup(requestId);
	if (slot != NULL && slot->state == BTRC_WEB_DOM_PICKER_PENDING) {
		slot->state = state;
	}
#else
	btrcWebDomCompletePickerFromMock(requestId, true, false);
#endif
	return requestId;
}

int btrcWebDomChooseFileAsync(
	int mode,
	const char* title,
	const char* initialDirectory,
	const char* defaultName,
	const char* filters,
	bool canCreateDirectories
) {
	bool isDir = (mode == 3 || mode == 4);
	int requestId = btrcWebDomPickerAllocateSlot(isDir);
	if (requestId <= 0) {
		return 0;
	}
	btrcWebDomRecordPickerRequest(mode, title, initialDirectory, defaultName, filters, canCreateDirectories);
#ifdef __EMSCRIPTEN__
	btrcJsChooseFileAsync(
		requestId,
		mode,
		defaultName != NULL ? defaultName : "",
		filters != NULL ? filters : ""
	);
#else
	btrcWebDomCompletePickerFromMock(requestId, isDir, true);
#endif
	return requestId;
}

int btrcWebDomChooseDirectoryAsync(const char* title, const char* initialDirectory) {
	int requestId = btrcWebDomPickerAllocateSlot(true);
	if (requestId <= 0) {
		return 0;
	}
	btrcWebDomRecordPickerRequest(3, title, initialDirectory, "", "", true);
#ifdef __EMSCRIPTEN__
	btrcJsChooseDirectoryAsync(requestId);
#else
	btrcWebDomCompletePickerFromMock(requestId, true, true);
#endif
	return requestId;
}

int btrcWebDomPickerState(int requestId) {
	BtrcWebDomPickerSlot* slot = btrcWebDomPickerLookup(requestId);
	return slot != NULL ? slot->state : BTRC_WEB_DOM_PICKER_FAILED;
}

int btrcWebDomPickerPathCount(int requestId) {
	BtrcWebDomPickerSlot* slot = btrcWebDomPickerLookup(requestId);
	return slot != NULL ? slot->pathCount : 0;
}

const char* btrcWebDomPickerPathAt(int requestId, int index) {
	BtrcWebDomPickerSlot* slot = btrcWebDomPickerLookup(requestId);
	if (slot == NULL || index < 0 || index >= slot->pathCount) {
		return "";
	}
	return slot->paths[index] != NULL ? slot->paths[index] : "";
}

const char* btrcWebDomPickerError(int requestId) {
	BtrcWebDomPickerSlot* slot = btrcWebDomPickerLookup(requestId);
	return slot != NULL ? slot->error : "Invalid picker request";
}

void btrcWebDomPickerCancel(int requestId) {
	BtrcWebDomPickerSlot* slot = btrcWebDomPickerLookup(requestId);
	if (slot == NULL) {
		return;
	}
	slot->cancelled = true;
	slot->state = BTRC_WEB_DOM_PICKER_CANCELLED;
	btrcWebDomPickerClearSlotPaths(slot);
}

void btrcWebDomPickerRelease(int requestId) {
	BtrcWebDomPickerSlot* slot = btrcWebDomPickerLookup(requestId);
	if (slot == NULL) {
		return;
	}
	btrcWebDomPickerClearSlotPaths(slot);
	memset(slot, 0, sizeof(*slot));
}

bool btrcWebDomDownloadFile(const char* path) {
	if (path == NULL || path[0] == '\0') {
		return false;
	}
	btrcWebDomCopyString(gWebDomState.mock.lastDownloadedPath, sizeof(gWebDomState.mock.lastDownloadedPath), path);
#ifdef __EMSCRIPTEN__
	return btrcJsDownloadFile(path) != 0;
#else
	FILE* fp = fopen(path, "rb");
	if (fp != NULL) {
		fclose(fp);
		return true;
	}
	return true;
#endif
}

/* Offscreen 2D <canvas> text rasterization and DOM + <canvas> composed capture. */

unsigned char* btrcWebDomRasterizeText(
	const char* text,
	double pixelSize,
	int weight,
	int lineHeight,
	int* outWidth,
	int* outHeight
) {
	if (outWidth != NULL) *outWidth = 0;
	if (outHeight != NULL) *outHeight = 0;
	if (text == NULL || text[0] == '\0' || pixelSize <= 0.0 || outWidth == NULL || outHeight == NULL) {
		return NULL;
	}
	int w = 0;
	int h = 0;
#ifdef __EMSCRIPTEN__
	if (btrcJsMeasureText(text, pixelSize, weight, lineHeight, &w, &h) == 0) {
		return NULL;
	}
	if (w <= 0 || h <= 0 || w > BTRC_WEB_DOM_MAX_RASTER_DIM || h > BTRC_WEB_DOM_MAX_RASTER_DIM) {
		return NULL;
	}
	unsigned char* pixels = (unsigned char*)calloc((size_t)w * (size_t)h, 4U);
	if (pixels == NULL) {
		return NULL;
	}
	if (btrcJsRasterizeTextInto(text, pixelSize, weight, w, h, pixels) == 0) {
		free(pixels);
		return NULL;
	}
	*outWidth = w;
	*outHeight = h;
	return pixels;
#else
	int codepoints = btrcHostCountUtf8Codepoints(text);
	if (codepoints <= 0) {
		return NULL;
	}
	int glyphH = btrcWebDomCeilPositive(pixelSize > 7.0 ? pixelSize * 0.72 : 7.0);
	if (glyphH < 7) glyphH = 7;
	int glyphW = btrcWebDomCeilPositive((double)glyphH * 5.0 / 7.0);
	if (glyphW < 5) glyphW = 5;
	int gap = glyphW / 4 > 0 ? glyphW / 4 : 1;
	w = codepoints * (glyphW + gap) - gap + 2;
	if (w < 1) w = 1;
	if (w > BTRC_WEB_DOM_MAX_RASTER_DIM) w = BTRC_WEB_DOM_MAX_RASTER_DIM;
	h = lineHeight > glyphH ? lineHeight : glyphH;
	if (h < 1) h = 1;
	if (h > BTRC_WEB_DOM_MAX_RASTER_DIM) h = BTRC_WEB_DOM_MAX_RASTER_DIM;
	size_t count = (size_t)w * (size_t)h;
	unsigned char* pixels = (unsigned char*)malloc(count * 4U);
	if (pixels == NULL) {
		return NULL;
	}
	for (size_t i = 0; i < count; i++) {
		pixels[i * 4U] = 255U;
		pixels[i * 4U + 1U] = 255U;
		pixels[i * 4U + 2U] = 255U;
		pixels[i * 4U + 3U] = 0U;
	}
	btrcHostDrawText(pixels, w, h, text, 1, 0, w - 2, h, pixelSize, weight >= 600, 0, 255, 255, 255, 255);
	*outWidth = w;
	*outHeight = h;
	return pixels;
#endif
}

bool btrcWebDomCaptureSetLayerRGBA(int elementId, int width, int height, const unsigned char* pixels) {
	if (btrcWebDomNodeLookup(elementId) == NULL || width <= 0 || height <= 0 || pixels == NULL) {
		return false;
	}
	if (width > BTRC_WEB_DOM_MAX_RASTER_DIM || height > BTRC_WEB_DOM_MAX_RASTER_DIM) {
		return false;
	}
	size_t byteCount = (size_t)width * (size_t)height * 4U;
	unsigned char* copy = (unsigned char*)malloc(byteCount);
	if (copy == NULL) {
		return false;
	}
	memcpy(copy, pixels, byteCount);
	for (int i = 0; i < gWebDomState.captureLayerCount; i++) {
		if (gWebDomState.captureLayers[i].elementId == elementId) {
			free(gWebDomState.captureLayers[i].pixels);
			gWebDomState.captureLayers[i].width = width;
			gWebDomState.captureLayers[i].height = height;
			gWebDomState.captureLayers[i].pixels = copy;
#ifdef __EMSCRIPTEN__
			btrcJsCaptureSetLayer(elementId, width, height, pixels);
#endif
			return true;
		}
	}
	if (gWebDomState.captureLayerCount >= BTRC_WEB_DOM_MAX_CAPTURE_LAYERS) {
		free(copy);
		return false;
	}
	BtrcWebDomCaptureLayer* slot = &gWebDomState.captureLayers[gWebDomState.captureLayerCount++];
	slot->elementId = elementId;
	slot->width = width;
	slot->height = height;
	slot->pixels = copy;
#ifdef __EMSCRIPTEN__
	btrcJsCaptureSetLayer(elementId, width, height, pixels);
#endif
	return true;
}

void btrcWebDomCaptureClearLayers(void) {
	for (int i = 0; i < gWebDomState.captureLayerCount; i++) {
		free(gWebDomState.captureLayers[i].pixels);
		gWebDomState.captureLayers[i].pixels = NULL;
	}
	gWebDomState.captureLayerCount = 0;
#ifdef __EMSCRIPTEN__
	btrcJsCaptureClearLayers();
#endif
}

unsigned char* btrcWebDomCaptureElement(int rootElementId, int* outWidth, int* outHeight) {
	if (outWidth != NULL) *outWidth = 0;
	if (outHeight != NULL) *outHeight = 0;
	BtrcWebDomNode* root = btrcWebDomNodeLookup(rootElementId);
	if (root == NULL || outWidth == NULL || outHeight == NULL) {
		return NULL;
	}
	double logicalW = root->width;
	double logicalH = root->height;
	if (logicalW <= 0.0 || logicalH <= 0.0) {
		BtrcWebDomNode* parent = btrcWebDomNodeLookup(root->parentId);
		if (parent != NULL && parent->kind == BTRC_WEB_DOM_ELEMENT_WINDOW && parent->width > 0.0 && parent->height > 0.0) {
			logicalW = parent->width;
			logicalH = parent->height;
		} else {
			for (int i = 0; i < root->childCount; i++) {
				BtrcWebDomNode* child = btrcWebDomNodeLookup(root->children[i]);
				if (child != NULL && child->visible) {
					double right = child->x + child->width;
					double bottom = child->y + child->height;
					if (right > logicalW) logicalW = right;
					if (bottom > logicalH) logicalH = bottom;
				}
			}
		}
	}
	if (logicalW <= 0.0) logicalW = 1.0;
	if (logicalH <= 0.0) logicalH = 1.0;

	int pxW = 0;
	int pxH = 0;
#ifdef __EMSCRIPTEN__
	if (btrcJsCaptureMeasure(rootElementId, logicalW, logicalH, &pxW, &pxH) == 0) {
		return NULL;
	}
	if (pxW <= 0 || pxH <= 0 || pxW > BTRC_WEB_DOM_MAX_RASTER_DIM || pxH > BTRC_WEB_DOM_MAX_RASTER_DIM) {
		return NULL;
	}
	unsigned char* pixels = (unsigned char*)calloc((size_t)pxW * (size_t)pxH, 4U);
	if (pixels == NULL) {
		return NULL;
	}
	if (btrcJsCaptureRenderInto(rootElementId, pxW, pxH, pixels) == 0) {
		free(pixels);
		return NULL;
	}
	*outWidth = pxW;
	*outHeight = pxH;
	return pixels;
#else
	double dpr = btrcWebDomDevicePixelRatio();
	pxW = btrcWebDomCeilPositive(logicalW * dpr);
	pxH = btrcWebDomCeilPositive(logicalH * dpr);
	if (pxW < 1) pxW = 1;
	if (pxH < 1) pxH = 1;
	if (pxW > BTRC_WEB_DOM_MAX_RASTER_DIM) pxW = BTRC_WEB_DOM_MAX_RASTER_DIM;
	if (pxH > BTRC_WEB_DOM_MAX_RASTER_DIM) pxH = BTRC_WEB_DOM_MAX_RASTER_DIM;
	unsigned char* pixels = (unsigned char*)calloc((size_t)pxW * (size_t)pxH, 4U);
	if (pixels == NULL) {
		return NULL;
	}
	bool inheritedDark = false;
	int walk = root->parentId;
	int guard = 0;
	while (walk > 0 && guard < 32) {
		BtrcWebDomNode* ancestor = btrcWebDomNodeLookup(walk);
		if (ancestor == NULL) break;
		if (ancestor->appearance == BTRC_WEB_DOM_APPEARANCE_DARK) {
			inheritedDark = true;
			break;
		}
		if (ancestor->appearance == BTRC_WEB_DOM_APPEARANCE_LIGHT) {
			inheritedDark = false;
			break;
		}
		walk = ancestor->parentId;
		guard++;
	}
	btrcHostCompositeSubtree(pixels, pxW, pxH, rootElementId, 0.0, 0.0, dpr, true, inheritedDark);
	*outWidth = pxW;
	*outHeight = pxH;
	return pixels;
#endif
}

void btrcWebDomFreePixels(unsigned char* pixels) {
	free(pixels);
}

/* Host C11 deterministic test/mock inspection hooks. */

void btrcWebDomTestResetPickerMock(void) {
	memset(&gWebDomState.mock, 0, sizeof(gWebDomState.mock));
}

void btrcWebDomTestSetPickerMockResult(int state, const char* packedPaths, const char* errorMessage) {
	gWebDomState.mock.configured = true;
	gWebDomState.mock.state = state;
	btrcWebDomCopyString(gWebDomState.mock.packedPaths, sizeof(gWebDomState.mock.packedPaths), packedPaths);
	btrcWebDomCopyString(gWebDomState.mock.errorMessage, sizeof(gWebDomState.mock.errorMessage), errorMessage);
}

int btrcWebDomTestLastPickerMode(void) { return gWebDomState.mock.lastMode; }
const char* btrcWebDomTestLastPickerTitle(void) { return gWebDomState.mock.lastTitle; }
const char* btrcWebDomTestLastPickerInitialDir(void) { return gWebDomState.mock.lastInitialDir; }
const char* btrcWebDomTestLastPickerDefaultName(void) { return gWebDomState.mock.lastDefaultName; }
const char* btrcWebDomTestLastPickerFilters(void) { return gWebDomState.mock.lastFilters; }
bool btrcWebDomTestLastPickerCanCreateDirs(void) { return gWebDomState.mock.lastCanCreateDirs; }
const char* btrcWebDomTestLastDownloadedPath(void) { return gWebDomState.mock.lastDownloadedPath; }
int btrcWebDomTestLastStandardEditAction(void) { return gWebDomState.mock.lastStandardEditAction; }

/* Event ring. */

/* Something was queued for btrcWebDomPollEvent: wake a run loop waiting in
 * btrcWebDomWaitForEvents. */
static void btrcWebDomEventQueued(void) {
#ifdef __EMSCRIPTEN__
	btrcJsWakeWaiter();
#endif
}

bool btrcWebDomWaitForEvents(double timeoutMs) {
#ifdef __EMSCRIPTEN__
	if (!gWebDomState.initialized) {
		return false;
	}
	return btrcJsWaitForEvents(timeoutMs) >= 0;
#else
	(void)timeoutMs;
	return false;
#endif
}

bool btrcWebDomPushEvent(
	int kind,
	int targetId,
	double x,
	double y,
	double deltaX,
	double deltaY,
	int button,
	int keyCode,
	int modifiers,
	double value,
	int intData,
	const char* text
) {
	if (gWebDomState.eventCount >= BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY) {
		return false;
	}
	int slot = (gWebDomState.eventHead + gWebDomState.eventCount) % BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY;
	BtrcWebDomEventRecord* record = &gWebDomState.events[slot];
	record->kind = kind;
	record->targetId = targetId;
	record->x = x;
	record->y = y;
	record->deltaX = deltaX;
	record->deltaY = deltaY;
	record->button = button;
	record->keyCode = keyCode;
	record->modifiers = modifiers;
	record->value = value;
	record->intData = intData;
	record->timestampNs = btrcWebDomMonotonicNowNs();
	record->targetTimestampNs = 0ULL;
	record->sequence = 0ULL;
	btrcWebDomCopyString(record->text, sizeof(record->text), text);
	gWebDomState.eventCount++;
	btrcWebDomEventQueued();
	if ((kind >= BTRC_WEB_DOM_EVENT_POINTER_MOVE && kind <= BTRC_WEB_DOM_EVENT_INPUT) ||
	    kind == BTRC_WEB_DOM_EVENT_MAGNIFY || kind == BTRC_WEB_DOM_EVENT_TOUCH) {
		btrcWebTelemetryRecordInputEvent(1ULL);
	}
	return true;
}

int btrcWebDomPollEvent(void) {
	/* Mode changes and movement under the pointer lock come first: they are
	 * kept apart from the ring, which drops events when it is full. */
	if (btrcWebDomModeTakeEvent(&gWebDomState.lastEvent)) {
		return gWebDomState.lastEvent.kind;
	}
	if (gWebDomState.eventCount == 0) {
		memset(&gWebDomState.lastEvent, 0, sizeof(gWebDomState.lastEvent));
		return BTRC_WEB_DOM_EVENT_NONE;
	}
	gWebDomState.lastEvent = gWebDomState.events[gWebDomState.eventHead];
	gWebDomState.eventHead = (gWebDomState.eventHead + 1) % BTRC_WEB_DOM_EVENT_QUEUE_CAPACITY;
	gWebDomState.eventCount--;
	return gWebDomState.lastEvent.kind;
}

int btrcWebDomEventTarget(void) { return gWebDomState.lastEvent.targetId; }
double btrcWebDomEventX(void) { return gWebDomState.lastEvent.x; }
double btrcWebDomEventY(void) { return gWebDomState.lastEvent.y; }
double btrcWebDomEventDeltaX(void) { return gWebDomState.lastEvent.deltaX; }
double btrcWebDomEventDeltaY(void) { return gWebDomState.lastEvent.deltaY; }
int btrcWebDomEventButton(void) { return gWebDomState.lastEvent.button; }
int btrcWebDomEventKey(void) { return gWebDomState.lastEvent.keyCode; }
int btrcWebDomEventModifiers(void) { return gWebDomState.lastEvent.modifiers; }
double btrcWebDomEventValue(void) { return gWebDomState.lastEvent.value; }
int btrcWebDomEventIntData(void) { return gWebDomState.lastEvent.intData; }
const char* btrcWebDomEventText(void) { return gWebDomState.lastEvent.text; }
uint64_t btrcWebDomEventTimestampNs(void) { return gWebDomState.lastEvent.timestampNs; }
uint64_t btrcWebDomEventTargetTimestampNs(void) { return gWebDomState.lastEvent.targetTimestampNs; }
uint64_t btrcWebDomEventSequence(void) { return gWebDomState.lastEvent.sequence; }

/* HTML5 <canvas> WebGPU surface bindings. */

int btrcWebDomCanvasCreate(double width, double height, bool capture) {
	int id = btrcWebDomElementCreate(BTRC_WEB_DOM_ELEMENT_CANVAS, "");
	BtrcWebDomNode* node = btrcWebDomNodeLookup(id);
	if (node == NULL) {
		return 0;
	}
	node->capture = capture;
	node->width = width > 0.0 ? width : 0.0;
	node->height = height > 0.0 ? height : 0.0;
	double dpr = btrcWebDomDevicePixelRatio();
	node->pixelWidth = (int)(node->width * dpr);
	node->pixelHeight = (int)(node->height * dpr);
	return id;
}

const char* btrcWebDomCanvasSelector(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->selector : "";
}

void btrcWebDomCanvasSetPixelSize(int elementId, int pixelWidth, int pixelHeight) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	node->pixelWidth = pixelWidth > 0 ? pixelWidth : 0;
	node->pixelHeight = pixelHeight > 0 ? pixelHeight : 0;
#ifdef __EMSCRIPTEN__
	(void)btrcJsCanvasConfigureWebGPU(elementId, node->pixelWidth, node->pixelHeight, node->hdr ? 1 : 0);
#endif
}

int btrcWebDomCanvasPixelWidth(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->pixelWidth : 0;
}

int btrcWebDomCanvasPixelHeight(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL ? node->pixelHeight : 0;
}

bool btrcWebDomCanvasUse2D(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL || node->kind != BTRC_WEB_DOM_ELEMENT_CANVAS || (node->webgpuReady && !node->canvas2dFallback)) {
		return false;
	}
#ifdef __EMSCRIPTEN__
	if (btrcJsCanvasUse2D(elementId) == 0) {
		return false;
	}
#endif
	node->canvas2dFallback = true;
	node->hdr = false;
	return true;
}

bool btrcWebDomCanvasConfigureWebGPU(int elementId, int pixelWidth, int pixelHeight, bool hdr) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL || node->kind != BTRC_WEB_DOM_ELEMENT_CANVAS) {
		return false;
	}
	node->pixelWidth = pixelWidth > 0 ? pixelWidth : 1;
	node->pixelHeight = pixelHeight > 0 ? pixelHeight : 1;
	node->hdr = hdr;
#ifdef __EMSCRIPTEN__
	int mode = btrcJsCanvasConfigureWebGPU(elementId, node->pixelWidth, node->pixelHeight, hdr ? 1 : 0);
	node->webgpuReady = mode > 0;
	node->canvas2dFallback = mode == 1;
	if (node->canvas2dFallback) {
		node->hdr = false;
	}
#else
	node->webgpuReady = true;
	if (node->canvas2dFallback) {
		node->hdr = false;
	}
#endif
	return node->webgpuReady;
}

bool btrcWebDomCanvasIsWebGPUReady(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	return node != NULL && node->webgpuReady;
}

bool btrcWebDomCanvasSupportsHDR(int elementId) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL || node->canvas2dFallback) {
		return false;
	}
#ifdef __EMSCRIPTEN__
	return btrcJsCanvasSupportsHDR() != 0;
#else
	return node->hdr;
#endif
}

bool btrcWebDomCanvasClearRGBA(int elementId, int red, int green, int blue, int alpha) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL || node->kind != BTRC_WEB_DOM_ELEMENT_CANVAS) {
		return false;
	}
	int r = btrcWebDomClampByte(red);
	int g = btrcWebDomClampByte(green);
	int b = btrcWebDomClampByte(blue);
	int a = btrcWebDomClampByte(alpha);
	int w = node->pixelWidth > 0 ? node->pixelWidth : 1;
	int h = node->pixelHeight > 0 ? node->pixelHeight : 1;
	if (w > BTRC_WEB_DOM_MAX_RASTER_DIM) w = BTRC_WEB_DOM_MAX_RASTER_DIM;
	if (h > BTRC_WEB_DOM_MAX_RASTER_DIM) h = BTRC_WEB_DOM_MAX_RASTER_DIM;
	size_t byteCount = (size_t)w * (size_t)h * 4U;
	if (node->imagePixels == NULL || node->imagePixelBytes != byteCount) {
		free(node->imagePixels);
		node->imagePixels = (unsigned char*)malloc(byteCount);
		node->imagePixelBytes = node->imagePixels != NULL ? byteCount : 0U;
	}
	if (node->imagePixels != NULL) {
		size_t pixelCount = (size_t)w * (size_t)h;
		for (size_t i = 0; i < pixelCount; i++) {
			node->imagePixels[i * 4U] = (unsigned char)r;
			node->imagePixels[i * 4U + 1U] = (unsigned char)g;
			node->imagePixels[i * 4U + 2U] = (unsigned char)b;
			node->imagePixels[i * 4U + 3U] = (unsigned char)a;
		}
	}
	node->pixelWidth = w;
	node->pixelHeight = h;
#ifdef __EMSCRIPTEN__
	return btrcJsCanvasClearRGBA(elementId, r, g, b, a) != 0;
#else
	return true;
#endif
}

bool btrcWebDomCanvasPresentRGBA(int elementId, int width, int height, const unsigned char* pixels) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL || node->kind != BTRC_WEB_DOM_ELEMENT_CANVAS) {
		return false;
	}
	if (width <= 0 || height <= 0 || pixels == NULL || width > BTRC_WEB_DOM_MAX_RASTER_DIM || height > BTRC_WEB_DOM_MAX_RASTER_DIM) {
		return false;
	}
	size_t byteCount = (size_t)width * (size_t)height * 4U;
	unsigned char* copy = (unsigned char*)malloc(byteCount);
	if (copy == NULL) {
		return false;
	}
	memcpy(copy, pixels, byteCount);
	free(node->imagePixels);
	node->imagePixels = copy;
	node->imagePixelBytes = byteCount;
	node->pixelWidth = width;
	node->pixelHeight = height;
	btrcWebTelemetryRecordGpuMemory((uint64_t)byteCount);
#ifdef __EMSCRIPTEN__
	return btrcJsCanvasPresentRGBA(elementId, width, height, pixels) != 0;
#else
	return true;
#endif
}

/* ================================================================== */
/* Web Telemetry, App-Driver (window.__btrcDriver) & @ui Destructors   */
/* ================================================================== */

#define BTRC_WEB_TEL_RING_CAP 2048u
#define BTRC_WEB_TEL_MAX_HITCH_SAMPLES 16u
#define BTRC_WEB_UI_DESTROY_CAP 1024u

typedef struct BtrcWebJsonBuf {
	char* data;
	size_t len;
	size_t cap;
	bool failed;
} BtrcWebJsonBuf;

static void btrcWebJsonInit(BtrcWebJsonBuf* buf, size_t initialCap) {
	buf->cap = initialCap > 64u ? initialCap : 64u;
	buf->data = (char*)malloc(buf->cap);
	buf->len = 0u;
	buf->failed = (buf->data == NULL);
	if (buf->data != NULL) {
		buf->data[0] = '\0';
	}
}

static bool btrcWebJsonReserve(BtrcWebJsonBuf* buf, size_t extra) {
	if (buf->failed) {
		return false;
	}
	if (buf->len + extra + 1u <= buf->cap) {
		return true;
	}
	size_t nextCap = buf->cap;
	while (nextCap < buf->len + extra + 1u) {
		if (nextCap > ((size_t)1u << 26)) {
			buf->failed = true;
			return false;
		}
		nextCap *= 2u;
	}
	char* grown = (char*)realloc(buf->data, nextCap);
	if (grown == NULL) {
		buf->failed = true;
		return false;
	}
	buf->data = grown;
	buf->cap = nextCap;
	return true;
}

static void btrcWebJsonAppendRaw(BtrcWebJsonBuf* buf, const char* text, size_t count) {
	if (!btrcWebJsonReserve(buf, count)) {
		return;
	}
	memcpy(buf->data + buf->len, text, count);
	buf->len += count;
	buf->data[buf->len] = '\0';
}

static void btrcWebJsonAppendStr(BtrcWebJsonBuf* buf, const char* text) {
	if (text == NULL) {
		return;
	}
	btrcWebJsonAppendRaw(buf, text, strlen(text));
}

static void btrcWebJsonAppendFmt(BtrcWebJsonBuf* buf, const char* fmt, ...) {
	va_list args;
	va_start(args, fmt);
	va_list copy;
	va_copy(copy, args);
	int needed = vsnprintf(NULL, 0, fmt, args);
	va_end(args);
	if (needed < 0) {
		va_end(copy);
		buf->failed = true;
		return;
	}
	if (!btrcWebJsonReserve(buf, (size_t)needed)) {
		va_end(copy);
		return;
	}
	(void)vsnprintf(buf->data + buf->len, (size_t)needed + 1u, fmt, copy);
	va_end(copy);
	buf->len += (size_t)needed;
}

static void btrcWebJsonAppendEscaped(BtrcWebJsonBuf* buf, const char* text) {
	btrcWebJsonAppendRaw(buf, "\"", 1u);
	if (text != NULL) {
		for (const unsigned char* p = (const unsigned char*)text; *p != '\0'; p++) {
			unsigned char c = *p;
			if (c == '"') {
				btrcWebJsonAppendRaw(buf, "\\\"", 2u);
			} else if (c == '\\') {
				btrcWebJsonAppendRaw(buf, "\\\\", 2u);
			} else if (c == '\b') {
				btrcWebJsonAppendRaw(buf, "\\b", 2u);
			} else if (c == '\f') {
				btrcWebJsonAppendRaw(buf, "\\f", 2u);
			} else if (c == '\n') {
				btrcWebJsonAppendRaw(buf, "\\n", 2u);
			} else if (c == '\r') {
				btrcWebJsonAppendRaw(buf, "\\r", 2u);
			} else if (c == '\t') {
				btrcWebJsonAppendRaw(buf, "\\t", 2u);
			} else if (c < 0x20u) {
				btrcWebJsonAppendFmt(buf, "\\u%04x", (unsigned int)c);
			} else {
				char ch = (char)c;
				btrcWebJsonAppendRaw(buf, &ch, 1u);
			}
		}
	}
	btrcWebJsonAppendRaw(buf, "\"", 1u);
}

typedef struct BtrcWebHitchSample {
	double timestampMs;
	double durationMs;
	char label[96];
} BtrcWebHitchSample;

typedef struct BtrcWebTelemetryState {
	bool running;
	uint64_t startNs;
	uint64_t lastRafNs;
	double displayRefreshHz;

	uint64_t hitches16Ms;
	uint64_t hitches33Ms;
	uint64_t hitches100Ms;
	uint64_t hitches500Ms;
	double maxHitchMs;
	BtrcWebHitchSample hitchSamples[BTRC_WEB_TEL_MAX_HITCH_SAMPLES];
	size_t hitchSampleCount;
	size_t hitchSampleWrite;

	double presentIntervalsMs[BTRC_WEB_TEL_RING_CAP];
	size_t presentCount;
	size_t presentWrite;
	double lastPresentedSec;
	uint64_t frameCount;
	uint64_t droppedVsyncs;

	double gpuExecMs[BTRC_WEB_TEL_RING_CAP];
	size_t gpuExecCount;
	size_t gpuExecWrite;
	uint64_t gpuErrorCount;

	double nextDrawableWaitMs[BTRC_WEB_TEL_RING_CAP];
	size_t nextDrawableWaitCount;
	size_t nextDrawableWaitWrite;
	uint64_t nextDrawableWaitMaxNs;
	uint64_t drawableRetries;

	uint64_t gpuAllocatedBytes;
	uint64_t inputEventsReceived;
	char* snapshotBuf;
} BtrcWebTelemetryState;

static BtrcWebTelemetryState gWebTel = {
	false, 0ULL, 0ULL, 60.0,
	0ULL, 0ULL, 0ULL, 0ULL, 0.0,
	{{0.0, 0.0, {0}}}, 0u, 0u,
	{0.0}, 0u, 0u, 0.0, 0ULL, 0ULL,
	{0.0}, 0u, 0u, 0ULL,
	{0.0}, 0u, 0u, 0ULL, 0ULL,
	0ULL, 0ULL, NULL
};

static int btrcWebTelCmpDouble(const void* a, const void* b) {
	double da = *(const double*)a;
	double db = *(const double*)b;
	if (da < db) {
		return -1;
	}
	if (da > db) {
		return 1;
	}
	return 0;
}

static size_t btrcWebTelCeilSize(double value) {
	if (!isfinite(value) || value <= 0.0) {
		return 0u;
	}
	size_t whole = (size_t)value;
	return ((double)whole < value) ? (whole + 1u) : whole;
}

static double btrcWebTelPercentile(const double* sorted, size_t n, double q) {
	if (n == 0u || !isfinite(q)) {
		return 0.0;
	}
	if (q <= 0.0) {
		return sorted[0];
	}
	if (q >= 1.0) {
		return sorted[n - 1u];
	}
	size_t rank = btrcWebTelCeilSize((double)n * q);
	size_t idx = rank > 0u ? (rank - 1u) : 0u;
	if (idx >= n) {
		idx = n - 1u;
	}
	return sorted[idx];
}

static double btrcWebTelLowTailFps(const double* sorted, size_t n, double tailFraction) {
	if (n == 0u) {
		return 0.0;
	}
	size_t tailCount = 1u;
	if (isfinite(tailFraction) && tailFraction >= 1.0) {
		tailCount = n;
	} else if (isfinite(tailFraction) && tailFraction > 0.0) {
		tailCount = btrcWebTelCeilSize((double)n * tailFraction);
	}
	if (tailCount < 1u) {
		tailCount = 1u;
	}
	if (tailCount > n) {
		tailCount = n;
	}
	double sum = 0.0;
	for (size_t i = n - tailCount; i < n; i++) {
		sum += sorted[i];
	}
	double meanMs = sum / (double)tailCount;
	return meanMs > 1e-6 ? (1000.0 / meanMs) : 0.0;
}

static void btrcWebTelRecordHitch(double delayMs, const char* label) {
	if (!isfinite(delayMs) || delayMs < 0.0) {
		return;
	}
	if (delayMs > gWebTel.maxHitchMs) {
		gWebTel.maxHitchMs = delayMs;
	}
	if (delayMs >= 16.67) {
		gWebTel.hitches16Ms++;
	}
	if (delayMs >= 33.33) {
		gWebTel.hitches33Ms++;
	}
	if (delayMs >= 100.0) {
		gWebTel.hitches100Ms++;
		BtrcWebHitchSample sample;
		memset(&sample, 0, sizeof(sample));
		uint64_t nowNs = btrcWebDomMonotonicNowNs();
		sample.timestampMs = nowNs >= gWebTel.startNs ? (double)(nowNs - gWebTel.startNs) / 1e6 : 0.0;
		sample.durationMs = delayMs;
		btrcWebDomCopyString(sample.label, sizeof(sample.label), label != NULL ? label : "requestAnimationFrame");
		gWebTel.hitchSamples[gWebTel.hitchSampleWrite] = sample;
		gWebTel.hitchSampleWrite = (gWebTel.hitchSampleWrite + 1u) % BTRC_WEB_TEL_MAX_HITCH_SAMPLES;
		if (gWebTel.hitchSampleCount < BTRC_WEB_TEL_MAX_HITCH_SAMPLES) {
			gWebTel.hitchSampleCount++;
		}
	}
	if (delayMs >= 500.0) {
		gWebTel.hitches500Ms++;
	}
}

bool btrcWebTelemetryStart(void) {
	if (!gWebTel.running) {
		gWebTel.startNs = btrcWebDomMonotonicNowNs();
		gWebTel.lastRafNs = 0ULL;
		if (gWebTel.displayRefreshHz <= 0.0) {
			gWebTel.displayRefreshHz = 60.0;
		}
		gWebTel.running = true;
	}
	return true;
}

void btrcWebTelemetryStop(void) {
	gWebTel.running = false;
}

bool btrcWebTelemetryIsRunning(void) {
	return gWebTel.running;
}

void btrcWebTelemetryReset(void) {
	gWebTel.startNs = btrcWebDomMonotonicNowNs();
	gWebTel.lastRafNs = 0ULL;
	gWebTel.hitches16Ms = 0ULL;
	gWebTel.hitches33Ms = 0ULL;
	gWebTel.hitches100Ms = 0ULL;
	gWebTel.hitches500Ms = 0ULL;
	gWebTel.maxHitchMs = 0.0;
	gWebTel.hitchSampleCount = 0u;
	gWebTel.hitchSampleWrite = 0u;
	gWebTel.presentCount = 0u;
	gWebTel.presentWrite = 0u;
	gWebTel.lastPresentedSec = 0.0;
	gWebTel.frameCount = 0ULL;
	gWebTel.droppedVsyncs = 0ULL;
	gWebTel.gpuExecCount = 0u;
	gWebTel.gpuExecWrite = 0u;
	gWebTel.gpuErrorCount = 0ULL;
	gWebTel.nextDrawableWaitCount = 0u;
	gWebTel.nextDrawableWaitWrite = 0u;
	gWebTel.nextDrawableWaitMaxNs = 0ULL;
	gWebTel.drawableRetries = 0ULL;
	gWebTel.inputEventsReceived = 0ULL;
	if (gWebTel.displayRefreshHz <= 0.0) {
		gWebTel.displayRefreshHz = 60.0;
	}
}

void btrcWebTelemetryRecordInputEvent(uint64_t count) {
	if (!gWebTel.running || count == 0ULL) {
		return;
	}
	gWebTel.inputEventsReceived += count;
}

void btrcWebTelemetryUpdateDisplayRefresh(double hz) {
	if (!isfinite(hz) || hz <= 0.0) {
		return;
	}
	gWebTel.displayRefreshHz = hz;
}

void btrcWebTelemetryRecordRafFrame(uint64_t timestampNs, double intervalMs, int refreshRateMillihertz) {
	if (refreshRateMillihertz > 0) {
		gWebTel.displayRefreshHz = (double)refreshRateMillihertz / 1000.0;
	}
	if (!gWebTel.running) {
		return;
	}
	double deltaMs = intervalMs;
	uint64_t tsNs = timestampNs > 0ULL ? timestampNs : btrcWebDomMonotonicNowNs();
	if (deltaMs <= 0.0 && gWebTel.lastRafNs > 0ULL && tsNs >= gWebTel.lastRafNs) {
		deltaMs = (double)(tsNs - gWebTel.lastRafNs) / 1e6;
	}
	gWebTel.lastRafNs = tsNs;
	if (deltaMs > 0.0 && deltaMs < 60000.0) {
		if (refreshRateMillihertz <= 0 && deltaMs >= 4.0 && deltaMs <= 34.0) {
			double measuredHz = 1000.0 / deltaMs;
			gWebTel.displayRefreshHz = gWebTel.displayRefreshHz * 0.85 + measuredHz * 0.15;
		}
		double hz = gWebTel.displayRefreshHz > 0.0 ? gWebTel.displayRefreshHz : 60.0;
		double budgetMs = 1000.0 / hz;
		if (deltaMs > budgetMs + 1.0) {
			btrcWebTelRecordHitch(deltaMs, "requestAnimationFrame");
		}
	}
}

void btrcWebTelemetryRecordGpuAcquire(uint64_t waitNs, bool retried) {
	if (!gWebTel.running) {
		return;
	}
	double waitMs = (double)waitNs / 1e6;
	if (isfinite(waitMs) && waitMs >= 0.0) {
		gWebTel.nextDrawableWaitMs[gWebTel.nextDrawableWaitWrite] = waitMs;
		gWebTel.nextDrawableWaitWrite = (gWebTel.nextDrawableWaitWrite + 1u) % BTRC_WEB_TEL_RING_CAP;
		if (gWebTel.nextDrawableWaitCount < BTRC_WEB_TEL_RING_CAP) {
			gWebTel.nextDrawableWaitCount++;
		}
	}
	if (waitNs > gWebTel.nextDrawableWaitMaxNs) {
		gWebTel.nextDrawableWaitMaxNs = waitNs;
	}
	if (retried) {
		gWebTel.drawableRetries++;
	}
}

void btrcWebTelemetryRecordGpuPresent(double presentedTimeSec) {
	if (!gWebTel.running) {
		return;
	}
	double tSec = (isfinite(presentedTimeSec) && presentedTimeSec > 0.0)
		? presentedTimeSec
		: ((double)btrcWebDomMonotonicNowNs() / 1e9);
	gWebTel.frameCount++;
	if (gWebTel.lastPresentedSec > 0.0 && tSec >= gWebTel.lastPresentedSec) {
		double intervalMs = (tSec - gWebTel.lastPresentedSec) * 1000.0;
		if (isfinite(intervalMs) && intervalMs >= 0.0 && intervalMs < 60000.0) {
			gWebTel.presentIntervalsMs[gWebTel.presentWrite] = intervalMs;
			gWebTel.presentWrite = (gWebTel.presentWrite + 1u) % BTRC_WEB_TEL_RING_CAP;
			if (gWebTel.presentCount < BTRC_WEB_TEL_RING_CAP) {
				gWebTel.presentCount++;
			}
			double hz = gWebTel.displayRefreshHz > 0.0 ? gWebTel.displayRefreshHz : 60.0;
			double vsyncBudgetMs = (1000.0 / hz) + 1.0;
			if (intervalMs > vsyncBudgetMs) {
				gWebTel.droppedVsyncs++;
			}
		}
	}
	gWebTel.lastPresentedSec = tSec;
}

void btrcWebTelemetryRecordGpuExecution(double gpuExecMs, bool hadError) {
	if (!gWebTel.running) {
		return;
	}
	if (hadError) {
		gWebTel.gpuErrorCount++;
	}
	if (isfinite(gpuExecMs) && gpuExecMs >= 0.0) {
		gWebTel.gpuExecMs[gWebTel.gpuExecWrite] = gpuExecMs;
		gWebTel.gpuExecWrite = (gWebTel.gpuExecWrite + 1u) % BTRC_WEB_TEL_RING_CAP;
		if (gWebTel.gpuExecCount < BTRC_WEB_TEL_RING_CAP) {
			gWebTel.gpuExecCount++;
		}
	}
}

void btrcWebTelemetryRecordGpuError(void) {
	if (!gWebTel.running) {
		return;
	}
	gWebTel.gpuErrorCount++;
}

void btrcWebTelemetryRecordGpuMemory(uint64_t bytes) {
	gWebTel.gpuAllocatedBytes = bytes;
}

double btrcWebTelemetryPhysFootprintMb(void) {
#ifdef __EMSCRIPTEN__
	double mb = btrcJsWebLinearMemoryMb();
	return isfinite(mb) && mb >= 0.0 ? mb : 0.0;
#else
	size_t tracked = sizeof(gWebDomState) + sizeof(gWebTel);
	for (int id = 1; id < BTRC_WEB_DOM_MAX_ELEMENTS; id++) {
		if (gWebDomState.nodes[id].active) {
			tracked += gWebDomState.nodes[id].imagePixelBytes;
		}
	}
	return (double)tracked / (1024.0 * 1024.0);
#endif
}

double btrcWebTelemetryGpuAllocatedMb(void) {
	return (double)gWebTel.gpuAllocatedBytes / (1024.0 * 1024.0);
}

double btrcWebTelemetryMaxHitchMs(void) { return gWebTel.maxHitchMs; }
uint64_t btrcWebTelemetryHitches16Ms(void) { return gWebTel.hitches16Ms; }
uint64_t btrcWebTelemetryHitches33Ms(void) { return gWebTel.hitches33Ms; }
uint64_t btrcWebTelemetryHitches100Ms(void) { return gWebTel.hitches100Ms; }
uint64_t btrcWebTelemetryHitches500Ms(void) { return gWebTel.hitches500Ms; }
uint64_t btrcWebTelemetryFrameCount(void) { return gWebTel.frameCount; }
uint64_t btrcWebTelemetryGpuErrorCount(void) { return gWebTel.gpuErrorCount; }
uint64_t btrcWebTelemetryInputEventsReceived(void) { return gWebTel.inputEventsReceived; }
double btrcWebTelemetryDisplayRefreshHz(void) { return gWebTel.displayRefreshHz > 0.0 ? gWebTel.displayRefreshHz : 60.0; }

const char* btrcWebTelemetrySnapshotJson(void) {
	double presentCopy[BTRC_WEB_TEL_RING_CAP];
	double gpuExecCopy[BTRC_WEB_TEL_RING_CAP];
	double nextWaitCopy[BTRC_WEB_TEL_RING_CAP];

	double presentP50 = 0.0;
	double presentP95 = 0.0;
	double presentP99 = 0.0;
	double presentMax = 0.0;
	double fpsAvg = 0.0;
	double fps1Low = 0.0;
	double fps01Low = 0.0;
	if (gWebTel.presentCount > 0u) {
		double sum = 0.0;
		memcpy(presentCopy, gWebTel.presentIntervalsMs, gWebTel.presentCount * sizeof(double));
		for (size_t i = 0u; i < gWebTel.presentCount; i++) {
			sum += presentCopy[i];
		}
		qsort(presentCopy, gWebTel.presentCount, sizeof(double), btrcWebTelCmpDouble);
		presentP50 = btrcWebTelPercentile(presentCopy, gWebTel.presentCount, 0.50);
		presentP95 = btrcWebTelPercentile(presentCopy, gWebTel.presentCount, 0.95);
		presentP99 = btrcWebTelPercentile(presentCopy, gWebTel.presentCount, 0.99);
		presentMax = presentCopy[gWebTel.presentCount - 1u];
		double meanMs = sum / (double)gWebTel.presentCount;
		fpsAvg = meanMs > 1e-6 ? (1000.0 / meanMs) : 0.0;
		fps1Low = btrcWebTelLowTailFps(presentCopy, gWebTel.presentCount, 0.01);
		fps01Low = btrcWebTelLowTailFps(presentCopy, gWebTel.presentCount, 0.001);
	}

	double gpuExecP95 = 0.0;
	double gpuExecMax = 0.0;
	if (gWebTel.gpuExecCount > 0u) {
		memcpy(gpuExecCopy, gWebTel.gpuExecMs, gWebTel.gpuExecCount * sizeof(double));
		qsort(gpuExecCopy, gWebTel.gpuExecCount, sizeof(double), btrcWebTelCmpDouble);
		gpuExecP95 = btrcWebTelPercentile(gpuExecCopy, gWebTel.gpuExecCount, 0.95);
		gpuExecMax = gpuExecCopy[gWebTel.gpuExecCount - 1u];
	}

	double nextWaitP95 = 0.0;
	if (gWebTel.nextDrawableWaitCount > 0u) {
		memcpy(nextWaitCopy, gWebTel.nextDrawableWaitMs, gWebTel.nextDrawableWaitCount * sizeof(double));
		qsort(nextWaitCopy, gWebTel.nextDrawableWaitCount, sizeof(double), btrcWebTelCmpDouble);
		nextWaitP95 = btrcWebTelPercentile(nextWaitCopy, gWebTel.nextDrawableWaitCount, 0.95);
	}

	double displayHz = btrcWebTelemetryDisplayRefreshHz();
	double vsyncBudgetMs = 1000.0 / displayHz;
	double physMb = btrcWebTelemetryPhysFootprintMb();
	double gpuMb = btrcWebTelemetryGpuAllocatedMb();
	double coalesceRatio = gWebTel.frameCount > 0ULL
		? ((double)gWebTel.inputEventsReceived / (double)gWebTel.frameCount)
		: 0.0;
	uint64_t nowNs = btrcWebDomMonotonicNowNs();
	double uptimeMs = (gWebTel.startNs > 0ULL && nowNs >= gWebTel.startNs)
		? (double)(nowNs - gWebTel.startNs) / 1e6
		: 0.0;

	BtrcWebJsonBuf j;
	btrcWebJsonInit(&j, 2048u);
	btrcWebJsonAppendFmt(
		&j,
		"{\"running\":%s,\"pid\":1,\"uptime_ms\":%.4f,\"display_refresh_hz\":%.4f,\"vsync_budget_ms\":%.4f,"
		"\"hitches_16ms\":%llu,\"hitches_33ms\":%llu,\"hitches_100ms\":%llu,\"hitches_500ms\":%llu,\"max_hitch_ms\":%.4f,"
		"\"frame_count\":%llu,\"frames_presented\":%llu,\"present_p50_ms\":%.4f,\"present_p95_ms\":%.4f,"
		"\"present_p99_ms\":%.4f,\"present_max_ms\":%.4f,\"fps_avg\":%.4f,\"fps_1pct_low\":%.4f,\"fps_0_1pct_low\":%.4f,"
		"\"dropped_vsyncs\":%llu,\"gpu_exec_p95_ms\":%.4f,\"gpu_exec_max_ms\":%.4f,"
		"\"next_drawable_wait_p95_ms\":%.4f,\"next_drawable_wait_max_ms\":%.4f,\"drawable_retries\":%llu,\"gpu_errors\":%llu,"
		"\"input_events_received\":%llu,\"coalesce_ratio\":%.4f,"
		"\"phys_footprint_mb\":%.4f,\"internal_mb\":%.4f,\"compressed_mb\":0.0000,\"gpu_allocated_mb\":%.4f,"
		"\"cpu_user_ms\":0.0000,\"cpu_sys_ms\":0.0000,\"hitch_samples\":[",
		gWebTel.running ? "true" : "false",
		uptimeMs,
		displayHz,
		vsyncBudgetMs,
		(unsigned long long)gWebTel.hitches16Ms,
		(unsigned long long)gWebTel.hitches33Ms,
		(unsigned long long)gWebTel.hitches100Ms,
		(unsigned long long)gWebTel.hitches500Ms,
		gWebTel.maxHitchMs,
		(unsigned long long)gWebTel.frameCount,
		(unsigned long long)gWebTel.frameCount,
		presentP50,
		presentP95,
		presentP99,
		presentMax,
		fpsAvg,
		fps1Low,
		fps01Low,
		(unsigned long long)gWebTel.droppedVsyncs,
		gpuExecP95,
		gpuExecMax,
		nextWaitP95,
		(double)gWebTel.nextDrawableWaitMaxNs / 1e6,
		(unsigned long long)gWebTel.drawableRetries,
		(unsigned long long)gWebTel.gpuErrorCount,
		(unsigned long long)gWebTel.inputEventsReceived,
		coalesceRatio,
		physMb,
		physMb,
		gpuMb
	);

	size_t sampleStart = (gWebTel.hitchSampleCount < BTRC_WEB_TEL_MAX_HITCH_SAMPLES) ? 0u : gWebTel.hitchSampleWrite;
	for (size_t i = 0u; i < gWebTel.hitchSampleCount; i++) {
		const BtrcWebHitchSample* s = &gWebTel.hitchSamples[(sampleStart + i) % BTRC_WEB_TEL_MAX_HITCH_SAMPLES];
		if (i > 0u) {
			btrcWebJsonAppendRaw(&j, ",", 1u);
		}
		btrcWebJsonAppendFmt(&j, "{\"timestamp_ms\":%.4f,\"duration_ms\":%.4f,\"stack\":[", s->timestampMs, s->durationMs);
		btrcWebJsonAppendEscaped(&j, s->label);
		btrcWebJsonAppendStr(&j, "]}");
	}
	btrcWebJsonAppendStr(&j, "]}");

	free(gWebTel.snapshotBuf);
	gWebTel.snapshotBuf = (!j.failed && j.data != NULL) ? j.data : NULL;
	if (gWebTel.snapshotBuf == NULL) {
		free(j.data);
		return "{}";
	}
	return gWebTel.snapshotBuf;
}

bool btrcWebTelemetryWriteSnapshot(const char* path) {
	if (path == NULL || path[0] == '\0') {
		return false;
	}
	const char* json = btrcWebTelemetrySnapshotJson();
	if (json == NULL) {
		return false;
	}
	FILE* fp = fopen(path, "wb");
	if (fp == NULL) {
		return false;
	}
	size_t len = strlen(json);
	bool ok = (len == 0u || fwrite(json, 1u, len, fp) == len) && fwrite("\n", 1u, 1u, fp) == 1u;
	if (fclose(fp) != 0) {
		ok = false;
	}
	return ok;
}

/* ------------------------------------------------------------------ */
/* Web Driver Host (window.__btrcDriver.send(jsonRpc))                 */
/* ------------------------------------------------------------------ */

typedef struct BtrcWebDriverState {
	bool running;
	BtrcWebDriverCommandFn handler;
	const char* currentRequest;
	char* lastResponse;
	char* inspectBuf;
} BtrcWebDriverState;

static BtrcWebDriverState gWebDriver = {false, NULL, NULL, NULL, NULL};

static char* btrcWebStrDup(const char* s) {
	if (s == NULL) {
		return NULL;
	}
	size_t n = strlen(s);
	char* out = (char*)malloc(n + 1u);
	if (out != NULL) {
		memcpy(out, s, n + 1u);
	}
	return out;
}

bool btrcWebDriverStart(BtrcWebDriverCommandFn handler) {
	if (handler == NULL) {
		return false;
	}
	gWebDriver.handler = handler;
	gWebDriver.running = true;
#ifdef __EMSCRIPTEN__
	btrcJsDriverInstall();
#endif
	return true;
}

void btrcWebDriverStop(void) {
#ifdef __EMSCRIPTEN__
	if (gWebDriver.running) {
		btrcJsDriverUninstall();
	}
#endif
	gWebDriver.running = false;
	gWebDriver.handler = NULL;
	gWebDriver.currentRequest = NULL;
	free(gWebDriver.lastResponse);
	gWebDriver.lastResponse = NULL;
	free(gWebDriver.inspectBuf);
	gWebDriver.inspectBuf = NULL;
}

bool btrcWebDriverIsRunning(void) {
	return gWebDriver.running;
}

const char* btrcWebDriverCurrentRequest(void) {
	return gWebDriver.currentRequest != NULL ? gWebDriver.currentRequest : "";
}

void btrcWebDriverSetResponse(const char* responseJson) {
	free(gWebDriver.lastResponse);
	gWebDriver.lastResponse = btrcWebStrDup(responseJson != NULL ? responseJson : "{\"ok\":true}");
}

const char* btrcWebDriverSendJson(const char* requestJson) {
	if (!gWebDriver.running || gWebDriver.handler == NULL) {
		return "{\"ok\":false,\"error\":\"web app driver is not running\"}";
	}
	if (requestJson == NULL || requestJson[0] == '\0') {
		return "{\"ok\":false,\"error\":\"empty web driver request\"}";
	}
	free(gWebDriver.lastResponse);
	gWebDriver.lastResponse = NULL;
	gWebDriver.currentRequest = requestJson;
	gWebDriver.handler();
	gWebDriver.currentRequest = NULL;
	return gWebDriver.lastResponse != NULL ? gWebDriver.lastResponse : "{\"ok\":false,\"error\":\"no response from web driver\"}";
}

BTRC_WEB_KEEPALIVE const char* btrcWebDriverHandleJs(const char* requestJson) {
	return btrcWebDriverSendJson(requestJson);
}

static const char* btrcWebDomElementKindName(int kind) {
	switch (kind) {
	case BTRC_WEB_DOM_ELEMENT_WINDOW: return "window";
	case BTRC_WEB_DOM_ELEMENT_CONTAINER: return "container";
	case BTRC_WEB_DOM_ELEMENT_BUTTON: return "button";
	case BTRC_WEB_DOM_ELEMENT_LABEL: return "label";
	case BTRC_WEB_DOM_ELEMENT_TEXT_INPUT: return "text_field";
	case BTRC_WEB_DOM_ELEMENT_CANVAS: return "gpu_canvas";
	case BTRC_WEB_DOM_ELEMENT_IMAGE: return "image";
	case BTRC_WEB_DOM_ELEMENT_PROGRESS: return "progress";
	case BTRC_WEB_DOM_ELEMENT_METER: return "level";
	case BTRC_WEB_DOM_ELEMENT_SLIDER: return "slider";
	case BTRC_WEB_DOM_ELEMENT_SELECT: return "select";
	case BTRC_WEB_DOM_ELEMENT_IFRAME: return "webview";
	default: return "view";
	}
}

static void btrcWebDriverCollectViewsJson(
	BtrcWebJsonBuf* j,
	int elementId,
	double offsetX,
	double offsetY,
	int* outCount
) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL) {
		return;
	}
	double absX = offsetX + node->x;
	double absY = offsetY + node->y;
	if (*outCount > 0) {
		btrcWebJsonAppendRaw(j, ",", 1u);
	}
	(*outCount)++;
	btrcWebJsonAppendFmt(j, "{\"id\":%d,\"kind\":", elementId);
	btrcWebJsonAppendEscaped(j, btrcWebDomElementKindName(node->kind));
	btrcWebJsonAppendStr(j, ",\"title\":");
	btrcWebJsonAppendEscaped(j, node->text);
	btrcWebJsonAppendStr(j, ",\"accessibilityLabel\":");
	btrcWebJsonAppendEscaped(j, node->accessibilityLabel);
	btrcWebJsonAppendFmt(
		j,
		",\"visible\":%s,\"enabled\":%s,\"frame\":{\"x\":%.2f,\"y\":%.2f,\"w\":%.2f,\"h\":%.2f}}",
		node->visible ? "true" : "false",
		node->enabled ? "true" : "false",
		absX,
		absY,
		node->width,
		node->height
	);
	for (int i = 0; i < node->childCount; i++) {
		btrcWebDriverCollectViewsJson(j, node->children[i], absX, absY, outCount);
	}
}

static int btrcWebDriverWindowIdByIndex(int windowIndex) {
	int seen = 0;
	int first = 0;
	for (int id = 1; id < BTRC_WEB_DOM_MAX_ELEMENTS; id++) {
		BtrcWebDomNode* node = &gWebDomState.nodes[id];
		if (!node->active || node->kind != BTRC_WEB_DOM_ELEMENT_WINDOW) {
			continue;
		}
		if (first == 0) {
			first = id;
		}
		if (seen == windowIndex) {
			return id;
		}
		seen++;
	}
	return first;
}

static int btrcWebDriverHitTest(int elementId, double x, double y, double offsetX, double offsetY) {
	BtrcWebDomNode* node = btrcWebDomNodeLookup(elementId);
	if (node == NULL || !node->visible) {
		return 0;
	}
	double absX = offsetX + node->x;
	double absY = offsetY + node->y;
	for (int i = node->childCount - 1; i >= 0; i--) {
		int hit = btrcWebDriverHitTest(node->children[i], x, y, absX, absY);
		if (hit != 0) {
			return hit;
		}
	}
	if (node->width > 0.0 && node->height > 0.0 &&
	    x >= absX && x <= absX + node->width &&
	    y >= absY && y <= absY + node->height) {
		return elementId;
	}
	return 0;
}

const char* btrcWebDriverInspectWindowsJson(void) {
	BtrcWebJsonBuf j;
	btrcWebJsonInit(&j, 1024u);
	btrcWebJsonAppendRaw(&j, "[", 1u);
	int winIdx = 0;
	for (int id = 1; id < BTRC_WEB_DOM_MAX_ELEMENTS; id++) {
		BtrcWebDomNode* node = &gWebDomState.nodes[id];
		if (!node->active || node->kind != BTRC_WEB_DOM_ELEMENT_WINDOW) {
			continue;
		}
		if (winIdx > 0) {
			btrcWebJsonAppendRaw(&j, ",", 1u);
		}
		btrcWebJsonAppendFmt(&j, "{\"index\":%d,\"id\":%d,\"title\":", winIdx, id);
		btrcWebJsonAppendEscaped(&j, node->text);
		btrcWebJsonAppendFmt(
			&j,
			",\"visible\":%s,\"frame\":{\"x\":%.2f,\"y\":%.2f,\"w\":%.2f,\"h\":%.2f},\"views\":[",
			node->visible ? "true" : "false",
			node->x,
			node->y,
			node->width,
			node->height
		);
		int viewCount = 0;
		for (int c = 0; c < node->childCount; c++) {
			btrcWebDriverCollectViewsJson(&j, node->children[c], 0.0, 0.0, &viewCount);
		}
		btrcWebJsonAppendStr(&j, "]}");
		winIdx++;
	}
	btrcWebJsonAppendRaw(&j, "]", 1u);
	free(gWebDriver.inspectBuf);
	gWebDriver.inspectBuf = (!j.failed && j.data != NULL) ? j.data : NULL;
	if (gWebDriver.inspectBuf == NULL) {
		free(j.data);
		return "[]";
	}
	return gWebDriver.inspectBuf;
}

bool btrcWebDriverInjectPointer(
	int windowIndex,
	int action,
	int button,
	double x,
	double y,
	int clickCount,
	unsigned int modifiers
) {
	int winId = btrcWebDriverWindowIdByIndex(windowIndex);
	if (winId == 0) {
		return false;
	}
	int targetId = btrcWebDriverHitTest(winId, x, y, 0.0, 0.0);
	if (targetId == 0) {
		targetId = winId;
	}
	int domButton = (button == 2) ? 2 : ((button == 3) ? 1 : 0);
	int evKind = BTRC_WEB_DOM_EVENT_POINTER_MOVE;
	if (action == 1) {
		evKind = BTRC_WEB_DOM_EVENT_POINTER_DOWN;
	} else if (action == 2) {
		evKind = BTRC_WEB_DOM_EVENT_POINTER_UP;
	}
	bool ok = btrcWebDomPushEvent(
		evKind,
		targetId,
		x,
		y,
		0.0,
		0.0,
		domButton,
		0,
		(int)modifiers,
		(double)clickCount,
		clickCount,
		""
	);
	if (action == 2) {
		BtrcWebDomNode* hitNode = btrcWebDomNodeLookup(targetId);
		if (hitNode != NULL && hitNode->kind == BTRC_WEB_DOM_ELEMENT_BUTTON && hitNode->enabled) {
			(void)btrcWebDomPushEvent(
				BTRC_WEB_DOM_EVENT_CLICK,
				targetId,
				x,
				y,
				0.0,
				0.0,
				domButton,
				0,
				(int)modifiers,
				(double)clickCount,
				clickCount,
				""
			);
		}
	}
	return ok;
}

bool btrcWebDriverInjectScroll(
	int windowIndex,
	double x,
	double y,
	double deltaX,
	double deltaY,
	bool precise,
	unsigned int modifiers
) {
	int winId = btrcWebDriverWindowIdByIndex(windowIndex);
	if (winId == 0) {
		return false;
	}
	int targetId = btrcWebDriverHitTest(winId, x, y, 0.0, 0.0);
	if (targetId == 0) {
		targetId = winId;
	}
	return btrcWebDomPushEvent(
		BTRC_WEB_DOM_EVENT_WHEEL,
		targetId,
		x,
		y,
		deltaX,
		deltaY,
		0,
		0,
		(int)modifiers,
		0.0,
		precise ? 1 : 0,
		""
	);
}

bool btrcWebDriverInjectMagnify(
	int windowIndex,
	double x,
	double y,
	double magnification,
	int phase,
	unsigned int modifiers
) {
	int winId = btrcWebDriverWindowIdByIndex(windowIndex);
	if (winId == 0) {
		return false;
	}
	int targetId = btrcWebDriverHitTest(winId, x, y, 0.0, 0.0);
	if (targetId == 0) {
		targetId = winId;
	}
	return btrcWebDomPushEvent(
		BTRC_WEB_DOM_EVENT_MAGNIFY,
		targetId,
		x,
		y,
		0.0,
		0.0,
		0,
		0,
		(int)modifiers,
		magnification,
		phase,
		""
	);
}

bool btrcWebDriverInjectTwoFingerTouch(
	int windowIndex,
	double x,
	double y,
	int touchPhase,
	long long id1,
	double normX1,
	double normY1,
	long long id2,
	double normX2,
	double normY2,
	double surfaceWidth,
	double surfaceHeight,
	unsigned int modifiers,
	double timestampSec
) {
	int winId = btrcWebDriverWindowIdByIndex(windowIndex);
	if (winId == 0) {
		return false;
	}
	int targetId = btrcWebDriverHitTest(winId, x, y, 0.0, 0.0);
	if (targetId == 0) {
		targetId = winId;
	}
	double sw = surfaceWidth > 0.0 ? surfaceWidth : 100.0;
	double sh = surfaceHeight > 0.0 ? surfaceHeight : 100.0;
	char packed[256];
	(void)snprintf(
		packed,
		sizeof(packed),
		"%lld,%d,%.3f,%.3f;%lld,%d,%.3f,%.3f",
		id1,
		touchPhase,
		normX1 * sw,
		normY1 * sh,
		id2,
		touchPhase,
		normX2 * sw,
		normY2 * sh
	);
	return btrcWebDomPushEvent(
		BTRC_WEB_DOM_EVENT_TOUCH,
		targetId,
		sw,
		sh,
		0.0,
		0.0,
		0,
		0,
		(int)modifiers,
		timestampSec,
		touchPhase,
		packed
	);
}

static bool btrcWebStrEqI(const char* a, const char* b) {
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

static int btrcWebDriverKeyCodeFromName(const char* keyName, const char* text) {
	if (keyName != NULL && keyName[0] != '\0') {
		if (btrcWebStrEqI(keyName, "escape") || btrcWebStrEqI(keyName, "esc")) return 27;
		if (btrcWebStrEqI(keyName, "return") || btrcWebStrEqI(keyName, "enter")) return 13;
		if (btrcWebStrEqI(keyName, "space") || strcmp(keyName, " ") == 0) return 32;
		if (btrcWebStrEqI(keyName, "tab")) return 9;
		if (btrcWebStrEqI(keyName, "backspace")) return 8;
		if (btrcWebStrEqI(keyName, "delete") || btrcWebStrEqI(keyName, "del")) return 46;
		if (btrcWebStrEqI(keyName, "left") || btrcWebStrEqI(keyName, "arrowleft")) return 37;
		if (btrcWebStrEqI(keyName, "up") || btrcWebStrEqI(keyName, "arrowup")) return 38;
		if (btrcWebStrEqI(keyName, "right") || btrcWebStrEqI(keyName, "arrowright")) return 39;
		if (btrcWebStrEqI(keyName, "down") || btrcWebStrEqI(keyName, "arrowdown")) return 40;
		if (btrcWebStrEqI(keyName, "home")) return 36;
		if (btrcWebStrEqI(keyName, "end")) return 35;
		if (btrcWebStrEqI(keyName, "pageup") || btrcWebStrEqI(keyName, "page_up")) return 33;
		if (btrcWebStrEqI(keyName, "pagedown") || btrcWebStrEqI(keyName, "page_down")) return 34;
		if (keyName[1] == '\0') {
			unsigned char ch = (unsigned char)toupper((unsigned char)keyName[0]);
			if ((ch >= '0' && ch <= '9') || (ch >= 'A' && ch <= 'Z')) {
				return (int)ch;
			}
			if (keyName[0] == '[') return 219;
			if (keyName[0] == '\\') return 220;
			if (keyName[0] == ']') return 221;
			if (keyName[0] == ',') return 188;
			if (keyName[0] == '-') return 189;
			if (keyName[0] == '.') return 190;
			if (keyName[0] == '/') return 191;
			if (keyName[0] == '=') return 187;
		}
	}
	if (text != NULL && text[0] != '\0' && text[1] == '\0') {
		unsigned char ch = (unsigned char)toupper((unsigned char)text[0]);
		if ((ch >= '0' && ch <= '9') || (ch >= 'A' && ch <= 'Z')) {
			return (int)ch;
		}
		if (ch == ' ') return 32;
	}
	return 0;
}

bool btrcWebDriverInjectKey(int windowIndex, const char* keyName, unsigned int modifiers, const char* text) {
	int winId = btrcWebDriverWindowIdByIndex(windowIndex);
	if (winId == 0) {
		return false;
	}
	int keyCode = btrcWebDriverKeyCodeFromName(keyName, text);
	bool ok = btrcWebDomPushEvent(
		BTRC_WEB_DOM_EVENT_KEY_DOWN,
		winId,
		0.0,
		0.0,
		0.0,
		0.0,
		0,
		keyCode,
		(int)modifiers,
		0.0,
		0,
		text != NULL ? text : ""
	);
	ok = btrcWebDomPushEvent(
		BTRC_WEB_DOM_EVENT_KEY_UP,
		winId,
		0.0,
		0.0,
		0.0,
		0.0,
		0,
		keyCode,
		(int)modifiers,
		0.0,
		0,
		""
	) && ok;
	return ok;
}

static uint32_t btrcWebPngCrc32(const unsigned char* data, size_t len) {
	uint32_t crc = 0xFFFFFFFFu;
	for (size_t i = 0u; i < len; i++) {
		crc ^= (uint32_t)data[i];
		for (int b = 0; b < 8; b++) {
			crc = (crc & 1u) != 0u ? (0xEDB88320u ^ (crc >> 1)) : (crc >> 1);
		}
	}
	return crc ^ 0xFFFFFFFFu;
}

static void btrcWebPutBe32(unsigned char* dst, uint32_t v) {
	dst[0] = (unsigned char)((v >> 24) & 0xFFu);
	dst[1] = (unsigned char)((v >> 16) & 0xFFu);
	dst[2] = (unsigned char)((v >> 8) & 0xFFu);
	dst[3] = (unsigned char)(v & 0xFFu);
}

static bool btrcWebWritePngChunk(FILE* fp, const char type[4], const unsigned char* payload, uint32_t len) {
	unsigned char header[8];
	btrcWebPutBe32(header, len);
	memcpy(header + 4u, type, 4u);
	if (fwrite(header, 1u, 8u, fp) != 8u) {
		return false;
	}
	if (len > 0u && fwrite(payload, 1u, (size_t)len, fp) != (size_t)len) {
		return false;
	}
	uint32_t crc = 0xFFFFFFFFu;
	for (size_t i = 0u; i < 4u; i++) {
		crc ^= (uint32_t)(unsigned char)type[i];
		for (int b = 0; b < 8; b++) {
			crc = (crc & 1u) != 0u ? (0xEDB88320u ^ (crc >> 1)) : (crc >> 1);
		}
	}
	for (uint32_t i = 0u; i < len; i++) {
		crc ^= (uint32_t)payload[i];
		for (int b = 0; b < 8; b++) {
			crc = (crc & 1u) != 0u ? (0xEDB88320u ^ (crc >> 1)) : (crc >> 1);
		}
	}
	unsigned char crcBytes[4];
	btrcWebPutBe32(crcBytes, crc ^ 0xFFFFFFFFu);
	return fwrite(crcBytes, 1u, 4u, fp) == 4u;
}

bool btrcWebDriverWritePng(const char* path, const unsigned char* rgba, int width, int height, uint64_t* outHash) {
	if (outHash != NULL) {
		*outHash = 0ULL;
	}
	if (path == NULL || path[0] == '\0' || rgba == NULL || width <= 0 || height <= 0 ||
	    width > BTRC_WEB_DOM_MAX_RASTER_DIM || height > BTRC_WEB_DOM_MAX_RASTER_DIM) {
		return false;
	}
	size_t byteCount = (size_t)width * (size_t)height * 4u;
	uint64_t hash = 14695981039346656037ULL;
	for (size_t i = 0u; i < byteCount; i++) {
		hash ^= (uint64_t)rgba[i];
		hash *= 1099511628211ULL;
	}
	if (outHash != NULL) {
		*outHash = hash;
	}
	size_t rowBytes = (size_t)width * 4u;
	size_t rawLen = (size_t)height * (rowBytes + 1u);
	unsigned char* raw = (unsigned char*)malloc(rawLen);
	if (raw == NULL) {
		return false;
	}
	uint32_t s1 = 1u;
	uint32_t s2 = 0u;
	for (int y = 0; y < height; y++) {
		unsigned char* dstRow = raw + (size_t)y * (rowBytes + 1u);
		dstRow[0] = 0u;
		memcpy(dstRow + 1u, rgba + (size_t)y * rowBytes, rowBytes);
		for (size_t i = 0u; i < rowBytes + 1u; i++) {
			s1 = (s1 + (uint32_t)dstRow[i]) % 65521u;
			s2 = (s2 + s1) % 65521u;
		}
	}
	size_t numBlocks = (rawLen + 65534u) / 65535u;
	size_t zLen = 2u + rawLen + numBlocks * 5u + 4u;
	unsigned char* zbuf = (unsigned char*)malloc(zLen);
	if (zbuf == NULL) {
		free(raw);
		return false;
	}
	size_t pos = 0u;
	zbuf[pos++] = 0x78u;
	zbuf[pos++] = 0x01u;
	size_t off = 0u;
	while (off < rawLen) {
		size_t chunk = rawLen - off;
		if (chunk > 65535u) {
			chunk = 65535u;
		}
		bool last = (off + chunk == rawLen);
		uint16_t len16 = (uint16_t)chunk;
		uint16_t nlen16 = (uint16_t)(~len16);
		zbuf[pos++] = last ? 0x01u : 0x00u;
		zbuf[pos++] = (unsigned char)(len16 & 0xFFu);
		zbuf[pos++] = (unsigned char)((len16 >> 8) & 0xFFu);
		zbuf[pos++] = (unsigned char)(nlen16 & 0xFFu);
		zbuf[pos++] = (unsigned char)((nlen16 >> 8) & 0xFFu);
		memcpy(zbuf + pos, raw + off, chunk);
		pos += chunk;
		off += chunk;
	}
	btrcWebPutBe32(zbuf + pos, (s2 << 16) | s1);
	pos += 4u;
	free(raw);

	(void)btrcWebPngCrc32;
	FILE* fp = fopen(path, "wb");
	if (fp == NULL) {
		free(zbuf);
		return false;
	}
	static const unsigned char kPngSig[8] = {137u, 80u, 78u, 71u, 13u, 10u, 26u, 10u};
	unsigned char ihdr[13];
	btrcWebPutBe32(ihdr + 0u, (uint32_t)width);
	btrcWebPutBe32(ihdr + 4u, (uint32_t)height);
	ihdr[8] = 8u;
	ihdr[9] = 6u;
	ihdr[10] = 0u;
	ihdr[11] = 0u;
	ihdr[12] = 0u;

	bool ok = fwrite(kPngSig, 1u, 8u, fp) == 8u &&
		btrcWebWritePngChunk(fp, "IHDR", ihdr, 13u) &&
		btrcWebWritePngChunk(fp, "IDAT", zbuf, (uint32_t)pos) &&
		btrcWebWritePngChunk(fp, "IEND", NULL, 0u);
	if (fclose(fp) != 0) {
		ok = false;
	}
	free(zbuf);
	return ok;
}

/* ------------------------------------------------------------------ */
/* Web Main-Thread @ui Class Destructor Affinity Queue                 */
/* ------------------------------------------------------------------ */

typedef struct BtrcWebUiDestroyItem {
	BtrcWebUiDestroyFn fn;
	void* obj;
} BtrcWebUiDestroyItem;

static BtrcWebUiDestroyItem gWebUiDestroyQueue[BTRC_WEB_UI_DESTROY_CAP];
static size_t gWebUiDestroyHead = 0u;
static size_t gWebUiDestroyCount = 0u;

void btrcWebUiDestroyDispatch(BtrcWebUiDestroyFn destroyFn, void* obj) {
	if (destroyFn == NULL) {
		return;
	}
	if (gWebUiDestroyCount >= BTRC_WEB_UI_DESTROY_CAP) {
		destroyFn(obj);
		return;
	}
	size_t slot = (gWebUiDestroyHead + gWebUiDestroyCount) % BTRC_WEB_UI_DESTROY_CAP;
	gWebUiDestroyQueue[slot].fn = destroyFn;
	gWebUiDestroyQueue[slot].obj = obj;
	gWebUiDestroyCount++;
	(void)btrcWebDomRequestWake();
}

int btrcWebUiDrainDestructors(int maxItems) {
	int limit = maxItems > 0 ? maxItems : (int)BTRC_WEB_UI_DESTROY_CAP;
	int drained = 0;
	while (drained < limit && gWebUiDestroyCount > 0u) {
		BtrcWebUiDestroyItem item = gWebUiDestroyQueue[gWebUiDestroyHead];
		gWebUiDestroyHead = (gWebUiDestroyHead + 1u) % BTRC_WEB_UI_DESTROY_CAP;
		gWebUiDestroyCount--;
		if (item.fn != NULL) {
			item.fn(item.obj);
		}
		drained++;
	}
	return drained;
}

int btrcWebUiPendingDestructorCount(void) {
	return (int)gWebUiDestroyCount;
}
