#ifndef BTRC_WEB_DOM_H
#define BTRC_WEB_DOM_H
/* Browser DOM and WebGPU <canvas> C11 bridge for Library.UI.Native.Web.
 *
 * Under Emscripten (__EMSCRIPTEN__), each function drives the live browser DOM,
 * Asyncify/promise file and directory pickers, accessible menubar and context
 * menus, offscreen 2D <canvas> text rasterizer, DOM + <canvas> compositor,
 * <dialog> modal sheets and WebGPU canvases via EM_JS / EM_ASYNC_JS.
 * When compiled natively as strict C11 for host verification, an in-memory DOM
 * registry, event ring, deterministic bitmap text rasterizer, software view
 * compositor and picker mock back the same API with zero browser dependencies. */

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
	BTRC_WEB_DOM_CURSOR_RESIZE_NESW = 9,
	BTRC_WEB_DOM_CURSOR_COPY = 10,
	BTRC_WEB_DOM_CURSOR_MOVE = 11,
	BTRC_WEB_DOM_CURSOR_NOT_ALLOWED = 12,
	/* No pointer is drawn over the element: CSS `cursor: none`. */
	BTRC_WEB_DOM_CURSOR_NONE = 13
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
	BTRC_WEB_DOM_EVENT_CLOSE_REQUESTED = 24,
	BTRC_WEB_DOM_EVENT_MENU_CHOSEN = 25,
	BTRC_WEB_DOM_EVENT_MENU_DISMISSED = 26,
	BTRC_WEB_DOM_EVENT_FILE_PICKER_DONE = 27,
	BTRC_WEB_DOM_EVENT_DIRECTORY_PICKER_DONE = 28,
	BTRC_WEB_DOM_EVENT_DISPLAY_FRAME = 29,
	BTRC_WEB_DOM_EVENT_MAGNIFY = 30,
	BTRC_WEB_DOM_EVENT_TOUCH = 31,
	BTRC_WEB_DOM_EVENT_SLIDER_RESET = 32,
	BTRC_WEB_DOM_EVENT_LIVE_RESIZE_START = 33,
	BTRC_WEB_DOM_EVENT_LIVE_RESIZE_END = 34,
	/* A shared-frame view accepted a frame (WebDomFrame.h). */
	BTRC_WEB_DOM_EVENT_FRAME_AVAILABLE = 35,
	/* A window mode turned on or off: the target is the window, intData the
	 * BtrcWebDomWindowMode, button 1 when it is on now, and keyCode the
	 * BtrcWebDomWindowModeReason. */
	BTRC_WEB_DOM_EVENT_WINDOW_MODE_CHANGED = 36,
	/* The pointer moved while the target window holds it: deltaX and deltaY
	 * are the distance in CSS pixels, right and down positive, added up since
	 * the last poll. Pointer-move events are not sent while a window holds the
	 * pointer. */
	BTRC_WEB_DOM_EVENT_POINTER_MOTION_RELATIVE = 37
};

/* A whole-window mode. The values are those of WindowMode in IWindow.btrc. */
enum BtrcWebDomWindowMode {
	/* The Fullscreen API on the window's root element. */
	BTRC_WEB_DOM_WINDOW_MODE_FULL_SCREEN = 0,
	/* The Pointer Lock API on the window's root element. */
	BTRC_WEB_DOM_WINDOW_MODE_POINTER_LOCK = 1,
	/* The Keyboard Lock API, which holds the keys only for a document in full
	 * screen: the grab is on only while the window is also in full screen. */
	BTRC_WEB_DOM_WINDOW_MODE_KEYBOARD_GRAB = 2
};

/* Why a mode changed. The values are those of WindowModeChangeReason in
 * IWindow.btrc. */
enum BtrcWebDomWindowModeReason {
	BTRC_WEB_DOM_WINDOW_MODE_REQUESTED = 0,
	BTRC_WEB_DOM_WINDOW_MODE_USER = 1,
	BTRC_WEB_DOM_WINDOW_MODE_FOCUS_LOST = 2,
	BTRC_WEB_DOM_WINDOW_MODE_REFUSED = 3
};

enum BtrcWebDomModifierMask {
	BTRC_WEB_DOM_MOD_SHIFT = 1,
	BTRC_WEB_DOM_MOD_CTRL = 2,
	BTRC_WEB_DOM_MOD_ALT = 4,
	BTRC_WEB_DOM_MOD_META = 8
};

enum BtrcWebDomAppearance {
	BTRC_WEB_DOM_APPEARANCE_SYSTEM = 0,
	BTRC_WEB_DOM_APPEARANCE_LIGHT = 1,
	BTRC_WEB_DOM_APPEARANCE_DARK = 2
};

enum BtrcWebDomMenuItemKind {
	BTRC_WEB_DOM_MENU_ITEM_ACTION = 0,
	BTRC_WEB_DOM_MENU_ITEM_SEPARATOR = 1,
	BTRC_WEB_DOM_MENU_ITEM_SUBMENU = 2,
	BTRC_WEB_DOM_MENU_ITEM_STANDARD_EDIT = 3
};

enum BtrcWebDomStandardEditAction {
	BTRC_WEB_DOM_STANDARD_EDIT_NONE = 0,
	BTRC_WEB_DOM_STANDARD_EDIT_CUT = 1,
	BTRC_WEB_DOM_STANDARD_EDIT_COPY = 2,
	BTRC_WEB_DOM_STANDARD_EDIT_PASTE = 3,
	BTRC_WEB_DOM_STANDARD_EDIT_SELECT_ALL = 4
};

enum BtrcWebDomPickerState {
	BTRC_WEB_DOM_PICKER_PENDING = 0,
	BTRC_WEB_DOM_PICKER_SELECTED = 1,
	BTRC_WEB_DOM_PICKER_CANCELLED = 2,
	BTRC_WEB_DOM_PICKER_FAILED = 3,
	BTRC_WEB_DOM_PICKER_UNAVAILABLE = 4
};

/* Lifecycle, viewport and clock. */
bool btrcWebDomInit(void);
void btrcWebDomShutdown(void);
bool btrcWebDomIsInitialized(void);
double btrcWebDomViewportWidth(void);
double btrcWebDomViewportHeight(void);
double btrcWebDomDevicePixelRatio(void);
/* Active browser input modality: 0 = pointer, 1 = touch, 2 = hybrid (touch + fine pointer). */
int btrcWebDomInputModality(void);
/* Browser safe-area inset in logical CSS pixels: side 0=top, 1=bottom, 2=left, 3=right. */
double btrcWebDomSafeAreaInset(int side);
/* Host-test overrides for input modality and safe-area insets. */
void btrcWebDomTestSetInputModality(int modality);
void btrcWebDomTestSetSafeAreaInsets(double top, double bottom, double left, double right);
void btrcWebDomSetDocumentTitle(const char* title);
const char* btrcWebDomDocumentTitle(void);
uint64_t btrcWebDomMonotonicNowNs(void);
int btrcWebDomModifierState(void);
bool btrcWebDomRequestWake(void);
void btrcWebDomScheduleWakeAt(double delayMs);
/* Returns control to the browser until the page queues an event for
 * btrcWebDomPollEvent or timeoutMs passes (never, when negative), so the
 * browser can run its event handlers and animation frames (Asyncify). False,
 * without waiting, where nothing can arrive: before btrcWebDomInit, outside
 * a page (node) and in the host build, which has no browser. */
bool btrcWebDomWaitForEvents(double timeoutMs);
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

/* Window sheets and theme appearance. */
bool btrcWebDomWindowPresentSheet(int windowId, int parentWindowId);
void btrcWebDomWindowDismissSheet(int windowId);
bool btrcWebDomWindowIsSheet(int windowId);
int btrcWebDomWindowSheetParent(int windowId);
void btrcWebDomWindowSetAppearance(int elementId, int appearance);
int btrcWebDomWindowAppearance(int elementId);
void btrcWebDomWindowSetDisplayFrameActive(int windowId, bool active);
bool btrcWebDomWindowIsDisplayFrameActive(int windowId);
int btrcWebDomWindowRefreshRateMillihertz(int windowId);
void btrcWebDomWindowBeginBatchUpdates(int windowId);
void btrcWebDomWindowEndBatchUpdates(int windowId);
int btrcWebDomWindowBatchDepth(int windowId);
/* Window modes, with the meaning btrcShimWindowSupportsMode,
 * btrcShimWindowRequestMode and btrcShimWindowModeActive have in Shim/Shim.h.
 * Supported means the browser has the API and the document may use it. Every
 * change is reported with one BTRC_WEB_DOM_EVENT_WINDOW_MODE_CHANGED event
 * when the browser answers, and a request the browser declines with one that
 * says off and BTRC_WEB_DOM_WINDOW_MODE_REFUSED. A keyboard grab asked for
 * outside full screen is declined, and one that is on ends with the window's
 * full screen or when the document loses focus. Destroying the window ends
 * its modes without events. */
bool btrcWebDomWindowSupportsMode(int windowId, int mode);
void btrcWebDomWindowRequestMode(int windowId, int mode, bool on);
bool btrcWebDomWindowModeActive(int windowId, int mode);
bool btrcWebDomPushDisplayFrame(
	int windowId,
	uint64_t timestampNs,
	uint64_t targetTimestampNs,
	int refreshRateMillihertz,
	double displayScale,
	uint64_t sequence
);

/* Geometry, appearance, text, cursor and control attributes. */
void btrcWebDomElementSetRect(int elementId, double x, double y, double width, double height);
void btrcWebDomElementSetVisible(int elementId, bool visible);
void btrcWebDomElementSetEnabled(int elementId, bool enabled);
void btrcWebDomElementSetCursor(int elementId, int cursorKind);
/* Give the element a cursor drawn from straight-alpha RGBA8888 pixels, or with
 * rgba NULL go back to the default cursor. scale is image pixels per CSS
 * pixel: the cursor is drawn width / scale by height / scale CSS pixels and
 * the hot spot, given in image pixels, scales with it. False when the image
 * is over 256 pixels or the drawn cursor over 128 CSS pixels on a side, when
 * the drawn cursor is under one CSS pixel, or when the browser does not take
 * the value; the element then keeps its standard cursor. */
bool btrcWebDomElementSetPixelCursor(int elementId, const unsigned char* rgba, int width, int height, int hotX, int hotY, double scale);
/* The size in CSS pixels the element's pixel cursor is drawn; false when it
 * has none. */
bool btrcWebDomElementPixelCursorSize(int elementId, double* width, double* height);
void btrcWebDomElementSetFont(int elementId, double sizePoints, bool bold);
void btrcWebDomElementSetText(int elementId, const char* text);
const char* btrcWebDomElementText(int elementId);
void btrcWebDomElementSetPlaceholder(int elementId, const char* placeholder);
void btrcWebDomElementSetTooltip(int elementId, const char* tooltip);
void btrcWebDomElementSetAccessibilityLabel(int elementId, const char* label);
void btrcWebDomElementFocus(int elementId);
void btrcWebDomElementSetButtonRole(int elementId, int role);
void btrcWebDomElementSetButtonSymbol(int elementId, const char* symbolName, const char* svgMarkup);
const char* btrcWebDomElementButtonSymbol(int elementId);
const char* btrcWebDomElementButtonSvg(int elementId);
void btrcWebDomElementSetMonospacedDigits(int elementId, bool enabled);
void btrcWebDomElementSetTextColor(int elementId, bool custom, int red, int green, int blue, int alpha);
void btrcWebDomElementSetAlignment(int elementId, int alignment);
int btrcWebDomElementAlignment(int elementId);
void btrcWebDomElementSetSelected(int elementId, bool selected);
void btrcWebDomElementSetCentered(int elementId, bool centered);
void btrcWebDomElementSetWrapping(int elementId, bool wrapping);
void btrcWebDomElementSetSecondary(int elementId, bool secondary);
void btrcWebDomElementSetBordered(int elementId, bool bordered);
bool btrcWebDomElementIsBordered(int elementId);
void btrcWebDomElementSetTransparent(int elementId, bool transparent);
void btrcWebDomElementSetProgressColor(int elementId, bool custom, int red, int green, int blue, int alpha);
bool btrcWebDomElementHasProgressColor(int elementId);
void btrcWebDomElementSetSliderAccentColor(int elementId, bool custom, int red, int green, int blue, int alpha);
bool btrcWebDomElementHasSliderAccentColor(int elementId);
void btrcWebDomElementSetSliderTrackColor(int elementId, bool custom, int red, int green, int blue, int alpha);
bool btrcWebDomElementHasSliderTrackColor(int elementId);

/* Layout, containers, range controls, options, images and embedded frames. */
void btrcWebDomElementSetFlexLayout(int elementId, bool vertical, double spacing, int alignment);
void btrcWebDomElementSetPadding(int elementId, double top, double right, double bottom, double left);
void btrcWebDomElementSetPanelStyle(int elementId, int red, int green, int blue, int alpha, double radius, int appearance);
void btrcWebDomElementSetPanelBorder(int elementId, int red, int green, int blue, int alpha, double width);
void btrcWebDomElementSetGridLayout(int elementId, int columns, int rows, double columnSpacing, double rowSpacing);
void btrcWebDomElementSetGridTracks(int elementId, const char* columnTemplate, const char* rowTemplate);
void btrcWebDomElementSetGridCell(int elementId, int column, int row, bool hidden);
const char* btrcWebDomElementGridColumns(int elementId);
const char* btrcWebDomElementGridRows(int elementId);
int btrcWebDomElementGridColumn(int elementId);
int btrcWebDomElementGridRow(int elementId);
bool btrcWebDomElementGridHidden(int elementId);
void btrcWebDomElementSetScrollSize(int elementId, double width, double height);
void btrcWebDomElementSetScrollOffset(int elementId, double x, double y);
void btrcWebDomElementSetScrollBars(int elementId, bool horizontal, bool vertical, bool autoHide);
void btrcWebDomElementSetRange(int elementId, double minimum, double maximum, double step);
void btrcWebDomElementSetValue(int elementId, double value);
void btrcWebDomElementSetSliderDefault(int elementId, bool hasDefault, double defaultValue);
bool btrcWebDomElementHasSliderDefault(int elementId);
double btrcWebDomElementSliderDefault(int elementId);
void btrcWebDomElementClearOptions(int elementId);
void btrcWebDomElementAddOption(int elementId, const char* key, const char* title, bool enabled);
void btrcWebDomElementSetSelectedIndex(int elementId, int index);
void btrcWebDomElementSetImageRGBA(int elementId, int width, int height, const unsigned char* pixels);
void btrcWebDomElementSetIframeSrcDoc(int elementId, const char* htmlDocument);
void btrcWebDomElementSetIframeAllowedOrigins(int elementId, const char* packedOrigins);
const char* btrcWebDomElementIframeAllowedOrigins(int elementId);
void btrcWebDomElementPostIframeMessage(int elementId, const char* json);

/* Browser clipboard and dialogs. */
bool btrcWebDomClipboardWrite(const char* text);
const char* btrcWebDomClipboardRead(void);
bool btrcWebDomClipboardHasText(void);
void btrcWebDomAlert(const char* title, const char* message);
int btrcWebDomConfirm(const char* title, const char* message);
int btrcWebDomConfirmButtons(const char* title, const char* message, const char* packedButtons, int count);
char* btrcWebDomPrompt(
	const char* title,
	const char* message,
	const char* defaultValue,
	const char* placeholder,
	const char* confirmLabel,
	const char* cancelLabel
);
void btrcWebDomFreeString(char* text);

/* DOM MenuBar, ContextMenu, shortcut dispatch and standard edit responder. */
int btrcWebDomMenuCreate(int token, bool isBar);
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
);
bool btrcWebDomMenuInstallBar(int menuId);
bool btrcWebDomMenuShowContext(int menuId, int anchorElementId, double x, double y);
void btrcWebDomMenuDismiss(int menuId);
void btrcWebDomMenuDestroy(int menuId);
int btrcWebDomMenuItemCount(int menuId);
bool btrcWebDomMenuIsActive(int menuId);
int btrcWebDomMenuActiveBarId(void);
int btrcWebDomMenuActiveContextId(void);
bool btrcWebDomMenuTriggerShortcut(int keyCode, int modifiers);
bool btrcWebDomPerformStandardEdit(int standardAction);

/* Browser File & Directory Pickers (sync Asyncify + async nonblocking) and download flush. */
int btrcWebDomChooseFileSync(
	int mode,
	const char* title,
	const char* initialDirectory,
	const char* defaultName,
	const char* filters,
	bool canCreateDirectories
);
int btrcWebDomChooseDirectorySync(const char* title, const char* initialDirectory);
int btrcWebDomChooseFileAsync(
	int mode,
	const char* title,
	const char* initialDirectory,
	const char* defaultName,
	const char* filters,
	bool canCreateDirectories
);
int btrcWebDomChooseDirectoryAsync(const char* title, const char* initialDirectory);
int btrcWebDomPickerState(int requestId);
int btrcWebDomPickerPathCount(int requestId);
const char* btrcWebDomPickerPathAt(int requestId, int index);
const char* btrcWebDomPickerError(int requestId);
void btrcWebDomPickerCancel(int requestId);
void btrcWebDomPickerRelease(int requestId);
bool btrcWebDomDownloadFile(const char* path);

/* Offscreen 2D <canvas> text rasterization and DOM + <canvas> composed capture. */
unsigned char* btrcWebDomRasterizeText(
	const char* text,
	double pixelSize,
	int weight,
	int lineHeight,
	int* outWidth,
	int* outHeight
);
bool btrcWebDomCaptureSetLayerRGBA(int elementId, int width, int height, const unsigned char* pixels);
void btrcWebDomCaptureClearLayers(void);
unsigned char* btrcWebDomCaptureElement(int rootElementId, int* outWidth, int* outHeight);
void btrcWebDomFreePixels(unsigned char* pixels);

/* Host C11 deterministic test/mock inspection hooks. */
void btrcWebDomTestResetPickerMock(void);
void btrcWebDomTestSetPickerMockResult(int state, const char* packedPaths, const char* errorMessage);
int btrcWebDomTestLastPickerMode(void);
const char* btrcWebDomTestLastPickerTitle(void);
const char* btrcWebDomTestLastPickerInitialDir(void);
const char* btrcWebDomTestLastPickerDefaultName(void);
const char* btrcWebDomTestLastPickerFilters(void);
bool btrcWebDomTestLastPickerCanCreateDirs(void);
const char* btrcWebDomTestLastDownloadedPath(void);
int btrcWebDomTestLastStandardEditAction(void);
int btrcWebDomTestWakeCount(void);
double btrcWebDomTestScheduledWakeDelayMs(void);
void btrcWebDomTestResetWakeMetrics(void);
void btrcWebDomTestSetDialogMock(int confirmIndex, bool promptConfirmed, const char* promptText);
void btrcWebDomTestResetDialogMock(void);
#ifndef __EMSCRIPTEN__
/* The browser's side of window modes, for host tests, which have no browser:
 * which modes it has (a bit per BtrcWebDomWindowMode, none at first), its
 * answer to the request that is waiting for one, a full screen or pointer
 * lock ended by the person, the document losing focus, and the pointer moving
 * under a lock. */
void btrcWebDomTestSetModeSupport(int modeMask);
void btrcWebDomTestAnswerModeRequest(int mode, bool granted);
void btrcWebDomTestEndMode(int mode);
void btrcWebDomTestBlurDocument(void);
void btrcWebDomTestMoveLockedPointer(double deltaX, double deltaY);
#endif
int btrcWebDomTestLastConfirmButtonCount(void);
const char* btrcWebDomTestLastConfirmButtons(void);
const char* btrcWebDomTestLastPromptDefault(void);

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
uint64_t btrcWebDomEventTimestampNs(void);
uint64_t btrcWebDomEventTargetTimestampNs(void);
uint64_t btrcWebDomEventSequence(void);

/* HTML5 <canvas> WebGPU surface bindings. */
int btrcWebDomCanvasCreate(double width, double height, bool capture);
const char* btrcWebDomCanvasSelector(int elementId);
void btrcWebDomCanvasSetPixelSize(int elementId, int pixelWidth, int pixelHeight);
int btrcWebDomCanvasPixelWidth(int elementId);
int btrcWebDomCanvasPixelHeight(int elementId);
/* Gives the canvas a 2D context for good: a canvas keeps the first kind of
 * context it hands out. Call it before btrcWebDomCanvasConfigureWebGPU on a
 * browser with no usable WebGPU device. False when the canvas already
 * presents through WebGPU or has no 2D context. */
bool btrcWebDomCanvasUse2D(int elementId);
bool btrcWebDomCanvasConfigureWebGPU(int elementId, int pixelWidth, int pixelHeight, bool hdr);
bool btrcWebDomCanvasIsWebGPUReady(int elementId);
bool btrcWebDomCanvasSupportsHDR(int elementId);
bool btrcWebDomCanvasClearRGBA(int elementId, int red, int green, int blue, int alpha);
bool btrcWebDomCanvasPresentRGBA(int elementId, int width, int height, const unsigned char* pixels);

/* Web telemetry (requestAnimationFrame hitches, GPU pacing, linear memory). */
bool btrcWebTelemetryStart(void);
void btrcWebTelemetryStop(void);
bool btrcWebTelemetryIsRunning(void);
void btrcWebTelemetryReset(void);
void btrcWebTelemetryRecordInputEvent(uint64_t count);
void btrcWebTelemetryUpdateDisplayRefresh(double hz);
void btrcWebTelemetryRecordRafFrame(uint64_t timestampNs, double intervalMs, int refreshRateMillihertz);
void btrcWebTelemetryRecordGpuAcquire(uint64_t waitNs, bool retried);
void btrcWebTelemetryRecordGpuPresent(double presentedTimeSec);
void btrcWebTelemetryRecordGpuExecution(double gpuExecMs, bool hadError);
void btrcWebTelemetryRecordGpuError(void);
void btrcWebTelemetryRecordGpuMemory(uint64_t bytes);
const char* btrcWebTelemetrySnapshotJson(void);
bool btrcWebTelemetryWriteSnapshot(const char* path);
double btrcWebTelemetryMaxHitchMs(void);
uint64_t btrcWebTelemetryHitches16Ms(void);
uint64_t btrcWebTelemetryHitches33Ms(void);
uint64_t btrcWebTelemetryHitches100Ms(void);
uint64_t btrcWebTelemetryHitches500Ms(void);
uint64_t btrcWebTelemetryFrameCount(void);
uint64_t btrcWebTelemetryGpuErrorCount(void);
uint64_t btrcWebTelemetryInputEventsReceived(void);
double btrcWebTelemetryDisplayRefreshHz(void);
double btrcWebTelemetryPhysFootprintMb(void);
double btrcWebTelemetryGpuAllocatedMb(void);

/* Web live app-driver bridge (window.__btrcDriver.send(jsonRpc)). */
typedef void (*BtrcWebDriverCommandFn)(void);
bool btrcWebDriverStart(BtrcWebDriverCommandFn handler);
void btrcWebDriverStop(void);
bool btrcWebDriverIsRunning(void);
const char* btrcWebDriverCurrentRequest(void);
void btrcWebDriverSetResponse(const char* responseJson);
const char* btrcWebDriverSendJson(const char* requestJson);
const char* btrcWebDriverInspectWindowsJson(void);
bool btrcWebDriverInjectPointer(
	int windowIndex,
	int action,
	int button,
	double x,
	double y,
	int clickCount,
	unsigned int modifiers
);
bool btrcWebDriverInjectScroll(
	int windowIndex,
	double x,
	double y,
	double deltaX,
	double deltaY,
	bool precise,
	unsigned int modifiers
);
bool btrcWebDriverInjectMagnify(
	int windowIndex,
	double x,
	double y,
	double magnification,
	int phase,
	unsigned int modifiers
);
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
);
bool btrcWebDriverInjectKey(int windowIndex, const char* keyName, unsigned int modifiers, const char* text);
bool btrcWebDriverWritePng(const char* path, const unsigned char* rgba, int width, int height, uint64_t* outHash);

/* Web main-thread @ui class destructor affinity queue. */
typedef void (*BtrcWebUiDestroyFn)(void* obj);
void btrcWebUiDestroyDispatch(BtrcWebUiDestroyFn destroyFn, void* obj);
int btrcWebUiDrainDestructors(int maxItems);
int btrcWebUiPendingDestructorCount(void);

#endif
