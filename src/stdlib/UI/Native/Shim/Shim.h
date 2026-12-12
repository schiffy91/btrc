#ifndef BTRC_SHIM_H
#define BTRC_SHIM_H
/* The portable C contract for the shim GUI provider (native Wayland on Linux,
 * Win32 on Windows, JNI views on Android, UIKit on iOS). BTRC sees windows as
 * opaque handles and input as plain events it polls each turn; no toolkit
 * callback enters BTRC.
 *
 * Every function but btrcShimPushWake belongs to the thread that called
 * btrcShimInit. Coordinates and sizes are the content's logical points. */
#include <stdbool.h>

typedef struct BtrcShimWindow BtrcShimWindow;

enum BtrcShimPhysicalKeySet {
	BTRC_SHIM_PHYSICAL_NONE,
	BTRC_SHIM_PHYSICAL_XKB,
	BTRC_SHIM_PHYSICAL_AT_SET1,
	BTRC_SHIM_PHYSICAL_USB_KEYBOARD,
	BTRC_SHIM_PHYSICAL_EVDEV
};

typedef struct BtrcShimEvent {
	unsigned int type;
	unsigned int window;
	/* For BTRC_SHIM_EVENT_CONTROL_*: the id the control was made with. */
	unsigned int control;
	float x;
	float y;
	float wheelX;
	float wheelY;
	unsigned int button;
	unsigned int clicks;
	unsigned int scancode;
	enum BtrcShimPhysicalKeySet physicalSet;
	unsigned int physicalCode;
	unsigned int key;
	unsigned int modifiers;
	int data1;
	int data2;
	int down;
	int repeat;
	/* For BTRC_SHIM_EVENT_CONTROL_SLIDER_CHANGED and _SCROLLBAR_CHANGED: the
	 * value asked for. */
	double value;
	const char* text;
	/* For BTRC_SHIM_EVENT_TOUCH, one touch of a frame: its id, stable while
	 * the touch lasts; a BtrcShimTouchPhase and a BtrcShimTouchKind; where it
	 * is (a direct touch in x and y, in content points; an indirect one in
	 * touchX and touchY, from 0 to 1 across a surface touchWidth by
	 * touchHeight points with its origin at the top-left); the frame's
	 * monotonic time in seconds; and how many touches of the same frame
	 * follow it, 0 for its last. */
	long long touchId;
	unsigned int touchPhase;
	unsigned int touchKind;
	double touchX;
	double touchY;
	double touchWidth;
	double touchHeight;
	double touchTime;
	unsigned int touchRemaining;
	/* A compositor gesture, relative to its beginning. Rotation is radians CCW. */
	unsigned int gestureKind;
	unsigned int gesturePhase;
	unsigned int gestureFingers;
	double gestureX;
	double gestureY;
	double gestureScale;
	double gestureRotation;
	/* For BTRC_SHIM_EVENT_DISPLAY_FRAME: monotonic timing, display properties and sequence. */
	unsigned long long frameTimestampNs;
	unsigned long long frameTargetTimestampNs;
	int frameRefreshRateMillihertz;
	double frameDisplayScale;
	unsigned long long frameSequence;
	/* Monotonic capture timestamp in nanoseconds (0 when not populated by the shim). */
	unsigned long long timestampNs;
	/* Non-zero when a mouse motion/button event originated from a direct touchscreen contact. */
	unsigned int pointerDirectTouch;
} BtrcShimEvent;

enum BtrcShimEventType {
	BTRC_SHIM_EVENT_NONE = 0,
	BTRC_SHIM_EVENT_QUIT,
	BTRC_SHIM_EVENT_USER,
	BTRC_SHIM_EVENT_WINDOW_SHOWN,
	BTRC_SHIM_EVENT_WINDOW_HIDDEN,
	BTRC_SHIM_EVENT_WINDOW_EXPOSED,
	BTRC_SHIM_EVENT_WINDOW_RESIZED,
	BTRC_SHIM_EVENT_WINDOW_PIXEL_SIZE_CHANGED,
	BTRC_SHIM_EVENT_WINDOW_DISPLAY_SCALE_CHANGED,
	BTRC_SHIM_EVENT_WINDOW_MINIMIZED,
	BTRC_SHIM_EVENT_WINDOW_RESTORED,
	BTRC_SHIM_EVENT_WINDOW_MOUSE_ENTER,
	BTRC_SHIM_EVENT_WINDOW_MOUSE_LEAVE,
	BTRC_SHIM_EVENT_WINDOW_FOCUS_GAINED,
	BTRC_SHIM_EVENT_WINDOW_FOCUS_LOST,
	BTRC_SHIM_EVENT_WINDOW_CLOSE_REQUESTED,
	BTRC_SHIM_EVENT_KEY_DOWN,
	BTRC_SHIM_EVENT_KEY_UP,
	BTRC_SHIM_EVENT_TEXT_EDITING,
	BTRC_SHIM_EVENT_TEXT_INPUT,
	BTRC_SHIM_EVENT_MOUSE_MOTION,
	BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN,
	BTRC_SHIM_EVENT_MOUSE_BUTTON_UP,
	/* wheelX and wheelY are notches of a wheel, or with data1 set points of a
	 * touchpad's own scrolling. */
	BTRC_SHIM_EVENT_MOUSE_WHEEL,
	/* What a person did to a native control (GtkControls.h). */
	BTRC_SHIM_EVENT_CONTROL_ACTIVATED,
	BTRC_SHIM_EVENT_CONTROL_FOCUS_GAINED,
	BTRC_SHIM_EVENT_CONTROL_FOCUS_LOST,
	BTRC_SHIM_EVENT_CONTROL_SLIDER_PRESSED,
	BTRC_SHIM_EVENT_CONTROL_SLIDER_CHANGED,
	BTRC_SHIM_EVENT_CONTROL_SLIDER_RELEASED,
	BTRC_SHIM_EVENT_CONTROL_SLIDER_CANCELLED,
	/* A select's list was opened; an item (data1) became the one a choice
	 * would take; an item (data1) was chosen; the list was closed without a
	 * choice, by Escape when data1 is 1. */
	BTRC_SHIM_EVENT_CONTROL_SELECT_OPENED,
	BTRC_SHIM_EVENT_CONTROL_SELECT_CANDIDATE,
	BTRC_SHIM_EVENT_CONTROL_SELECT_CHOSEN,
	BTRC_SHIM_EVENT_CONTROL_SELECT_DISMISSED,
	/* A text field's text is now `text`, composition included when data1 is
	 * 1; Return was pressed in it; Escape was pressed in it. */
	BTRC_SHIM_EVENT_CONTROL_TEXT_CHANGED,
	BTRC_SHIM_EVENT_CONTROL_TEXT_ACTIVATED,
	BTRC_SHIM_EVENT_CONTROL_TEXT_ESCAPED,
	/* A scroll bar was moved to `value`; data1 is 1 for the vertical bar. */
	BTRC_SHIM_EVENT_CONTROL_SCROLLBAR_CHANGED,
	/* A web view's page posted the JSON in `text`; a web view decided the
	 * navigation to the address in `text` as data1 says (GtkWeb.h). */
	BTRC_SHIM_EVENT_CONTROL_WEB_MESSAGE,
	BTRC_SHIM_EVENT_CONTROL_WEB_NAVIGATION,
	/* One touch of a frame (the touch fields above). A frame lists every
	 * touch whose state changed; the provider carries the others as
	 * stationary. */
	BTRC_SHIM_EVENT_TOUCH,
	BTRC_SHIM_EVENT_MENU_CHOSEN,
	BTRC_SHIM_EVENT_MENU_DISMISSED,
	BTRC_SHIM_EVENT_TOUCH_GESTURE,
	BTRC_SHIM_EVENT_WINDOW_SCREEN_CHANGED,
	BTRC_SHIM_EVENT_DISPLAY_FRAME,
	BTRC_SHIM_EVENT_WINDOW_LIVE_RESIZE_START,
	BTRC_SHIM_EVENT_WINDOW_LIVE_RESIZE_END,
	/* A window mode turned on or off, asked for or not: data1 is the
	 * BtrcShimWindowMode, down whether it is on now, data2 the
	 * BtrcShimWindowModeReason. */
	BTRC_SHIM_EVENT_WINDOW_MODE_CHANGED,
	/* The pointer moved while BTRC_SHIM_WINDOW_MODE_POINTER_LOCK is on: x and
	 * y are the distance in content points, right and down positive, without
	 * pointer acceleration where the system offers that. timestampNs as for
	 * BTRC_SHIM_EVENT_MOUSE_MOTION, which is not sent while the lock is on. */
	BTRC_SHIM_EVENT_POINTER_MOTION_RELATIVE,
	/* Assistive technology asked a drawn view's element for an action
	 * (ShimAccessibility.h): `control` is the view, data1 and data2 the low
	 * and high 32 bits of the element's key, `button` the action. */
	BTRC_SHIM_EVENT_ACCESSIBILITY_ACTION,
	/* The input method asked for an editing command, named in `text` as
	 * AppKit names it ("deleteBackward:"), on the focused view. */
	BTRC_SHIM_EVENT_TEXT_COMMAND,
	/* The composite views of ShimViews.h; each event's fields are given
	 * with the functions of its view there. */
	BTRC_SHIM_EVENT_HOST_RESIZED,
	BTRC_SHIM_EVENT_TOOLBAR_ITEM,
	BTRC_SHIM_EVENT_TOOLBAR_TOGGLE,
	BTRC_SHIM_EVENT_TOOLBAR_SEARCH,
	BTRC_SHIM_EVENT_SPLIT_RESIZED,
	BTRC_SHIM_EVENT_SPLIT_COLLAPSED,
	BTRC_SHIM_EVENT_SPLIT_ITEM,
	BTRC_SHIM_EVENT_TABLE_VISIBLE,
	BTRC_SHIM_EVENT_TABLE_SELECTION,
	BTRC_SHIM_EVENT_TABLE_ACTIVATED,
	BTRC_SHIM_EVENT_TABLE_SORT,
	BTRC_SHIM_EVENT_TABLE_EXPANDED,
	BTRC_SHIM_EVENT_TABLE_EDITED,
	BTRC_SHIM_EVENT_TABLE_TOGGLED,
	BTRC_SHIM_EVENT_POPOVER_CLOSED,
	BTRC_SHIM_EVENT_DIALOG_CLOSED,
	BTRC_SHIM_EVENT_TAB_SELECTED,
	BTRC_SHIM_EVENT_TAB_CLOSE_REQUESTED,
	BTRC_SHIM_EVENT_TAB_MOVED,
	BTRC_SHIM_EVENT_TAB_ADD_REQUESTED
};

enum BtrcShimTouchPhase {
	BTRC_SHIM_TOUCH_BEGAN = 0,
	BTRC_SHIM_TOUCH_MOVED,
	BTRC_SHIM_TOUCH_STATIONARY,
	BTRC_SHIM_TOUCH_ENDED,
	BTRC_SHIM_TOUCH_CANCELLED
};

enum BtrcShimTouchKind {
	BTRC_SHIM_TOUCH_INDIRECT = 0,
	BTRC_SHIM_TOUCH_DIRECT = 1
};

/* Bits of btrcShimTouchCapability. */
enum BtrcShimTouchSupport {
	BTRC_SHIM_TOUCH_SUPPORTS_INDIRECT = 1,
	BTRC_SHIM_TOUCH_SUPPORTS_DIRECT = 2
};

/* A BTRC_SHIM_EVENT_CONTROL_SLIDER_CHANGED event's data1: how the person
 * asked for another value. A jump names the value (a drag, a click on the
 * track); the others are relative to the value the slider has. */
enum BtrcShimSliderChange {
	BTRC_SHIM_SLIDER_JUMP = 0,
	BTRC_SHIM_SLIDER_STEP_BACKWARD,
	BTRC_SHIM_SLIDER_STEP_FORWARD,
	BTRC_SHIM_SLIDER_PAGE_BACKWARD,
	BTRC_SHIM_SLIDER_PAGE_FORWARD,
	BTRC_SHIM_SLIDER_START,
	BTRC_SHIM_SLIDER_END,
	BTRC_SHIM_SLIDER_ASSISTIVE_VALUE,
	BTRC_SHIM_SLIDER_RESET_DEFAULT
};

/* An event's `key`: the keys the provider acts on. Letters and brackets
 * arrive in `scancode` as their unshifted character, whatever the modifiers. */
enum BtrcShimKey {
	BTRC_SHIM_KEY_UNKNOWN = 0,
	BTRC_SHIM_KEY_ESCAPE,
	BTRC_SHIM_KEY_RETURN,
	BTRC_SHIM_KEY_KP_ENTER,
	BTRC_SHIM_KEY_SPACE,
	BTRC_SHIM_KEY_LEFT,
	BTRC_SHIM_KEY_RIGHT,
	BTRC_SHIM_KEY_UP,
	BTRC_SHIM_KEY_DOWN,
	BTRC_SHIM_KEY_TAB,
	BTRC_SHIM_KEY_BACKSPACE,
	BTRC_SHIM_KEY_DELETE,
	BTRC_SHIM_KEY_HOME,
	BTRC_SHIM_KEY_END,
	BTRC_SHIM_KEY_LSHIFT,
	BTRC_SHIM_KEY_RSHIFT,
	BTRC_SHIM_KEY_LALT,
	BTRC_SHIM_KEY_RALT,
	BTRC_SHIM_KEY_A,
	BTRC_SHIM_KEY_C,
	BTRC_SHIM_KEY_V,
	BTRC_SHIM_KEY_PAGE_UP,
	BTRC_SHIM_KEY_PAGE_DOWN,
	BTRC_SHIM_KEY_F10,
	BTRC_SHIM_KEY_MENU
};

enum BtrcShimScancode {
	BTRC_SHIM_SCANCODE_A = 'a',
	BTRC_SHIM_SCANCODE_C = 'c',
	BTRC_SHIM_SCANCODE_D = 'd',
	BTRC_SHIM_SCANCODE_Q = 'q',
	BTRC_SHIM_SCANCODE_S = 's',
	BTRC_SHIM_SCANCODE_V = 'v',
	BTRC_SHIM_SCANCODE_W = 'w',
	BTRC_SHIM_SCANCODE_X = 'x',
	BTRC_SHIM_SCANCODE_Z = 'z',
	BTRC_SHIM_SCANCODE_LEFTBRACKET = '[',
	BTRC_SHIM_SCANCODE_RIGHTBRACKET = ']',
	BTRC_SHIM_SCANCODE_BACKSPACE = 8,
	BTRC_SHIM_SCANCODE_LEFT = 0x100,
	BTRC_SHIM_SCANCODE_END = 0x101
};

enum BtrcShimModifier {
	BTRC_SHIM_MOD_SHIFT = 1,
	BTRC_SHIM_MOD_CTRL = 2,
	BTRC_SHIM_MOD_ALT = 4,
	BTRC_SHIM_MOD_GUI = 8
};

enum BtrcShimCursor {
	BTRC_SHIM_CURSOR_DEFAULT = 0,
	BTRC_SHIM_CURSOR_TEXT = 1,
	BTRC_SHIM_CURSOR_POINTER = 2,
	BTRC_SHIM_CURSOR_CROSSHAIR = 3,
	BTRC_SHIM_CURSOR_RESIZE_EW = 4,
	BTRC_SHIM_CURSOR_RESIZE_NS = 5,
	BTRC_SHIM_CURSOR_OPEN_HAND = 6,
	BTRC_SHIM_CURSOR_CLOSED_HAND = 7,
	BTRC_SHIM_CURSOR_RESIZE_NWSE = 8,
	BTRC_SHIM_CURSOR_RESIZE_NESW = 9,
	BTRC_SHIM_CURSOR_COPY = 10,
	BTRC_SHIM_CURSOR_MOVE = 11,
	BTRC_SHIM_CURSOR_NOT_ALLOWED = 12,
	/* No pointer is drawn over the window's content. */
	BTRC_SHIM_CURSOR_NONE = 13
};

/* Start GTK once for the process; false when no display can be opened. */
bool btrcShimInit(void);
const char* btrcShimError(void);
/* Whether the controls GTK draws are dark or light: one setting for the
 * whole application, which the last window to ask decides. */
void btrcShimSetDarkAppearance(bool dark);
typedef void (*BtrcShimLiveResizeFn)(unsigned int windowId, int width, int height);
void btrcShimSetLiveResizeCallback(BtrcShimLiveResizeFn callback);
bool btrcShimIsMainThread(void);
unsigned long long btrcShimTicksNS(void);

/* A hidden, resizable window whose content is `width` by `height`, or NULL. */
BtrcShimWindow* btrcShimWindowCreate(const char* title, int width, int height);
void btrcShimWindowDestroy(BtrcShimWindow* window);
unsigned int btrcShimWindowId(BtrcShimWindow* window);
bool btrcShimWindowShow(BtrcShimWindow* window);
bool btrcShimWindowPresentSheet(BtrcShimWindow* window, BtrcShimWindow* parent);
bool btrcShimWindowHide(BtrcShimWindow* window);
bool btrcShimWindowIsHidden(BtrcShimWindow* window);
bool btrcShimWindowIsMinimized(BtrcShimWindow* window);
void btrcShimWindowSetTitle(BtrcShimWindow* window, const char* title);
void btrcShimWindowSetSize(BtrcShimWindow* window, int width, int height);
void btrcShimWindowSetMinimumSize(BtrcShimWindow* window, int width, int height);
void btrcShimWindowSetDarkAppearance(BtrcShimWindow* window, bool dark);
void btrcShimWindowInheritAppearance(BtrcShimWindow* window);
int btrcShimWindowWidth(BtrcShimWindow* window);
int btrcShimWindowHeight(BtrcShimWindow* window);
int btrcShimWindowPixelWidth(BtrcShimWindow* window);
int btrcShimWindowPixelHeight(BtrcShimWindow* window);
double btrcShimWindowPixelDensity(BtrcShimWindow* window);
int btrcShimWindowRefreshRateMillihertz(BtrcShimWindow* window);
long long btrcShimWindowDisplayId(BtrcShimWindow* window);
/* Safe-area insets (top, bottom, left, right) in logical points for notches and system bars. */
void btrcShimWindowSafeAreaInsets(BtrcShimWindow* window, double* top, double* bottom, double* left, double* right);
/* Active input modality: 0 = pointer, 1 = touch, 2 = hybrid (touch + fine pointer/trackpad). */
int btrcShimInputModality(void);
/* Demand-driven OS display-link toggle (0 Hz idle when false). */
void btrcShimWindowSetDisplayFrameActive(BtrcShimWindow* window, bool active);
void btrcShimWindowSetCursor(BtrcShimWindow* window, int cursor);
/* Install an RGBA8888 pixel cursor (or clear when rgba is NULL); returns false on platforms that forbid bitmap cursors.
 * scale is image pixels per content point: the cursor is drawn width / scale by height / scale points, and the
 * hot spot, given in image pixels, scales with it. */
bool btrcShimWindowSetPixelCursor(BtrcShimWindow* window, const unsigned char* rgba, int width, int height, int hotX, int hotY, double scale);

/* A whole-window mode the program asks the window system for. */
enum BtrcShimWindowMode {
	/* The window fills its screen with no frame; on a phone, the system bars hide. */
	BTRC_SHIM_WINDOW_MODE_FULL_SCREEN = 0,
	/* The pointer is hidden and held in the window, and its movement arrives
	 * as BTRC_SHIM_EVENT_POINTER_MOTION_RELATIVE. Buttons and the wheel still
	 * arrive as usual, at the place the pointer was held. */
	BTRC_SHIM_WINDOW_MODE_POINTER_LOCK = 1,
	/* Key combinations the system keeps for itself arrive as this window's
	 * key events while it has the keyboard. */
	BTRC_SHIM_WINDOW_MODE_KEYBOARD_GRAB = 2
};

/* Why a mode changed, in a BTRC_SHIM_EVENT_WINDOW_MODE_CHANGED event's data2. */
enum BtrcShimWindowModeReason {
	/* The program's own request took effect. */
	BTRC_SHIM_WINDOW_MODE_REQUESTED = 0,
	/* The person changed it through the system: a title bar control, the
	 * system's shortcut, Escape in a browser. */
	BTRC_SHIM_WINDOW_MODE_USER = 1,
	/* The window stopped being the active window, which ends a pointer lock
	 * and a keyboard grab. Neither comes back by itself. */
	BTRC_SHIM_WINDOW_MODE_FOCUS_LOST = 2,
	/* The system declined a request to turn the mode on. */
	BTRC_SHIM_WINDOW_MODE_REFUSED = 3
};

/* Whether this window system has the mode at all. False means a request for
 * it can never succeed here, and the provider throws before it asks. */
bool btrcShimWindowSupportsMode(BtrcShimWindow* window, int mode);
/* Ask for a mode to turn on or off. Every change is reported with one
 * BTRC_SHIM_EVENT_WINDOW_MODE_CHANGED event, at once or when the system
 * answers. A request to turn a mode on that the system declines is answered
 * with one such event saying off and BTRC_SHIM_WINDOW_MODE_REFUSED. A request
 * for the state the mode is already in, or is already changing to, is
 * answered with nothing. Destroying the window ends its modes without events. */
void btrcShimWindowRequestMode(BtrcShimWindow* window, int mode, bool on);
/* Whether the mode is on now, as the last event for it said. */
bool btrcShimWindowModeActive(BtrcShimWindow* window, int mode);
/* A modal message with one button; returns when it is dismissed. */
void btrcShimWindowShowMessage(BtrcShimWindow* window, const char* title, const char* message);
/* A modal confirmation dialog with count buttons separated by ASCII 0x1F; returns 0-based index or -1 if dismissed. */
int btrcShimWindowConfirm(BtrcShimWindow* window, const char* title, const char* message, const char* packedButtons, int count);
/* A modal text-input prompt dialog; returns a malloc'd UTF-8 string for btrcShimFree, or NULL when cancelled. */
char* btrcShimWindowPrompt(BtrcShimWindow* window, const char* title, const char* message, const char* defaultValue, const char* placeholder, const char* confirmLabel, const char* cancelLabel);
/* Nested view-update batching: defer native layout/placement commits until outermost end. */
void btrcShimWindowBeginBatchUpdates(BtrcShimWindow* window);
void btrcShimWindowEndBatchUpdates(BtrcShimWindow* window);
/* Extended dynamic range (EDR) display capability and preference for GPU views on this window. */
void btrcShimWindowSetExtendedDynamicRange(BtrcShimWindow* window, bool enabled);
double btrcShimWindowCurrentEdrHeadroom(BtrcShimWindow* window);
double btrcShimWindowPotentialEdrHeadroom(BtrcShimWindow* window);
/* The color space the frames on the window's surface are in from now on:
 * 0 sRGB, 1 Display P3, 2 ITU-R BT.2020, 3 extended linear, the numbers of
 * Library.GPU's GPUColorSpace. The GPU driver configures the swapchain
 * itself. This is for what a swapchain cannot say: Android shows a wide
 * gamut or an extended range only in a window whose color mode asks for it.
 * While the space is extended linear, btrcShimWindowCurrentEdrHeadroom
 * reports the display's headroom as it does after
 * btrcShimWindowSetExtendedDynamicRange(window, true). A window is in sRGB
 * until this is called. */
void btrcShimWindowSetColorSpace(BtrcShimWindow* window, int colorSpace);

/* Whether native controls and RGBA frames can be presented before a GPU view requests a device. */
bool btrcShimWindowSupportsSoftware(BtrcShimWindow* window);

/* Whether frames reach the screen as pictures and not on the surface. */
bool btrcShimWindowShowsPictures(BtrcShimWindow* window);
/* One copied RGBA frame, or NULL to remove a software image after the
 * first frame has actually been presented on the GPU surface below it. */
void btrcShimWindowShowPicture(BtrcShimWindow* window, const unsigned char* pixels, int pixelWidth, int pixelHeight);

/* Text entry for the provider's own editor. Text a key types always follows
 * that key as a TEXT_INPUT event; while text input is active the input method
 * also composes, and its preedit arrives as TEXT_EDITING events. */
void btrcShimWindowStartTextInput(BtrcShimWindow* window);
void btrcShimWindowStopTextInput(BtrcShimWindow* window);
bool btrcShimWindowTextInputActive(BtrcShimWindow* window);
void btrcShimWindowClearComposition(BtrcShimWindow* window);
void btrcShimWindowSetTextInputArea(BtrcShimWindow* window, int x, int y, int width, int height);

typedef struct BtrcShimMenu BtrcShimMenu;
bool btrcShimHasMenuBar(void);
bool btrcShimHasContextMenus(void);
BtrcShimMenu *btrcShimMenuCreate(int token, bool bar);
int btrcShimMenuAdd(BtrcShimMenu *menu, int parent, int kind, int id, const char *title, bool enabled,
                    bool checked, const char *key, unsigned modifiers, const char *shortcut);
bool btrcShimMenuPresent(BtrcShimMenu *menu, BtrcShimWindow *window, double x, double y);
void btrcShimMenuDestroy(BtrcShimMenu *menu);
unsigned int btrcShimModState(void);
/* Which touch streams this platform delivers as BTRC_SHIM_EVENT_TOUCH, as
 * BtrcShimTouchSupport bits, and when one is missing, why: a static string.
 * Both hold before btrcShimInit. */
int btrcShimTouchCapability(void);
const char* btrcShimTouchLimitation(void);
bool btrcShimSetClipboardText(const char* text);
bool btrcShimHasClipboardText(void);
/* One line of text in the system's font, `pixelSize` pixels high and bold
 * or not: white straight-alpha RGBA, row after row, at least `lineHeight`
 * rows with the line centred in them. The pixels are a malloc'd copy for
 * btrcShimFreePixels, with their size; NULL when nothing can be drawn. */
unsigned char* btrcShimRasterizeText(const char* text, double pixelSize, bool bold, int lineHeight, int* width, int* height);
void btrcShimFreePixels(unsigned char* pixels);
/* The clipboard's text as a malloc'd copy for btrcShimFree, or NULL. */
char* btrcShimGetClipboardText(void);
void btrcShimFree(char* text);

/* One queued event, after letting GTK run what is pending without waiting.
 * The text pointer is valid until the next poll or wait. */
int btrcShimPollEvent(BtrcShimEvent* out);
/* As btrcShimPollEvent, waiting up to the timeout for the first event. */
int btrcShimWaitEvent(BtrcShimEvent* out, int timeoutMilliseconds);
/* Wake a waiting thread with a USER event; safe from any thread. */
bool btrcShimPushWake(void);

/* One folder-dialog transaction: 0 while pending, then 1 selected,
 * 2 cancelled, 3 failed. The caller releases what Open returned. */
typedef struct BtrcShimFolderDialog BtrcShimFolderDialog;
BtrcShimFolderDialog* btrcShimFolderDialogOpen(BtrcShimWindow* window, const char* initialDirectory, const char* title);
int btrcShimFolderDialogState(BtrcShimFolderDialog* dialog);
const char* btrcShimFolderDialogPath(const BtrcShimFolderDialog* dialog);
void btrcShimFolderDialogRelease(BtrcShimFolderDialog* dialog);

/* One general file/folder-dialog transaction: 0 while pending, then 1 selected,
 * 2 cancelled, 3 failed, 4 unavailable/unsupported. The caller releases what
 * Open returned. */
typedef struct BtrcShimFileDialog BtrcShimFileDialog;
BtrcShimFileDialog* btrcShimFileDialogOpen(BtrcShimWindow* window, int mode, const char* title, const char* initialDirectory, const char* defaultName, const char* filters, bool canCreateDirectories);
int btrcShimFileDialogState(BtrcShimFileDialog* dialog);
int btrcShimFileDialogPathCount(const BtrcShimFileDialog* dialog);
const char* btrcShimFileDialogPathAt(const BtrcShimFileDialog* dialog, int index);
void btrcShimFileDialogRelease(BtrcShimFileDialog* dialog);

/* Automation: what a tool that sends real input through the display server
 * cannot learn from it. None of these delivers input. */
enum BtrcShimDisplay {
	BTRC_SHIM_DISPLAY_NONE = 0,
	BTRC_SHIM_DISPLAY_WAYLAND = 1,
	BTRC_SHIM_DISPLAY_X11 = 2,
	BTRC_SHIM_DISPLAY_WIN32 = 3,
	BTRC_SHIM_DISPLAY_ANDROID = 4,
	BTRC_SHIM_DISPLAY_IOS = 5
};
int btrcShimAutomationDisplay(void);
/* The id of the open window with this title, or 0. */
unsigned int btrcShimWindowNamed(const char* title);
/* A count of what the display server has delivered so far. */
unsigned long btrcShimAutomationSerial(void);
/* Let GTK run until something arrives after `serial` and arrivals then
 * pause, or the timeout passes; 1 when something arrived. What arrives is
 * queued as always. */
int btrcShimAutomationAwait(unsigned long serial, int timeoutMilliseconds);
/* 1 when the pointer is over the window's content, at this content position. */
int btrcShimAutomationPointer(unsigned int window, double* x, double* y);
/* How many windows the provider has open. */
int btrcShimAutomationWindows(void);
/* 1 when the window's keyboard focus is in a text field. */
int btrcShimAutomationTextFocused(unsigned int window);

/* Live app-driver synthetic input injection and window framebuffer capture.
 * All calls run on the UI thread; btrcShimCaptureWindowRgba returns a malloc'd
 * RGBA8888 pixel buffer to be freed with btrcShimFreePixels (or NULL). */
bool btrcShimInjectClick(unsigned int windowId, double x, double y, int button, int clickCount);
bool btrcShimInjectDrag(unsigned int windowId, double fromX, double fromY, double toX, double toY, int steps);
bool btrcShimInjectScroll(unsigned int windowId, double x, double y, double dx, double dy, bool momentum);
bool btrcShimInjectTwoFingerSwipe(unsigned int windowId, double x, double y, double dx, double dy, int steps);
bool btrcShimInjectPinch(unsigned int windowId, double x, double y, double magnification, int steps);
bool btrcShimInjectKey(unsigned int windowId, const char* keyName, const char* text, unsigned int modifiers);
unsigned char* btrcShimCaptureWindowRgba(unsigned int windowId, int* outWidth, int* outHeight);
#endif
