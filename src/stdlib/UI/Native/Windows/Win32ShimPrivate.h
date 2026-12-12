#ifndef BTRC_WIN32_SHIM_PRIVATE_H
#define BTRC_WIN32_SHIM_PRIVATE_H
/* What the Win32 shim's source files share. Nothing here is the provider's:
 * BTRC sees only ../Shim/Shim.h, ShimControls.h and ShimWeb.h. */
#include "../Shim/ShimControls.h"

#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#define COBJMACROS
#include <windows.h>
#include <commctrl.h>
#include <ole2.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

/* A rectangle of a window's content where the drawn content shows through
 * the controls placed before it, in device pixels. */
typedef struct BtrcWinHole {
	RECT area;
	/* How many controls were placed before it. */
	int after;
} BtrcWinHole;

struct BtrcShimWindow {
	BtrcShimWindow* next;
	unsigned int id;
	HWND handle;
	/* The child below every control, where the drawn content is presented. */
	HWND content;
	/* The content's size in logical points, and the least it may be. */
	int width;
	int height;
	int minimumWidth;
	int minimumHeight;
	bool shown;
	bool minimized;
	/* Whether the window is the one the keyboard goes to. */
	bool active;
	bool inSizeMove;
	bool programmaticResize;
	bool hasCustomAppearance;
	bool darkAppearance;
	bool textInput;
	/* Drawn text input: the caret in client pixels, and whether a
	 * composition is open (Win32Accessibility.c). */
	RECT textArea;
	bool composing;
	struct BtrcWinPad *pads;
	bool pointerPadActive;
	HANDLE lastPointerDevice;
	UINT32 lastPointerFrame;
	int cursor;
	HCURSOR customCursor;
	HMONITOR lastMonitor;
	bool edrEnabled;
	/* The swapchain's frames are extended linear (btrcShimWindowSetColorSpace). */
	bool extendedSpace;
	BtrcShimWindow* sheetParent;
	wchar_t surrogate;
	/* The pointer: whether it is over the window, where, and which of the
	 * window's windows reports when it leaves. */
	bool inside;
	bool tracking;
	HWND tracked;
	double pointerX;
	double pointerY;
	/* The placement in progress, and the one before it. */
	struct BtrcShimControl* placed;
	int placedCount;
	BtrcWinHole* holes;
	int holeCount;
	int holeCapacity;
	/* Demand-driven DWM vblank display-link worker state. */
	bool displayFrameActive;
	HANDLE displayThread;
	HANDLE displayStopEvent;
	unsigned long long displayFrameSeq;
	int batchDepth;
	bool batchRedrawPending;
};

void btrcWinFail(const char* message);
wchar_t* btrcWinWide(const char* text);
char* btrcWinNarrow(const wchar_t* text);
double btrcWinScale(HWND handle);
HINSTANCE btrcWinModule(void);
HBRUSH btrcWinBackgroundBrush(void);
bool btrcWinIsDark(void);
unsigned long btrcWinCount(void);
BtrcShimWindow* btrcWinWindowOf(HWND handle);

/* How windows and controls look (Win32Look.c). */
enum { BTRC_WIN_THEME_NONE = 0, BTRC_WIN_THEME_EXPLORER, BTRC_WIN_THEME_FIELD };
/* The installed build of Windows, whatever the program's manifest says. */
DWORD btrcWinBuild(void);
/* The system's UI font at a DPI: its message font, in Segoe UI Variable's
 * optical size where Windows 11 has it. `size` in points of 1/96 inch, or
 * 0 for the system's. The caller owns the font. */
HFONT btrcWinLookFont(double size, bool bold, UINT dpi);
/* The default UI font at a DPI, owned by the toolkit. */
HFONT btrcWinLookDefaultFont(UINT dpi);
/* A top-level window's title bar: dark or light, with Mica behind it on
 * Windows 11 22H2 and later. */
void btrcWinLookWindow(HWND handle, bool dark);
/* A common control's visual style, dark or light where Windows has both. */
void btrcWinLookControl(HWND handle, int theme, bool dark);
/* The background of a text field and a list, and its brush (the toolkit's). */
COLORREF btrcWinLookFieldColour(bool dark);
HBRUSH btrcWinLookFieldBrush(bool dark);
/* What one wheel notch scrolls, in multiples of the default three lines,
 * after the person's own setting. */
double btrcWinWheelNotch(bool horizontal);

/* Antialiased drawing into a device context through Direct2D (Win32Paint.c),
 * for what the toolkit draws itself: fills, pictures and button symbols.
 * Coordinates are device pixels. Begin returns false when Direct2D cannot
 * draw there, and the caller draws nothing more. */
bool btrcWinPaintBegin(HDC drawing, const RECT* area, bool opaque, COLORREF background);
void btrcWinPaintRectangle(double x, double y, double width, double height, double radius, COLORREF colour, int alpha, double stroke);
void btrcWinPaintLine(double x0, double y0, double x1, double y1, double width, COLORREF colour);
void btrcWinPaintTriangle(double x0, double y0, double x1, double y1, double x2, double y2, COLORREF colour);
void btrcWinPaintCircle(double centerX, double centerY, double radius, COLORREF colour, double stroke);
/* RGBA rows, straight alpha, scaled into the rectangle. */
void btrcWinPaintPicture(const unsigned char* rgba, int width, int height, const RECT* into);
void btrcWinPaintEnd(void);

/* The controls of a window after its DPI changed (Win32Controls.c). */
void btrcWinControlsRescaled(BtrcShimWindow* window);
/* The controls of every window after the appearance changed. */
void btrcWinControlsRestyled(void);

/* What the driver surface of the window's drawn content is made on (Win32Surface.c). */
void* btrcWinContentWindow(BtrcShimWindow* window);
void* btrcWinContentModule(void);

/* The queue (Win32Shim.c). Push is what every window procedure does with
 * what happened; the other three are for tests that watch the queue being
 * drained. */
bool btrcWinPush(const BtrcShimEvent* event, const char* text);
void btrcWinPushTouchFrame(const BtrcShimEvent *events, unsigned int count);
int btrcWinQueued(unsigned int firstType, unsigned int lastType);
void btrcWinQueueFlush(void);
void btrcWinQueueFilter(bool (*accept)(const BtrcShimEvent* event));
void btrcWinQueueDiscardWindow(unsigned int id);
void btrcWinPushWindow(BtrcShimWindow* window, unsigned int type);
/* Queue what a mouse or keyboard message says, for the window, whichever of
 * its windows the message was for; false when the message is neither. */
bool btrcWinObserve(BtrcShimWindow* window, HWND source, UINT message, WPARAM wide, LPARAM value);

/* Drawn elements and drawn text input (Win32Accessibility.c): WM_GETOBJECT
 * and the IME messages; true when the message was answered. */
bool btrcWinAccessibilityObject(BtrcShimWindow* window, WPARAM wide, LPARAM value, LRESULT* result);
bool btrcWinImeMessage(BtrcShimWindow* window, UINT message, WPARAM wide, LPARAM value, LRESULT* result);

/* The controls (Win32Controls.c). */
void btrcWinTouchInit(void);
void btrcWinTouchAttach(BtrcShimWindow *window);
void btrcWinTouchReset(BtrcShimWindow *window);
void btrcWinObserveTouch(BtrcShimWindow *window, UINT message, WPARAM w, LPARAM l);
BtrcShimWindow *btrcWinFirstWindow(void);
bool btrcWinMenuAttach(HWND window);
void btrcWinMenuDetach(HWND window);
bool btrcWinMenuMessage(HWND window, UINT message, WPARAM w, LPARAM l);
bool btrcWinMenuShortcut(MSG *message);
bool btrcWinRegisterControls(void);
/* A notification a control sent its parent; true when it was one. */
bool btrcWinControlMessage(BtrcShimWindow* window, HWND handle, UINT message, WPARAM wide, LPARAM value, LRESULT* result);
/* For a kind of control that has a source file of its own (Win32Web.c): a
 * control that is a window of the given class, what its owner keeps for it
 * (let go when the control is destroyed), its window, and an event from it. */
BtrcShimControl* btrcWinControlHost(unsigned int id, const wchar_t* class, void* extension, void (*release)(void* extension));
HWND btrcWinControlHandle(BtrcShimControl* control);
void* btrcWinControlExtension(BtrcShimControl* control);
void btrcWinControlPushText(BtrcShimControl* control, unsigned int type, int data, const char* text);
void btrcWinControlPushEvent(BtrcShimControl* control, unsigned int type, int data, double value, const char* text);
#endif
