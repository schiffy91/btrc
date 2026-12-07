#ifndef BTRC_WEB_DOM_H
#define BTRC_WEB_DOM_H
/* Browser DOM and WebGPU <canvas> C11 bridge for Library.UI.Native.Web.
 *
 * Under Emscripten (__EMSCRIPTEN__), each function drives the live browser DOM
 * and WebGPU canvas via EM_JS and <emscripten/html5.h>. When compiled natively
 * as strict C11 for host verification, an in-memory DOM table and event ring
 * back the same API deterministically. */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

enum BtrcWebDomElementKind {
	BTRC_WEB_DOM_ELEMENT_WINDOW = 1,
	BTRC_WEB_DOM_ELEMENT_CONTAINER = 2,
	BTRC_WEB_DOM_ELEMENT_BUTTON = 3,
	BTRC_WEB_DOM_ELEMENT_LABEL = 4,
	BTRC_WEB_DOM_ELEMENT_TEXT_INPUT = 5,
	BTRC_WEB_DOM_ELEMENT_CANVAS = 6,
	BTRC_WEB_DOM_ELEMENT_IMAGE = 7,
	BTRC_WEB_DOM_ELEMENT_PROGRESS = 8,
	BTRC_WEB_DOM_ELEMENT_METER = 9,
	BTRC_WEB_DOM_ELEMENT_SLIDER = 10,
	BTRC_WEB_DOM_ELEMENT_SELECT = 11,
	BTRC_WEB_DOM_ELEMENT_IFRAME = 12
};

enum BtrcWebDomCursorKind {
	BTRC_WEB_DOM_CURSOR_DEFAULT = 0,
	BTRC_WEB_DOM_CURSOR_TEXT = 1,
	BTRC_WEB_DOM_CURSOR_POINTER = 2,
	BTRC_WEB_DOM_CURSOR_CROSSHAIR = 3,
	BTRC_WEB_DOM_CURSOR_RESIZE_EW = 4,
	BTRC_WEB_DOM_CURSOR_RESIZE_NS = 5,
	BTRC_WEB_DOM_CURSOR_OPEN_HAND = 6,
	BTRC_WEB_DOM_CURSOR_CLOSED_HAND = 7,
	BTRC_WEB_DOM_CURSOR_RESIZE_NWSE = 8,
	BTRC_WEB_DOM_CURSOR_RESIZE_NESW = 9
};

enum BtrcWebDomEventKind {
	BTRC_WEB_DOM_EVENT_NONE = 0,
	BTRC_WEB_DOM_EVENT_QUIT = 1,
	BTRC_WEB_DOM_EVENT_WAKE = 2,
	BTRC_WEB_DOM_EVENT_RESIZE = 3,
	BTRC_WEB_DOM_EVENT_POINTER_MOVE = 4,
	BTRC_WEB_DOM_EVENT_POINTER_DOWN = 5,
	BTRC_WEB_DOM_EVENT_POINTER_UP = 6,
	BTRC_WEB_DOM_EVENT_POINTER_ENTER = 7,
	BTRC_WEB_DOM_EVENT_POINTER_LEAVE = 8,
	BTRC_WEB_DOM_EVENT_WHEEL = 9,
	BTRC_WEB_DOM_EVENT_KEY_DOWN = 10,
	BTRC_WEB_DOM_EVENT_KEY_UP = 11,
	BTRC_WEB_DOM_EVENT_CLICK = 12,
	BTRC_WEB_DOM_EVENT_INPUT = 13,
	BTRC_WEB_DOM_EVENT_COMMIT = 14,
	BTRC_WEB_DOM_EVENT_CANCEL = 15,
	BTRC_WEB_DOM_EVENT_SLIDER_INPUT = 16,
	BTRC_WEB_DOM_EVENT_SLIDER_COMMIT = 17,
	BTRC_WEB_DOM_EVENT_SELECT_CHANGE = 18,
	BTRC_WEB_DOM_EVENT_SCROLL = 19,
	BTRC_WEB_DOM_EVENT_WEB_MESSAGE = 20,
	BTRC_WEB_DOM_EVENT_WEB_NAVIGATION = 21,
	BTRC_WEB_DOM_EVENT_FOCUS_GAINED = 22,
	BTRC_WEB_DOM_EVENT_FOCUS_LOST = 23,
	BTRC_WEB_DOM_EVENT_CLOSE_REQUESTED = 24
};

enum BtrcWebDomModifierMask {
	BTRC_WEB_DOM_MOD_SHIFT = 1,
	BTRC_WEB_DOM_MOD_CTRL = 2,
	BTRC_WEB_DOM_MOD_ALT = 4,
	BTRC_WEB_DOM_MOD_META = 8
};

/* Lifecycle, viewport and clock. */
bool btrcWebDomInit(void);
void btrcWebDomShutdown(void);
bool btrcWebDomIsInitialized(void);
double btrcWebDomViewportWidth(void);
double btrcWebDomViewportHeight(void);
double btrcWebDomDevicePixelRatio(void);
void btrcWebDomSetDocumentTitle(const char* title);
const char* btrcWebDomDocumentTitle(void);
uint64_t btrcWebDomMonotonicNowNs(void);
int btrcWebDomModifierState(void);
bool btrcWebDomRequestWake(void);
void btrcWebDomRequestQuit(void);
bool btrcWebDomQuitRequested(void);

/* DOM elements and hierarchy. */
int btrcWebDomElementCreate(int kind, const char* text);
void btrcWebDomElementDestroy(int elementId);
bool btrcWebDomElementExists(int elementId);
void btrcWebDomElementMountRoot(int elementId, bool visible);
void btrcWebDomElementAppendChild(int parentId, int childId);
void btrcWebDomElementInsertBefore(int parentId, int childId, int index);
void btrcWebDomElementRemoveChild(int parentId, int childId);
int btrcWebDomElementChildCount(int parentId);

/* Geometry, appearance, text, cursor and control attributes. */
void btrcWebDomElementSetRect(int elementId, double x, double y, double width, double height);
void btrcWebDomElementSetVisible(int elementId, bool visible);
void btrcWebDomElementSetEnabled(int elementId, bool enabled);
void btrcWebDomElementSetCursor(int elementId, int cursorKind);
void btrcWebDomElementSetFont(int elementId, double sizePoints, bool bold);
void btrcWebDomElementSetText(int elementId, const char* text);
const char* btrcWebDomElementText(int elementId);
void btrcWebDomElementSetPlaceholder(int elementId, const char* placeholder);
void btrcWebDomElementSetTooltip(int elementId, const char* tooltip);
void btrcWebDomElementSetAccessibilityLabel(int elementId, const char* label);
void btrcWebDomElementFocus(int elementId);
void btrcWebDomElementSetButtonRole(int elementId, int role);
void btrcWebDomElementSetMonospacedDigits(int elementId, bool enabled);
void btrcWebDomElementSetTextColor(int elementId, bool custom, int red, int green, int blue, int alpha);
void btrcWebDomElementSetAlignment(int elementId, int alignment);
void btrcWebDomElementSetSelected(int elementId, bool selected);
void btrcWebDomElementSetCentered(int elementId, bool centered);
void btrcWebDomElementSetWrapping(int elementId, bool wrapping);
void btrcWebDomElementSetSecondary(int elementId, bool secondary);
void btrcWebDomElementSetBordered(int elementId, bool bordered);
void btrcWebDomElementSetTransparent(int elementId, bool transparent);

/* Layout, containers, range controls, options, images and embedded frames. */
void btrcWebDomElementSetFlexLayout(int elementId, bool vertical, double spacing, int alignment);
void btrcWebDomElementSetPadding(int elementId, double top, double right, double bottom, double left);
void btrcWebDomElementSetPanelStyle(int elementId, int red, int green, int blue, int alpha, double radius, int appearance);
void btrcWebDomElementSetPanelBorder(int elementId, int red, int green, int blue, int alpha, double width);
void btrcWebDomElementSetGridLayout(int elementId, int columns, int rows, double columnSpacing, double rowSpacing);
void btrcWebDomElementSetScrollSize(int elementId, double width, double height);
void btrcWebDomElementSetScrollOffset(int elementId, double x, double y);
void btrcWebDomElementSetScrollBars(int elementId, bool horizontal, bool vertical, bool autoHide);
void btrcWebDomElementSetRange(int elementId, double minimum, double maximum, double step);
void btrcWebDomElementSetValue(int elementId, double value);
void btrcWebDomElementClearOptions(int elementId);
void btrcWebDomElementAddOption(int elementId, const char* key, const char* title, bool enabled);
void btrcWebDomElementSetSelectedIndex(int elementId, int index);
void btrcWebDomElementSetImageRGBA(int elementId, int width, int height, const unsigned char* pixels);
void btrcWebDomElementSetIframeSrcDoc(int elementId, const char* htmlDocument);
void btrcWebDomElementPostIframeMessage(int elementId, const char* json);

/* Browser clipboard and dialogs. */
bool btrcWebDomClipboardWrite(const char* text);
const char* btrcWebDomClipboardRead(void);
void btrcWebDomAlert(const char* title, const char* message);
int btrcWebDomConfirm(const char* title, const char* message);

/* Event ring (pushed by browser DOM listeners or host tests, polled on the UI thread). */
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
);
int btrcWebDomPollEvent(void);
int btrcWebDomEventTarget(void);
double btrcWebDomEventX(void);
double btrcWebDomEventY(void);
double btrcWebDomEventDeltaX(void);
double btrcWebDomEventDeltaY(void);
int btrcWebDomEventButton(void);
int btrcWebDomEventKey(void);
int btrcWebDomEventModifiers(void);
double btrcWebDomEventValue(void);
int btrcWebDomEventIntData(void);
const char* btrcWebDomEventText(void);

/* HTML5 <canvas> WebGPU surface bindings. */
int btrcWebDomCanvasCreate(double width, double height, bool capture);
const char* btrcWebDomCanvasSelector(int elementId);
void btrcWebDomCanvasSetPixelSize(int elementId, int pixelWidth, int pixelHeight);
int btrcWebDomCanvasPixelWidth(int elementId);
int btrcWebDomCanvasPixelHeight(int elementId);
bool btrcWebDomCanvasConfigureWebGPU(int elementId, int pixelWidth, int pixelHeight, bool hdr);
bool btrcWebDomCanvasIsWebGPUReady(int elementId);
bool btrcWebDomCanvasSupportsHDR(int elementId);

#endif
