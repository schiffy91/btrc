/* The Win32 side of the shim provider; ../Shim/Shim.h is the contract.
 *
 * A window is a top-level HWND. Its drawn content is presented on a child
 * window that fills the client area and lies below every control
 * (Win32Surface.c); controls are child windows above it (Win32Controls.c).
 * Window procedures only queue events: BTRC polls them each turn. */
#include "Win32ShimPrivate.h"
#include "../Shim/ShimInjectUtil.h"

#include <math.h>

static HCURSOR btrcWinResolveCursor(const BtrcShimWindow* window) {
	if (window != NULL && window->customCursor != NULL) { return window->customCursor; }
	int kind = window != NULL ? window->cursor : BTRC_SHIM_CURSOR_DEFAULT;
	LPCWSTR id = IDC_ARROW;
	switch (kind) {
	case BTRC_SHIM_CURSOR_TEXT: id = IDC_IBEAM; break;
	case BTRC_SHIM_CURSOR_POINTER: id = IDC_HAND; break;
	case BTRC_SHIM_CURSOR_CROSSHAIR: id = IDC_CROSS; break;
	case BTRC_SHIM_CURSOR_RESIZE_EW: id = IDC_SIZEWE; break;
	case BTRC_SHIM_CURSOR_RESIZE_NS: id = IDC_SIZENS; break;
	case BTRC_SHIM_CURSOR_OPEN_HAND: id = IDC_HAND; break;
	case BTRC_SHIM_CURSOR_CLOSED_HAND: id = IDC_SIZEALL; break;
	case BTRC_SHIM_CURSOR_RESIZE_NWSE: id = IDC_SIZENWSE; break;
	case BTRC_SHIM_CURSOR_RESIZE_NESW: id = IDC_SIZENESW; break;
	case BTRC_SHIM_CURSOR_COPY: id = IDC_ARROW; break;
	case BTRC_SHIM_CURSOR_MOVE: id = IDC_SIZEALL; break;
	case BTRC_SHIM_CURSOR_NOT_ALLOWED: id = IDC_NO; break;
	default: id = IDC_ARROW; break;
	}
	return LoadCursorW(NULL, id);
}

static void btrcWinApplyCursorNow(BtrcShimWindow* window) {
	if (window == NULL || window->handle == NULL) { return; }
	POINT pt;
	if (!GetCursorPos(&pt)) { return; }
	HWND under = WindowFromPoint(pt);
	if (under == window->handle || IsChild(window->handle, under)) {
		SetCursor(btrcWinResolveCursor(window));
	}
}

typedef struct BtrcDxgiOutputDesc1 {
	WCHAR DeviceName[32];
	RECT DesktopCoordinates;
	BOOL AttachedToDesktop;
	int Rotation;
	HMONITOR Monitor;
	UINT BitsPerColor;
	int ColorSpace;
	FLOAT RedPrimary[2];
	FLOAT GreenPrimary[2];
	FLOAT BluePrimary[2];
	FLOAT WhitePoint[2];
	FLOAT MinLuminance;
	FLOAT MaxLuminance;
	FLOAT MaxFullFrameLuminance;
} BtrcDxgiOutputDesc1;

typedef HRESULT (WINAPI *BtrcCreateDXGIFactory1Fn)(REFIID riid, void** ppFactory);
typedef HRESULT (WINAPI *BtrcEnumAdapters1Fn)(void* self, UINT idx, void** ppAdapter);
typedef HRESULT (WINAPI *BtrcEnumOutputsFn)(void* self, UINT idx, void** ppOutput);
typedef HRESULT (WINAPI *BtrcQIUnknownFn)(void* self, REFIID riid, void** ppv);
typedef ULONG (WINAPI *BtrcReleaseUnknownFn)(void* self);
typedef HRESULT (WINAPI *BtrcGetDesc1Fn)(void* self, BtrcDxgiOutputDesc1* pDesc);

static double btrcWinQueryMonitorEdrHeadroom(HMONITOR target) {
	static const GUID kIIDFactory1 = {0x770aae78u, 0xf26fu, 0x4dbau, {0xa8u, 0x29u, 0x25u, 0x3cu, 0x83u, 0xd1u, 0xb3u, 0x87u}};
	static const GUID kIIDOutput6  = {0x068346e8u, 0xaaecu, 0x4b84u, {0xadu, 0xd7u, 0x13u, 0x7fu, 0x51u, 0x3fu, 0x77u, 0xa1u}};
	HMODULE dxgi = LoadLibraryW(L"dxgi.dll");
	if (dxgi == NULL) { return 1.0; }
	BtrcCreateDXGIFactory1Fn createFactory = (BtrcCreateDXGIFactory1Fn)(void*)GetProcAddress(dxgi, "CreateDXGIFactory1");
	double headroom = 1.0;
	void* factory = NULL;
	if (createFactory != NULL && SUCCEEDED(createFactory(&kIIDFactory1, &factory)) && factory != NULL) {
		void** fvt = *(void***)factory;
		BtrcEnumAdapters1Fn enumAdapters = (BtrcEnumAdapters1Fn)fvt[12];
		for (UINT a = 0; ; a++) {
			void* adapter = NULL;
			if (FAILED(enumAdapters(factory, a, &adapter)) || adapter == NULL) { break; }
			void** avt = *(void***)adapter;
			BtrcEnumOutputsFn enumOutputs = (BtrcEnumOutputsFn)avt[7];
			for (UINT o = 0; ; o++) {
				void* output = NULL;
				if (FAILED(enumOutputs(adapter, o, &output)) || output == NULL) { break; }
				void** ovt = *(void***)output;
				BtrcQIUnknownFn qi = (BtrcQIUnknownFn)ovt[0];
				void* out6 = NULL;
				if (SUCCEEDED(qi(output, &kIIDOutput6, &out6)) && out6 != NULL) {
					void** o6vt = *(void***)out6;
					BtrcGetDesc1Fn getDesc1 = (BtrcGetDesc1Fn)o6vt[22];
					BtrcDxgiOutputDesc1 desc1;
					memset(&desc1, 0, sizeof(desc1));
					if (SUCCEEDED(getDesc1(out6, &desc1)) && (target == NULL || desc1.Monitor == target)) {
						/* DXGI_COLOR_SPACE_RGB_FULL_G2084_NONE_P2020 == 12 */
						if (desc1.ColorSpace == 12 && desc1.MaxLuminance > 80.0f) {
							double ratio = (double)desc1.MaxLuminance / 80.0;
							if (ratio > headroom) { headroom = ratio; }
						}
					}
					((BtrcReleaseUnknownFn)o6vt[2])(out6);
				}
				((BtrcReleaseUnknownFn)ovt[2])(output);
			}
			((BtrcReleaseUnknownFn)avt[2])(adapter);
		}
		((BtrcReleaseUnknownFn)fvt[2])(factory);
	}
	FreeLibrary(dxgi);
	return headroom >= 1.0 ? headroom : 1.0;
}

#include <dwmapi.h>
#include <shobjidl.h>
#include <windowsx.h>

enum { BTRC_WIN_QUEUE = 16384 };

struct BtrcShimFolderDialog {
	volatile LONG refCount;
	volatile LONG state;
	volatile LONG cancelled;
	char* title;
	char* initialDirectory;
	char* path;
};

struct BtrcShimFileDialog {
	volatile LONG refCount;
	volatile LONG state;
	volatile LONG cancelled;
	int mode;
	char* title;
	char* initialDirectory;
	char* defaultName;
	char* filters;
	char** paths;
	int pathCount;
};

static struct {
	BtrcShimEvent events[BTRC_WIN_QUEUE];
	char* texts[BTRC_WIN_QUEUE];
	unsigned int head;
	unsigned int count;
	CRITICAL_SECTION lock;
	HANDLE wake;
	bool (*accept)(const BtrcShimEvent* event);
	/* The text of the event last handed out, kept until the next poll. */
	char* handed;
} btrcWinQueue;

static DWORD btrcWinThread;
static HINSTANCE btrcWinInstance;
static BtrcShimWindow* btrcWinWindows;
BtrcShimWindow *btrcWinFirstWindow(void) { return btrcWinWindows; }
static unsigned int btrcWinNextId = 1u;
static unsigned long btrcWinSerial;
static char btrcWinFailure[160];
static bool btrcWinDark;
static bool btrcWinDarkExplicit;
static HBRUSH btrcWinBackground;
static UINT btrcWinSizeMove;
static BtrcShimLiveResizeFn btrcWinLiveResize;

static bool btrcWinSystemPrefersDark(void) {
	DWORD value = 1u;
	DWORD size = sizeof value;
	if (RegGetValueW(HKEY_CURRENT_USER, L"Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize", L"AppsUseLightTheme", RRF_RT_REG_DWORD, NULL, &value, &size) == ERROR_SUCCESS) {
		return value == 0u;
	}
	return false;
}

static bool btrcWinWindowIsDark(const BtrcShimWindow* window) {
	if (window != NULL && window->hasCustomAppearance) { return window->darkAppearance; }
	if (btrcWinDarkExplicit) { return btrcWinDark; }
	return btrcWinSystemPrefersDark();
}

static void btrcWinApplyWindowAppearance(BtrcShimWindow* window) {
	if (window == NULL || window->handle == NULL) { return; }
	BOOL value = btrcWinWindowIsDark(window) ? TRUE : FALSE;
	/* 20: DWMWA_USE_IMMERSIVE_DARK_MODE, the title bar's own colours. */
	DwmSetWindowAttribute(window->handle, 20u, &value, sizeof value);
	RedrawWindow(window->handle, NULL, NULL, RDW_INVALIDATE | RDW_ERASE | RDW_ALLCHILDREN);
}

void btrcShimSetLiveResizeCallback(BtrcShimLiveResizeFn callback) { btrcWinLiveResize = callback; }

void btrcWinFail(const char* message) { lstrcpynA(btrcWinFailure, message, (int)sizeof btrcWinFailure); }

const char* btrcShimError(void) { return btrcWinFailure; }

/* UTF-8 in the contract, UTF-16 in Win32. Both return malloc'd copies. */
wchar_t* btrcWinWide(const char* text) {
	if (text == NULL) { text = ""; }
	int length = MultiByteToWideChar(CP_UTF8, 0, text, -1, NULL, 0);
	wchar_t* wide = malloc((size_t)(length > 0 ? length : 1) * sizeof *wide);
	if (wide == NULL) { return NULL; }
	if (length <= 0 || MultiByteToWideChar(CP_UTF8, 0, text, -1, wide, length) <= 0) { wide[0] = L'\0'; }
	return wide;
}

char* btrcWinNarrow(const wchar_t* text) {
	if (text == NULL) { text = L""; }
	int length = WideCharToMultiByte(CP_UTF8, 0, text, -1, NULL, 0, NULL, NULL);
	char* narrow = malloc((size_t)(length > 0 ? length : 1));
	if (narrow == NULL) { return NULL; }
	if (length <= 0 || WideCharToMultiByte(CP_UTF8, 0, text, -1, narrow, length, NULL, NULL) <= 0) { narrow[0] = '\0'; }
	return narrow;
}

static char* btrcWinCopy(const char* text) {
	if (text == NULL) { return NULL; }
	size_t length = strlen(text) + 1u;
	char* copy = malloc(length);
	if (copy != NULL) { memcpy(copy, text, length); }
	return copy;
}

bool btrcWinPush(const BtrcShimEvent* event, const char* text) {
	bool queued = false;
	EnterCriticalSection(&btrcWinQueue.lock);
	bool (*accept)(const BtrcShimEvent*) = btrcWinQueue.accept;
	if ((accept == NULL || accept(event)) && btrcWinQueue.count < BTRC_WIN_QUEUE) {
		unsigned int slot = (btrcWinQueue.head + btrcWinQueue.count) % BTRC_WIN_QUEUE;
		btrcWinQueue.events[slot] = *event;
		if (btrcWinQueue.events[slot].timestampNs == 0ULL) { btrcWinQueue.events[slot].timestampNs = btrcShimTicksNS(); }
		btrcWinQueue.events[slot].text = NULL;
		btrcWinQueue.texts[slot] = btrcWinCopy(text);
		btrcWinQueue.count++;
		queued = true;
	}
	LeaveCriticalSection(&btrcWinQueue.lock);
	return queued;
}

void btrcWinPushTouchFrame(const BtrcShimEvent *events, unsigned int count) {
	EnterCriticalSection(&btrcWinQueue.lock);
	if (count > BTRC_WIN_QUEUE - btrcWinQueue.count) goto done;
	for (unsigned int i = 0; i < count; i++) {
		if (btrcWinQueue.accept && !btrcWinQueue.accept(&events[i])) goto done;
	}
	for (unsigned int i = 0; i < count; i++) {
		unsigned int slot = (btrcWinQueue.head + btrcWinQueue.count++) % BTRC_WIN_QUEUE;
		btrcWinQueue.events[slot] = events[i];
		btrcWinQueue.texts[slot] = NULL;
	}
done:
	LeaveCriticalSection(&btrcWinQueue.lock);
}

int btrcWinQueued(unsigned int firstType, unsigned int lastType) {
	int found = 0;
	EnterCriticalSection(&btrcWinQueue.lock);
	for (unsigned int index = 0; index < btrcWinQueue.count; index++) {
		unsigned int type = btrcWinQueue.events[(btrcWinQueue.head + index) % BTRC_WIN_QUEUE].type;
		if (type >= firstType && type <= lastType) { found++; }
	}
	LeaveCriticalSection(&btrcWinQueue.lock);
	return found;
}

void btrcWinQueueFlush(void) {
	EnterCriticalSection(&btrcWinQueue.lock);
	for (unsigned int index = 0; index < btrcWinQueue.count; index++) {
		unsigned int slot = (btrcWinQueue.head + index) % BTRC_WIN_QUEUE;
		free(btrcWinQueue.texts[slot]);
		btrcWinQueue.texts[slot] = NULL;
	}
	btrcWinQueue.head = 0u;
	btrcWinQueue.count = 0u;
	LeaveCriticalSection(&btrcWinQueue.lock);
}

void btrcWinQueueFilter(bool (*accept)(const BtrcShimEvent* event)) {
	EnterCriticalSection(&btrcWinQueue.lock);
	btrcWinQueue.accept = accept;
	LeaveCriticalSection(&btrcWinQueue.lock);
}

void btrcWinPushWindow(BtrcShimWindow* window, unsigned int type) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = type;
	event.window = window->id;
	btrcWinPush(&event, NULL);
}

BtrcShimWindow* btrcWinWindowOf(HWND handle) {
	for (BtrcShimWindow* window = btrcWinWindows; window != NULL; window = window->next) {
		if (window->handle == handle) { return window; }
	}
	return NULL;
}

double btrcWinScale(HWND handle) {
	UINT dpi = GetDpiForWindow(handle);
	return dpi == 0u ? 1.0 : (double)dpi / 96.0;
}

unsigned int btrcShimModState(void) {
	unsigned int state = 0u;
	if (GetKeyState(VK_SHIFT) < 0) { state |= BTRC_SHIM_MOD_SHIFT; }
	if (GetKeyState(VK_CONTROL) < 0) { state |= BTRC_SHIM_MOD_CTRL; }
	if (GetKeyState(VK_MENU) < 0) { state |= BTRC_SHIM_MOD_ALT; }
	if (GetKeyState(VK_LWIN) < 0 || GetKeyState(VK_RWIN) < 0) { state |= BTRC_SHIM_MOD_GUI; }
	return state;
}

static unsigned int btrcWinKey(WPARAM virtualKey, LPARAM flags) {
	bool extended = (flags & (1 << 24)) != 0;
	switch (virtualKey) {
	case VK_ESCAPE: return BTRC_SHIM_KEY_ESCAPE;
	case VK_RETURN: return extended ? BTRC_SHIM_KEY_KP_ENTER : BTRC_SHIM_KEY_RETURN;
	case VK_SPACE: return BTRC_SHIM_KEY_SPACE;
	case VK_LEFT: return BTRC_SHIM_KEY_LEFT;
	case VK_RIGHT: return BTRC_SHIM_KEY_RIGHT;
	case VK_UP: return BTRC_SHIM_KEY_UP;
	case VK_DOWN: return BTRC_SHIM_KEY_DOWN;
	case VK_TAB: return BTRC_SHIM_KEY_TAB;
	case VK_BACK: return BTRC_SHIM_KEY_BACKSPACE;
	case VK_DELETE: return BTRC_SHIM_KEY_DELETE;
	case VK_PRIOR: return BTRC_SHIM_KEY_PAGE_UP;
	case VK_NEXT: return BTRC_SHIM_KEY_PAGE_DOWN;
	case VK_F10: return BTRC_SHIM_KEY_F10;
	case VK_APPS: return BTRC_SHIM_KEY_MENU;
	case VK_HOME: return BTRC_SHIM_KEY_HOME;
	case VK_END: return BTRC_SHIM_KEY_END;
	case VK_SHIFT: return MapVirtualKeyW((UINT)((flags >> 16) & 0xff), MAPVK_VSC_TO_VK_EX) == VK_RSHIFT ? BTRC_SHIM_KEY_RSHIFT : BTRC_SHIM_KEY_LSHIFT;
	case VK_MENU: return extended ? BTRC_SHIM_KEY_RALT : BTRC_SHIM_KEY_LALT;
	case 'A': return BTRC_SHIM_KEY_A;
	case 'C': return BTRC_SHIM_KEY_C;
	case 'V': return BTRC_SHIM_KEY_V;
	default: return BTRC_SHIM_KEY_UNKNOWN;
	}
}

/* Letters and brackets as their unshifted character, whatever the modifiers. */
static unsigned int btrcWinScancode(WPARAM virtualKey) {
	if (virtualKey >= '0' && virtualKey <= '9') return (unsigned int)virtualKey;
	if (virtualKey >= 'A' && virtualKey <= 'Z') { return (unsigned int)(virtualKey - 'A' + 'a'); }
	switch (virtualKey) {
	case VK_OEM_MINUS: return '-';
	case VK_OEM_PLUS: return '=';
	case VK_OEM_COMMA: return ',';
	case VK_OEM_PERIOD: return '.';
	case VK_OEM_2: return '/';
	case VK_OEM_5: return '\\';
	case VK_OEM_4: return BTRC_SHIM_SCANCODE_LEFTBRACKET;
	case VK_OEM_6: return BTRC_SHIM_SCANCODE_RIGHTBRACKET;
	case VK_BACK: return BTRC_SHIM_SCANCODE_BACKSPACE;
	case VK_LEFT: return BTRC_SHIM_SCANCODE_LEFT;
	case VK_END: return BTRC_SHIM_SCANCODE_END;
	default: return 0u;
	}
}

void btrcWinPushKey(BtrcShimWindow* window, bool down, WPARAM virtualKey, LPARAM flags) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = down ? BTRC_SHIM_EVENT_KEY_DOWN : BTRC_SHIM_EVENT_KEY_UP;
	event.window = window->id;
	event.key = btrcWinKey(virtualKey, flags);
	event.scancode = btrcWinScancode(virtualKey);
	unsigned int scan = ((unsigned long)flags >> 16) & 0xffu;
	if (scan != 0u) {
		event.physicalSet = BTRC_SHIM_PHYSICAL_AT_SET1;
		event.physicalCode = virtualKey == VK_PAUSE ? 0xe145u : scan | (((unsigned long)flags & (1ul << 24)) ? 0xe000u : 0u);
	}
	event.modifiers = btrcShimModState();
	event.down = down ? 1 : 0;
	event.repeat = down && (flags & (1 << 30)) != 0 ? 1 : 0;
	btrcWinPush(&event, NULL);
}

/* A character a key typed: the text that follows that key. Control
 * characters are keys, not text. */
void btrcWinPushCharacter(BtrcShimWindow* window, WPARAM unit) {
	wchar_t wide[3] = {0, 0, 0};
	if (IS_HIGH_SURROGATE(unit)) { window->surrogate = (wchar_t)unit; return; }
	if (IS_LOW_SURROGATE(unit) && window->surrogate != 0) { wide[0] = window->surrogate; wide[1] = (wchar_t)unit; }
	else { wide[0] = (wchar_t)unit; }
	window->surrogate = 0;
	if (wide[1] == 0 && (wide[0] < 0x20 || wide[0] == 0x7f)) { return; }
	char* text = btrcWinNarrow(wide);
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_TEXT_INPUT;
	event.window = window->id;
	btrcWinPush(&event, text);
	free(text);
}

/* A pointer position in a window's content, in logical points. `source` is
 * the window the message was for: the top-level window or a control. */
void btrcWinPushPointer(BtrcShimWindow* window, HWND source, unsigned int type, LPARAM position, unsigned int button, int clicks) {
	POINT point = {GET_X_LPARAM(position), GET_Y_LPARAM(position)};
	if (source != window->handle) { MapWindowPoints(source, window->handle, &point, 1); }
	double scale = btrcWinScale(window->handle);
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = type;
	event.window = window->id;
	event.x = (float)((double)point.x / scale);
	event.y = (float)((double)point.y / scale);
	event.button = button;
	event.clicks = (unsigned int)clicks;
	event.modifiers = btrcShimModState();
	event.down = type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN ? 1 : 0;
	event.timestampNs = btrcShimTicksNS();
	LPARAM extra = GetMessageExtraInfo();
	if (((unsigned long)extra & 0xFFFFFF00UL) == 0xFF515700UL) { event.pointerDirectTouch = 1u; }
	window->pointerX = event.x;
	window->pointerY = event.y;
	btrcWinPush(&event, NULL);
}

/* A wheel message says where the pointer is, in screen pixels. */
void btrcWinPushWheel(BtrcShimWindow* window, LPARAM position, double deltaX, double deltaY) {
	POINT point = {GET_X_LPARAM(position), GET_Y_LPARAM(position)};
	double scale = btrcWinScale(window->handle);
	ScreenToClient(window->handle, &point);
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_MOUSE_WHEEL;
	event.window = window->id;
	event.x = (float)((double)point.x / scale);
	event.y = (float)((double)point.y / scale);
	event.wheelX = (float)deltaX;
	event.wheelY = (float)deltaY;
	event.modifiers = btrcShimModState();
	btrcWinPush(&event, NULL);
}

/* What a window and each of its controls see of the mouse and keyboard:
 * true when the message is the window's to queue. The caller still gives
 * the message to whoever it was for. */
bool btrcWinObserve(BtrcShimWindow* window, HWND source, UINT message, WPARAM wide, LPARAM value) {
	btrcWinObserveTouch(window, message, wide, value);
	switch (message) {
	case WM_MOUSEMOVE:
		if (!window->tracking) {
			TRACKMOUSEEVENT track = {sizeof track, TME_LEAVE, source, 0};
			window->tracking = TrackMouseEvent(&track) != 0;
			window->tracked = source;
			if (!window->inside) { window->inside = true; btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_MOUSE_ENTER); }
		}
		btrcWinPushPointer(window, source, BTRC_SHIM_EVENT_MOUSE_MOTION, value, 0u, 0);
		return true;
	case WM_MOUSELEAVE: {
		window->tracking = false;
		/* Leaving one of the window's own windows for another is not leaving. */
		POINT cursor;
		HWND under = GetCursorPos(&cursor) ? WindowFromPoint(cursor) : NULL;
		if (under == NULL || (under != window->handle && !IsChild(window->handle, under))) {
			window->inside = false;
			btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_MOUSE_LEAVE);
		}
		return true;
	}
	case WM_LBUTTONDOWN: btrcWinPushPointer(window, source, BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN, value, 1u, 1); return true;
	case WM_LBUTTONDBLCLK: btrcWinPushPointer(window, source, BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN, value, 1u, 2); return true;
	case WM_LBUTTONUP: btrcWinPushPointer(window, source, BTRC_SHIM_EVENT_MOUSE_BUTTON_UP, value, 1u, 1); return true;
	case WM_MBUTTONDOWN: btrcWinPushPointer(window, source, BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN, value, 2u, 1); return true;
	case WM_MBUTTONUP: btrcWinPushPointer(window, source, BTRC_SHIM_EVENT_MOUSE_BUTTON_UP, value, 2u, 1); return true;
	case WM_RBUTTONDOWN: btrcWinPushPointer(window, source, BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN, value, 3u, 1); return true;
	case WM_RBUTTONUP: btrcWinPushPointer(window, source, BTRC_SHIM_EVENT_MOUSE_BUTTON_UP, value, 3u, 1); return true;
	case WM_MOUSEWHEEL: btrcWinPushWheel(window, value, 0.0, (double)GET_WHEEL_DELTA_WPARAM(wide) / (double)WHEEL_DELTA); return true;
	case WM_MOUSEHWHEEL: btrcWinPushWheel(window, value, (double)GET_WHEEL_DELTA_WPARAM(wide) / (double)WHEEL_DELTA, 0.0); return true;
	case WM_KEYDOWN:
	case WM_SYSKEYDOWN: btrcWinPushKey(window, true, wide, value); return true;
	case WM_KEYUP:
	case WM_SYSKEYUP: btrcWinPushKey(window, false, wide, value); return true;
	case WM_CHAR: btrcWinPushCharacter(window, wide); return true;
	default: return false;
	}
}

static void btrcWinResized(BtrcShimWindow* window) {
	RECT client;
	if (!GetClientRect(window->handle, &client)) { return; }
	double scale = btrcWinScale(window->handle);
	int width = (int)((double)(client.right - client.left) / scale + 0.5);
	int height = (int)((double)(client.bottom - client.top) / scale + 0.5);
	if (window->content != NULL) { MoveWindow(window->content, 0, 0, client.right - client.left, client.bottom - client.top, FALSE); }
	if (width <= 0 || height <= 0) { return; }
	window->width = width;
	window->height = height;
	btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_RESIZED);
	btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_PIXEL_SIZE_CHANGED);
	btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_EXPOSED);
}

static LRESULT CALLBACK btrcWinWindowProcedure(HWND handle, UINT message, WPARAM wide, LPARAM value) {
	BtrcShimWindow* window = btrcWinWindowOf(handle);
	if (window == NULL) { return DefWindowProcW(handle, message, wide, value); }
	btrcWinSerial++;
	if (btrcWinMenuMessage(handle, message, wide, value)) return 0;
	if (btrcWinObserve(window, handle, message, wide, value)) {
		if (message == WM_LBUTTONDOWN) { SetFocus(handle); }
		return message == WM_SYSKEYDOWN || message == WM_SYSKEYUP ? DefWindowProcW(handle, message, wide, value) : 0;
	}
	switch (message) {
	case WM_CLOSE:
		btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_CLOSE_REQUESTED);
		return 0;
	case WM_SHOWWINDOW:
		window->shown = wide != 0;
		/* A hidden window has lost the keyboard, whether or not the system
		 * found another window of this thread to say so with. */
		if (wide == 0 && window->active) { window->active = false; btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_FOCUS_LOST); }
		btrcWinPushWindow(window, wide != 0 ? BTRC_SHIM_EVENT_WINDOW_SHOWN : BTRC_SHIM_EVENT_WINDOW_HIDDEN);
		break;
	case WM_ENTERSIZEMOVE:
		window->inSizeMove = true;
		btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_LIVE_RESIZE_START);
		break;
	case WM_EXITSIZEMOVE:
		window->inSizeMove = false;
		btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_LIVE_RESIZE_END);
		break;
	case WM_SIZE:
		if (wide == SIZE_MINIMIZED) {
			if (!window->minimized) { window->minimized = true; btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_MINIMIZED); }
			return 0;
		}
		if (window->minimized) { window->minimized = false; btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_RESTORED); }
		btrcWinResized(window);
		if (window->inSizeMove && !window->programmaticResize && btrcWinLiveResize != NULL && window->width > 0 && window->height > 0) {
			btrcWinLiveResize(window->id, window->width, window->height);
			RedrawWindow(window->handle, NULL, NULL, RDW_UPDATENOW | RDW_ALLCHILDREN);
		}
		return 0;
	case WM_DPICHANGED: {
		const RECT* suggested = (const RECT*)value;
		SetWindowPos(handle, NULL, suggested->left, suggested->top, suggested->right - suggested->left, suggested->bottom - suggested->top, SWP_NOZORDER | SWP_NOACTIVATE);
		window->lastMonitor = MonitorFromWindow(handle, MONITOR_DEFAULTTONEAREST);
		btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_DISPLAY_SCALE_CHANGED);
		btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_SCREEN_CHANGED);
		return 0;
	}
	case WM_DISPLAYCHANGE:
		window->lastMonitor = MonitorFromWindow(handle, MONITOR_DEFAULTTONEAREST);
		btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_SCREEN_CHANGED);
		return 0;
	case WM_WINDOWPOSCHANGED: {
		HMONITOR nowMon = MonitorFromWindow(handle, MONITOR_DEFAULTTONEAREST);
		if (nowMon != NULL && nowMon != window->lastMonitor) {
			window->lastMonitor = nowMon;
			btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_SCREEN_CHANGED);
		}
		break;
	}
	case WM_GETMINMAXINFO: {
		MINMAXINFO* limits = (MINMAXINFO*)value;
		double scale = btrcWinScale(handle);
		RECT frame = {0, 0, (LONG)((double)window->minimumWidth * scale), (LONG)((double)window->minimumHeight * scale)};
		AdjustWindowRectExForDpi(&frame, (DWORD)GetWindowLongPtrW(handle, GWL_STYLE), GetMenu(handle) != NULL, (DWORD)GetWindowLongPtrW(handle, GWL_EXSTYLE), GetDpiForWindow(handle));
		limits->ptMinTrackSize.x = frame.right - frame.left;
		limits->ptMinTrackSize.y = frame.bottom - frame.top;
		return 0;
	}
	case WM_ACTIVATE: {
		bool active = LOWORD(wide) != WA_INACTIVE;
		if (!active) btrcWinTouchReset(window);
		if (active != window->active) {
			window->active = active;
			btrcWinPushWindow(window, active ? BTRC_SHIM_EVENT_WINDOW_FOCUS_GAINED : BTRC_SHIM_EVENT_WINDOW_FOCUS_LOST);
		}
		break;
	}
	case WM_SETCURSOR:
		if (LOWORD(value) == HTCLIENT && ((HWND)wide == handle || IsChild(handle, (HWND)wide))) {
			SetCursor(btrcWinResolveCursor(window));
			return TRUE;
		}
		break;
	case WM_ERASEBKGND:
		/* The content window below the controls covers the whole client area. */
		return 1;
	case WM_PAINT: {
		PAINTSTRUCT paint;
		BeginPaint(handle, &paint);
		EndPaint(handle, &paint);
		btrcWinPushWindow(window, BTRC_SHIM_EVENT_WINDOW_EXPOSED);
		return 0;
	}
	default: {
		LRESULT result = 0;
		if (btrcWinControlMessage(window, handle, message, wide, value, &result)) { return result; }
		break;
	}
	}
	return DefWindowProcW(handle, message, wide, value);
}

/* The content window: where the window's driver surface is. It takes no
 * input; what falls on it falls on the window. */
static LRESULT CALLBACK btrcWinContentProcedure(HWND handle, UINT message, WPARAM wide, LPARAM value) {
	switch (message) {
	case WM_NCHITTEST: return HTTRANSPARENT;
	case WM_ERASEBKGND: {
		RECT client;
		GetClientRect(handle, &client);
		BtrcShimWindow* owner = btrcWinWindowOf(GetParent(handle));
		if (owner != NULL && owner->hasCustomAppearance) {
			HBRUSH brush = CreateSolidBrush(owner->darkAppearance ? RGB(30, 30, 33) : RGB(238, 238, 240));
			if (brush != NULL) { FillRect((HDC)wide, &client, brush); DeleteObject(brush); return 1; }
		}
		FillRect((HDC)wide, &client, btrcWinBackgroundBrush());
		return 1;
	}
	case WM_PAINT: {
		PAINTSTRUCT paint;
		BeginPaint(handle, &paint);
		EndPaint(handle, &paint);
		return 0;
	}
	default: return DefWindowProcW(handle, message, wide, value);
	}
}

HBRUSH btrcWinBackgroundBrush(void) {
	if (btrcWinBackground == NULL) { btrcWinBackground = CreateSolidBrush(btrcWinDark ? RGB(30, 30, 33) : RGB(238, 238, 240)); }
	return btrcWinBackground;
}

bool btrcWinIsDark(void) { return btrcWinDark; }

HINSTANCE btrcWinModule(void) { return btrcWinInstance; }

void* btrcWinContentWindow(BtrcShimWindow* window) { return window->content; }

void* btrcWinContentModule(void) { return btrcWinInstance; }

unsigned long btrcWinCount(void) { return ++btrcWinSerial; }

bool btrcShimInit(void) {
	if (btrcWinThread != 0u) { return btrcWinThread == GetCurrentThreadId(); }
	btrcWinInstance = GetModuleHandleW(NULL);
	/* Per-monitor DPI awareness is process-wide and set once. A process that
	 * already chose another keeps it, and its coordinates would be scaled
	 * wrongly here. */
	if (!SetProcessDpiAwarenessContext(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2) && !AreDpiAwarenessContextsEqual(GetThreadDpiAwarenessContext(), DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)) {
		btrcWinFail("the process already chose a DPI awareness other than per-monitor v2");
		return false;
	}
	/* Themed controls, cue banners and ideal sizes are Common Controls 6,
	 * which a program reaches through a manifest of its own or an
	 * activation context: here the manifest shell32.dll carries as resource
	 * 124. It stays active on this thread for the life of the process, so
	 * each control class resolves to version 6's, which the system loads on
	 * first use. The comctl32 this program imports is the unversioned one,
	 * whose InitCommonControlsEx knows nothing of version 6: it is not called. */
	wchar_t system[MAX_PATH];
	ACTCTXW request;
	ULONG_PTR cookie = 0u;
	memset(&request, 0, sizeof request);
	request.cbSize = sizeof request;
	request.dwFlags = ACTCTX_FLAG_RESOURCE_NAME_VALID | ACTCTX_FLAG_ASSEMBLY_DIRECTORY_VALID;
	request.lpSource = L"shell32.dll";
	request.lpAssemblyDirectory = system;
	request.lpResourceName = MAKEINTRESOURCEW(124);
	HANDLE activation = GetSystemDirectoryW(system, MAX_PATH) > 0u ? CreateActCtxW(&request) : INVALID_HANDLE_VALUE;
	if (activation == INVALID_HANDLE_VALUE || !ActivateActCtx(activation, &cookie)) {
		btrcWinFail("Common Controls 6 cannot be activated");
		return false;
	}
	InitializeCriticalSection(&btrcWinQueue.lock);
	btrcWinQueue.wake = CreateEventW(NULL, FALSE, FALSE, NULL);
	WNDCLASSEXW top;
	memset(&top, 0, sizeof top);
	top.cbSize = sizeof top;
	top.style = CS_DBLCLKS;
	top.lpfnWndProc = btrcWinWindowProcedure;
	top.hInstance = btrcWinInstance;
	top.hCursor = LoadCursorW(NULL, IDC_ARROW);
	top.lpszClassName = L"BtrcShimWindow";
	WNDCLASSEXW content = top;
	content.style = 0;
	content.lpfnWndProc = btrcWinContentProcedure;
	content.lpszClassName = L"BtrcShimContent";
	if (btrcWinQueue.wake == NULL || !RegisterClassExW(&top) || !RegisterClassExW(&content) || !btrcWinRegisterControls()) {
		btrcWinFail("the window classes cannot be registered");
		return false;
	}
	btrcWinSizeMove = RegisterWindowMessageW(L"BtrcShimSizeMove");
	btrcWinTouchInit();
	btrcWinThread = GetCurrentThreadId();
	return true;
}

bool btrcShimIsMainThread(void) { return btrcWinThread == 0u || btrcWinThread == GetCurrentThreadId(); }

unsigned long long btrcShimTicksNS(void) {
	static LARGE_INTEGER frequency;
	LARGE_INTEGER now;
	if (frequency.QuadPart == 0) { QueryPerformanceFrequency(&frequency); }
	QueryPerformanceCounter(&now);
	return (unsigned long long)(now.QuadPart / frequency.QuadPart) * 1000000000ULL + (unsigned long long)(now.QuadPart % frequency.QuadPart) * 1000000000ULL / (unsigned long long)frequency.QuadPart;
}

void btrcShimSetDarkAppearance(bool dark) {
	btrcWinDarkExplicit = true;
	if (dark == btrcWinDark) { return; }
	btrcWinDark = dark;
	if (btrcWinBackground != NULL) { DeleteObject(btrcWinBackground); btrcWinBackground = NULL; }
	for (BtrcShimWindow* window = btrcWinWindows; window != NULL; window = window->next) {
		btrcWinApplyWindowAppearance(window);
	}
}

void btrcShimWindowSetDarkAppearance(BtrcShimWindow* window, bool dark) {
	if (window == NULL) { return; }
	window->hasCustomAppearance = true;
	window->darkAppearance = dark;
	btrcWinDark = dark;
	btrcWinDarkExplicit = true;
	if (btrcWinBackground != NULL) { DeleteObject(btrcWinBackground); btrcWinBackground = NULL; }
	btrcWinApplyWindowAppearance(window);
}

void btrcShimWindowInheritAppearance(BtrcShimWindow* window) {
	if (window == NULL) { return; }
	window->hasCustomAppearance = false;
	window->darkAppearance = false;
	btrcWinDarkExplicit = false;
	btrcWinDark = btrcWinSystemPrefersDark();
	if (btrcWinBackground != NULL) { DeleteObject(btrcWinBackground); btrcWinBackground = NULL; }
	btrcWinApplyWindowAppearance(window);
}

static void btrcWinFrame(HWND handle, DWORD style, int width, int height, int* frameWidth, int* frameHeight) {
	UINT dpi = handle != NULL ? GetDpiForWindow(handle) : GetDpiForSystem();
	double scale = dpi == 0u ? 1.0 : (double)dpi / 96.0;
	RECT frame = {0, 0, (LONG)((double)width * scale + 0.5), (LONG)((double)height * scale + 0.5)};
	AdjustWindowRectExForDpi(&frame, style, handle && GetMenu(handle), 0u, dpi == 0u ? 96u : dpi);
	*frameWidth = frame.right - frame.left;
	*frameHeight = frame.bottom - frame.top;
}

BtrcShimWindow* btrcShimWindowCreate(const char* title, int width, int height) {
	BtrcShimWindow* window = calloc(1, sizeof *window);
	wchar_t* name = btrcWinWide(title);
	if (window == NULL || name == NULL) { free(window); free(name); btrcWinFail("out of memory"); return NULL; }
	window->id = btrcWinNextId++;
	window->width = width;
	window->height = height;
	window->minimumWidth = 1;
	window->minimumHeight = 1;
	int frameWidth = 0;
	int frameHeight = 0;
	btrcWinFrame(NULL, WS_OVERLAPPEDWINDOW, width, height, &frameWidth, &frameHeight);
	/* The window must be findable from its own creation messages. */
	window->next = btrcWinWindows;
	btrcWinWindows = window;
	window->handle = CreateWindowExW(0u, L"BtrcShimWindow", name, WS_OVERLAPPEDWINDOW | WS_CLIPCHILDREN, CW_USEDEFAULT, CW_USEDEFAULT, frameWidth, frameHeight, NULL, NULL, btrcWinInstance, NULL);
	free(name);
	if (window->handle == NULL) {
		btrcWinWindows = window->next;
		free(window);
		btrcWinFail("the window cannot be created");
		return NULL;
	}
	/* The window proc only knew the window by its handle once Create returned. */
	RECT client;
	GetClientRect(window->handle, &client);
	window->content = CreateWindowExW(0u, L"BtrcShimContent", L"", WS_CHILD | WS_VISIBLE | WS_CLIPSIBLINGS, 0, 0, client.right, client.bottom, window->handle, NULL, btrcWinInstance, NULL);
	if (btrcWinDark) { BOOL value = TRUE; DwmSetWindowAttribute(window->handle, 20u, &value, sizeof value); }
	/* A second size on a monitor with another scale than the system's. */
	btrcWinFrame(window->handle, WS_OVERLAPPEDWINDOW, width, height, &frameWidth, &frameHeight);
	SetWindowPos(window->handle, NULL, 0, 0, frameWidth, frameHeight, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
	window->width = width;
	window->height = height;
	btrcWinTouchAttach(window);
	if (!btrcWinMenuAttach(window->handle)) {
		btrcShimWindowDestroy(window); btrcWinFail("Cannot attach the window menu"); return NULL;
	}
	btrcWinQueueDiscardWindow(window->id);
	return window;
}

/* A window's own creation queues sizes for a window nothing has yet. */
void btrcWinQueueDiscardWindow(unsigned int id) {
	EnterCriticalSection(&btrcWinQueue.lock);
	unsigned int kept = 0u;
	for (unsigned int index = 0; index < btrcWinQueue.count; index++) {
		unsigned int from = (btrcWinQueue.head + index) % BTRC_WIN_QUEUE;
		if (btrcWinQueue.events[from].window == id && btrcWinQueue.events[from].type != BTRC_SHIM_EVENT_USER) { free(btrcWinQueue.texts[from]); btrcWinQueue.texts[from] = NULL; continue; }
		unsigned int to = (btrcWinQueue.head + kept) % BTRC_WIN_QUEUE;
		if (to != from) { btrcWinQueue.events[to] = btrcWinQueue.events[from]; btrcWinQueue.texts[to] = btrcWinQueue.texts[from]; btrcWinQueue.texts[from] = NULL; }
		kept++;
	}
	btrcWinQueue.count = kept;
	LeaveCriticalSection(&btrcWinQueue.lock);
}

void btrcShimWindowDestroy(BtrcShimWindow* window) {
	if (window == NULL) { return; }
	btrcShimWindowSetDisplayFrameActive(window, false);
	/* Controls still in the window leave it first: none keeps a pointer to it. */
	btrcShimWindowBeginPlacement(window);
	btrcShimWindowEndPlacement(window);
	for (BtrcShimWindow** link = &btrcWinWindows; *link != NULL; link = &(*link)->next) {
		if (*link == window) { *link = window->next; break; }
	}
	if (window->sheetParent != NULL) {
		if (window->sheetParent->handle != NULL && IsWindow(window->sheetParent->handle)) {
			EnableWindow(window->sheetParent->handle, TRUE);
			SetForegroundWindow(window->sheetParent->handle);
		}
		window->sheetParent = NULL;
	}
	for (BtrcShimWindow* other = btrcWinWindows; other != NULL; other = other->next) {
		if (other->sheetParent == window) { other->sheetParent = NULL; }
	}
	HWND handle = window->handle;
	btrcWinTouchReset(window);
	btrcWinMenuDetach(handle);
	window->handle = NULL;
	DestroyWindow(handle);
	if (window->customCursor != NULL) { DestroyIcon((HICON)window->customCursor); window->customCursor = NULL; }
	free(window->holes);
	free(window);
}

unsigned int btrcShimWindowId(BtrcShimWindow* window) { return window->id; }

bool btrcShimWindowShow(BtrcShimWindow* window) {
	ShowWindow(window->handle, window->minimized ? SW_RESTORE : SW_SHOW);
	SetForegroundWindow(window->handle);
	UpdateWindow(window->handle);
	return true;
}

bool btrcShimWindowPresentSheet(BtrcShimWindow* window, BtrcShimWindow* parent) {
	if (window == NULL || parent == NULL || window == parent || window->handle == NULL || parent->handle == NULL) { return false; }
	if (window->sheetParent != NULL && window->sheetParent != parent && window->sheetParent->handle != NULL && IsWindow(window->sheetParent->handle)) {
		EnableWindow(window->sheetParent->handle, TRUE);
	}
	window->sheetParent = parent;
	SetWindowLongPtrW(window->handle, GWLP_HWNDPARENT, (LONG_PTR)parent->handle);
	RECT pr, wr;
	if (GetWindowRect(parent->handle, &pr) && GetWindowRect(window->handle, &wr)) {
		int w = wr.right - wr.left;
		int h = wr.bottom - wr.top;
		int x = pr.left + ((pr.right - pr.left) - w) / 2;
		int y = pr.top + ((pr.bottom - pr.top) - h) / 2;
		SetWindowPos(window->handle, NULL, x, y, 0, 0, SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE);
	}
	EnableWindow(parent->handle, FALSE);
	return btrcShimWindowShow(window);
}

bool btrcShimWindowHide(BtrcShimWindow* window) {
	if (window->sheetParent != NULL) {
		if (window->sheetParent->handle != NULL && IsWindow(window->sheetParent->handle)) {
			EnableWindow(window->sheetParent->handle, TRUE);
			SetForegroundWindow(window->sheetParent->handle);
		}
		SetWindowLongPtrW(window->handle, GWLP_HWNDPARENT, 0);
		window->sheetParent = NULL;
	}
	ShowWindow(window->handle, SW_HIDE);
	return true;
}

bool btrcShimWindowIsHidden(BtrcShimWindow* window) { return !IsWindowVisible(window->handle); }

bool btrcShimWindowIsMinimized(BtrcShimWindow* window) { return IsIconic(window->handle) != 0; }

void btrcShimWindowSetTitle(BtrcShimWindow* window, const char* title) {
	wchar_t* name = btrcWinWide(title);
	if (name != NULL) { SetWindowTextW(window->handle, name); free(name); }
}

void btrcShimWindowSetSize(BtrcShimWindow* window, int width, int height) {
	int frameWidth = 0;
	int frameHeight = 0;
	btrcWinFrame(window->handle, (DWORD)GetWindowLongPtrW(window->handle, GWL_STYLE), width, height, &frameWidth, &frameHeight);
	window->width = width;
	window->height = height;
	window->programmaticResize = true;
	SetWindowPos(window->handle, NULL, 0, 0, frameWidth, frameHeight, SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE);
	window->programmaticResize = false;
}

void btrcShimWindowSetMinimumSize(BtrcShimWindow* window, int width, int height) {
	window->minimumWidth = width;
	window->minimumHeight = height;
	if (window->width < width || window->height < height) { btrcShimWindowSetSize(window, window->width < width ? width : window->width, window->height < height ? height : window->height); }
}

int btrcShimWindowWidth(BtrcShimWindow* window) { return window->width; }

int btrcShimWindowHeight(BtrcShimWindow* window) { return window->height; }

int btrcShimWindowPixelWidth(BtrcShimWindow* window) {
	RECT client;
	return GetClientRect(window->handle, &client) ? client.right - client.left : 0;
}

int btrcShimWindowPixelHeight(BtrcShimWindow* window) {
	RECT client;
	return GetClientRect(window->handle, &client) ? client.bottom - client.top : 0;
}

double btrcShimWindowPixelDensity(BtrcShimWindow* window) { return btrcWinScale(window->handle); }

int btrcShimWindowRefreshRateMillihertz(BtrcShimWindow* window) {
	if (window == NULL || window->handle == NULL) { return 0; }
	HMONITOR mon = MonitorFromWindow(window->handle, MONITOR_DEFAULTTONEAREST);
	if (mon == NULL) { return 60000; }
	MONITORINFOEXW info;
	memset(&info, 0, sizeof(info));
	info.cbSize = sizeof(info);
	if (GetMonitorInfoW(mon, (MONITORINFO*)&info)) {
		DEVMODEW mode;
		memset(&mode, 0, sizeof(mode));
		mode.dmSize = sizeof(mode);
		if (EnumDisplaySettingsW(info.szDevice, ENUM_CURRENT_SETTINGS, &mode) && mode.dmDisplayFrequency > 1) {
			return (int)mode.dmDisplayFrequency * 1000;
		}
	}
	return 60000;
}

long long btrcShimWindowDisplayId(BtrcShimWindow* window) {
	if (window == NULL || window->handle == NULL) { return 0; }
	HMONITOR mon = MonitorFromWindow(window->handle, MONITOR_DEFAULTTONEAREST);
	return (long long)(intptr_t)mon;
}

void btrcShimWindowSafeAreaInsets(BtrcShimWindow* window, double* top, double* bottom, double* left, double* right) {
	(void)window;
	if (top != NULL) { *top = 0.0; }
	if (bottom != NULL) { *bottom = 0.0; }
	if (left != NULL) { *left = 0.0; }
	if (right != NULL) { *right = 0.0; }
}

int btrcShimInputModality(void) {
#ifdef SM_DIGITIZER
	int digitizer = GetSystemMetrics(SM_DIGITIZER);
	bool hasTouch = (digitizer & (0x01 | 0x02)) != 0 && (digitizer & 0x80) != 0;
#else
	bool hasTouch = false;
#endif
	bool hasPointer = GetSystemMetrics(SM_MOUSEPRESENT) != 0;
	if (hasTouch && hasPointer) { return 2; }
	if (hasTouch) { return 1; }
	return 0;
}

static DWORD WINAPI btrcWinDisplayThread(LPVOID param) {
	BtrcShimWindow* window = (BtrcShimWindow*)param;
	if (window == NULL) { return 0u; }
	for (;;) {
		if (WaitForSingleObject(window->displayStopEvent, 0u) != WAIT_TIMEOUT) { break; }
		HRESULT hr = DwmFlush();
		if (FAILED(hr)) {
			int mhz = btrcShimWindowRefreshRateMillihertz(window);
			DWORD waitMs = mhz > 0 ? (DWORD)(1000000 / mhz) : 16u;
			if (waitMs < 4u) { waitMs = 4u; }
			if (waitMs > 100u) { waitMs = 100u; }
			if (WaitForSingleObject(window->displayStopEvent, waitMs) != WAIT_TIMEOUT) { break; }
		} else if (WaitForSingleObject(window->displayStopEvent, 0u) != WAIT_TIMEOUT) {
			break;
		}
		unsigned long long nowNs = btrcShimTicksNS();
		int mhz = btrcShimWindowRefreshRateMillihertz(window);
		if (mhz <= 0) { mhz = 60000; }
		unsigned long long periodNs = 1000000000000ULL / (unsigned long long)mhz;
		double scale = window->handle != NULL ? btrcWinScale(window->handle) : 1.0;
		window->displayFrameSeq += 1ULL;
		BtrcShimEvent ev;
		memset(&ev, 0, sizeof ev);
		ev.type = BTRC_SHIM_EVENT_DISPLAY_FRAME;
		ev.window = window->id;
		ev.frameTimestampNs = nowNs;
		ev.frameTargetTimestampNs = nowNs + periodNs;
		ev.frameRefreshRateMillihertz = mhz;
		ev.frameDisplayScale = scale;
		ev.frameSequence = window->displayFrameSeq;
		(void)btrcWinPush(&ev, NULL);
		(void)btrcShimPushWake();
	}
	return 0u;
}

void btrcShimWindowSetDisplayFrameActive(BtrcShimWindow* window, bool active) {
	if (window == NULL) { return; }
	if (active) {
		if (window->displayFrameActive && window->displayThread != NULL) { return; }
		if (window->displayStopEvent == NULL) {
			window->displayStopEvent = CreateEventW(NULL, TRUE, FALSE, NULL);
			if (window->displayStopEvent == NULL) { return; }
		} else {
			ResetEvent(window->displayStopEvent);
		}
		window->displayFrameActive = true;
		window->displayThread = CreateThread(NULL, 0u, btrcWinDisplayThread, window, 0u, NULL);
		if (window->displayThread == NULL) {
			window->displayFrameActive = false;
			CloseHandle(window->displayStopEvent);
			window->displayStopEvent = NULL;
		}
	} else {
		window->displayFrameActive = false;
		if (window->displayStopEvent != NULL) {
			SetEvent(window->displayStopEvent);
		}
		if (window->displayThread != NULL) {
			WaitForSingleObject(window->displayThread, 5000u);
			CloseHandle(window->displayThread);
			window->displayThread = NULL;
		}
		if (window->displayStopEvent != NULL) {
			CloseHandle(window->displayStopEvent);
			window->displayStopEvent = NULL;
		}
	}
}

void btrcShimWindowSetCursor(BtrcShimWindow* window, int cursor) {
	if (window == NULL) { return; }
	if (window->customCursor != NULL) {
		DestroyIcon((HICON)window->customCursor);
		window->customCursor = NULL;
	}
	window->cursor = cursor;
	btrcWinApplyCursorNow(window);
}

bool btrcShimWindowSetPixelCursor(BtrcShimWindow* window, const unsigned char* rgba, int width, int height, int hotX, int hotY) {
	if (window == NULL) { return false; }
	if (window->customCursor != NULL) {
		DestroyIcon((HICON)window->customCursor);
		window->customCursor = NULL;
	}
	if (rgba == NULL || width <= 0 || height <= 0) {
		btrcWinApplyCursorNow(window);
		return true;
	}
	if (width > 256 || height > 256) { return false; }
	BITMAPV5HEADER bi;
	memset(&bi, 0, sizeof(bi));
	bi.bV5Size = sizeof(bi);
	bi.bV5Width = width;
	bi.bV5Height = -height;
	bi.bV5Planes = 1;
	bi.bV5BitCount = 32;
	bi.bV5Compression = BI_BITFIELDS;
	bi.bV5RedMask = 0x00FF0000u;
	bi.bV5GreenMask = 0x0000FF00u;
	bi.bV5BlueMask = 0x000000FFu;
	bi.bV5AlphaMask = 0xFF000000u;
	void* bits = NULL;
	HDC dc = GetDC(NULL);
	HBITMAP colorBmp = CreateDIBSection(dc, (BITMAPINFO*)&bi, DIB_RGB_COLORS, &bits, NULL, 0);
	ReleaseDC(NULL, dc);
	if (colorBmp == NULL || bits == NULL) {
		if (colorBmp != NULL) { DeleteObject(colorBmp); }
		return false;
	}
	unsigned char* dst = (unsigned char*)bits;
	size_t pixels = (size_t)width * (size_t)height;
	for (size_t i = 0; i < pixels; i++) {
		dst[i * 4u + 0u] = rgba[i * 4u + 2u];
		dst[i * 4u + 1u] = rgba[i * 4u + 1u];
		dst[i * 4u + 2u] = rgba[i * 4u + 0u];
		dst[i * 4u + 3u] = rgba[i * 4u + 3u];
	}
	HBITMAP maskBmp = CreateBitmap(width, height, 1, 1, NULL);
	ICONINFO ii;
	memset(&ii, 0, sizeof(ii));
	ii.fIcon = FALSE;
	ii.xHotspot = (DWORD)(hotX < 0 ? 0 : (hotX >= width ? width - 1 : hotX));
	ii.yHotspot = (DWORD)(hotY < 0 ? 0 : (hotY >= height ? height - 1 : hotY));
	ii.hbmMask = maskBmp;
	ii.hbmColor = colorBmp;
	HICON icon = CreateIconIndirect(&ii);
	DeleteObject(colorBmp);
	if (maskBmp != NULL) { DeleteObject(maskBmp); }
	if (icon == NULL) { return false; }
	window->customCursor = (HCURSOR)icon;
	btrcWinApplyCursorNow(window);
	return true;
}

typedef HRESULT (WINAPI *BtrcTaskDialogIndirectFn)(const TASKDIALOGCONFIG* pTaskConfig, int* pnButton, int* pnRadioButton, BOOL* pfVerificationFlagChecked);

int btrcShimWindowConfirm(BtrcShimWindow* window, const char* title, const char* message, const char* packedButtons, int count) {
	if (count <= 0 || packedButtons == NULL) {
		btrcShimWindowShowMessage(window, title, message);
		return 0;
	}
	wchar_t* heading = btrcWinWide(title ? title : "");
	wchar_t* body = btrcWinWide(message ? message : "");
	wchar_t** labels = (wchar_t**)calloc((size_t)count, sizeof(wchar_t*));
	TASKDIALOG_BUTTON* btns = (TASKDIALOG_BUTTON*)calloc((size_t)count, sizeof(TASKDIALOG_BUTTON));
	int parsed = 0;
	if (labels != NULL && btns != NULL) {
		const char* p = packedButtons;
		while (parsed < count) {
			const char* sep = strchr(p, 0x1f);
			size_t len = sep ? (size_t)(sep - p) : strlen(p);
			char* chunk = (char*)malloc(len + 1u);
			if (chunk != NULL) {
				memcpy(chunk, p, len);
				chunk[len] = '\0';
				labels[parsed] = btrcWinWide(chunk);
				free(chunk);
			}
			btns[parsed].nButtonID = 1000 + parsed;
			btns[parsed].pszButtonText = labels[parsed] != NULL ? labels[parsed] : L"OK";
			parsed++;
			if (sep == NULL) { break; }
			p = sep + 1;
		}
	}
	int chosen = -1;
	HMODULE comctl = LoadLibraryW(L"comctl32.dll");
	BtrcTaskDialogIndirectFn tdIndirect = comctl ? (BtrcTaskDialogIndirectFn)(void*)GetProcAddress(comctl, "TaskDialogIndirect") : NULL;
	if (tdIndirect != NULL && parsed > 0) {
		TASKDIALOGCONFIG cfg;
		memset(&cfg, 0, sizeof(cfg));
		cfg.cbSize = sizeof(cfg);
		cfg.hwndParent = window ? window->handle : NULL;
		cfg.dwFlags = TDF_ALLOW_DIALOG_CANCELLATION;
		cfg.pszWindowTitle = heading ? heading : L"";
		cfg.pszContent = body ? body : L"";
		cfg.cButtons = (UINT)parsed;
		cfg.pButtons = btns;
		cfg.nDefaultButton = 1000;
		int pressed = 0;
		if (SUCCEEDED(tdIndirect(&cfg, &pressed, NULL, NULL)) && pressed >= 1000 && pressed < 1000 + parsed) {
			chosen = pressed - 1000;
		}
	} else {
		UINT flags = (parsed >= 3 ? MB_YESNOCANCEL : (parsed == 2 ? MB_OKCANCEL : MB_OK)) | MB_ICONQUESTION;
		int res = MessageBoxW(window ? window->handle : NULL, body ? body : L"", heading ? heading : L"", flags);
		if (res == IDOK || res == IDYES) { chosen = 0; }
		else if (res == IDNO || (parsed == 2 && res == IDCANCEL)) { chosen = 1; }
		else if (parsed >= 3 && res == IDCANCEL) { chosen = 2; }
	}
	if (comctl != NULL) { FreeLibrary(comctl); }
	if (labels != NULL) {
		for (int i = 0; i < parsed; i++) { free(labels[i]); }
		free(labels);
	}
	free(btns);
	free(heading);
	free(body);
	return chosen;
}

typedef struct BtrcWinPromptState {
	const wchar_t* title;
	const wchar_t* message;
	const wchar_t* defaultValue;
	const wchar_t* placeholder;
	const wchar_t* confirmLabel;
	const wchar_t* cancelLabel;
	char* result;
} BtrcWinPromptState;

enum { BTRC_WIN_PROMPT_LABEL = 2001, BTRC_WIN_PROMPT_EDIT = 2002 };

static INT_PTR CALLBACK btrcWinPromptProc(HWND dlg, UINT msg, WPARAM wp, LPARAM lp) {
	BtrcWinPromptState* st = (BtrcWinPromptState*)(LONG_PTR)GetWindowLongPtrW(dlg, DWLP_USER);
	switch (msg) {
	case WM_INITDIALOG: {
		st = (BtrcWinPromptState*)lp;
		SetWindowLongPtrW(dlg, DWLP_USER, (LONG_PTR)st);
		if (st != NULL) {
			SetWindowTextW(dlg, st->title ? st->title : L"");
			SetDlgItemTextW(dlg, BTRC_WIN_PROMPT_LABEL, st->message ? st->message : L"");
			HWND edit = GetDlgItem(dlg, BTRC_WIN_PROMPT_EDIT);
			if (edit != NULL) {
				SetWindowTextW(edit, st->defaultValue ? st->defaultValue : L"");
				if (st->placeholder != NULL && st->placeholder[0] != L'\0') {
					SendMessageW(edit, EM_SETCUEBANNER, (WPARAM)TRUE, (LPARAM)st->placeholder);
				}
				SendMessageW(edit, EM_SETSEL, 0, -1);
				SetFocus(edit);
			}
			SetDlgItemTextW(dlg, IDOK, (st->confirmLabel && st->confirmLabel[0] != L'\0') ? st->confirmLabel : L"OK");
			SetDlgItemTextW(dlg, IDCANCEL, (st->cancelLabel && st->cancelLabel[0] != L'\0') ? st->cancelLabel : L"Cancel");
		}
		return FALSE;
	}
	case WM_COMMAND: {
		WORD cid = LOWORD(wp);
		if (cid == IDOK) {
			if (st != NULL) {
				HWND edit = GetDlgItem(dlg, BTRC_WIN_PROMPT_EDIT);
				int len = edit != NULL ? GetWindowTextLengthW(edit) : 0;
				wchar_t* wbuf = (wchar_t*)calloc((size_t)(len + 1), sizeof(wchar_t));
				if (wbuf != NULL) {
					if (edit != NULL && len > 0) { GetWindowTextW(edit, wbuf, len + 1); }
					st->result = btrcWinNarrow(wbuf);
					free(wbuf);
				}
			}
			EndDialog(dlg, IDOK);
			return TRUE;
		}
		if (cid == IDCANCEL) {
			EndDialog(dlg, IDCANCEL);
			return TRUE;
		}
		break;
	}
	case WM_CLOSE:
		EndDialog(dlg, IDCANCEL);
		return TRUE;
	default:
		break;
	}
	return FALSE;
}

static size_t btrcWinAlign4(size_t offset) { return (offset + 3u) & ~(size_t)3u; }

static void btrcWinEmitWord(unsigned char* buf, size_t* off, WORD v) {
	memcpy(buf + *off, &v, sizeof(v));
	*off += sizeof(v);
}

static void btrcWinEmitItem(unsigned char* buf, size_t* off, DWORD style, short x, short y, short cx, short cy, WORD id, WORD classAtom) {
	*off = btrcWinAlign4(*off);
	DLGITEMTEMPLATE item;
	memset(&item, 0, sizeof(item));
	item.style = style | WS_CHILD | WS_VISIBLE;
	item.x = x;
	item.y = y;
	item.cx = cx;
	item.cy = cy;
	item.id = id;
	memcpy(buf + *off, &item, sizeof(item));
	*off += sizeof(item);
	btrcWinEmitWord(buf, off, 0xFFFFu);
	btrcWinEmitWord(buf, off, classAtom);
	btrcWinEmitWord(buf, off, 0u);
	btrcWinEmitWord(buf, off, 0u);
}

char* btrcShimWindowPrompt(BtrcShimWindow* window, const char* title, const char* message, const char* defaultValue, const char* placeholder, const char* confirmLabel, const char* cancelLabel) {
	unsigned char storage[512];
	memset(storage, 0, sizeof(storage));
	size_t off = 0u;
	DLGTEMPLATE header;
	memset(&header, 0, sizeof(header));
	header.style = DS_MODALFRAME | DS_CENTER | WS_POPUP | WS_CAPTION | WS_SYSMENU;
	header.cdit = 4;
	header.cx = 220;
	header.cy = 88;
	memcpy(storage + off, &header, sizeof(header));
	off += sizeof(header);
	btrcWinEmitWord(storage, &off, 0u);
	btrcWinEmitWord(storage, &off, 0u);
	btrcWinEmitWord(storage, &off, 0u);
	/* 0x0082 = STATIC, 0x0081 = EDIT, 0x0080 = BUTTON. */
	btrcWinEmitItem(storage, &off, SS_LEFT, 10, 10, 200, 22, BTRC_WIN_PROMPT_LABEL, 0x0082u);
	btrcWinEmitItem(storage, &off, WS_BORDER | WS_TABSTOP | ES_AUTOHSCROLL, 10, 36, 200, 14, BTRC_WIN_PROMPT_EDIT, 0x0081u);
	btrcWinEmitItem(storage, &off, WS_TABSTOP | BS_DEFPUSHBUTTON, 104, 62, 50, 16, IDOK, 0x0080u);
	btrcWinEmitItem(storage, &off, WS_TABSTOP | BS_PUSHBUTTON, 160, 62, 50, 16, IDCANCEL, 0x0080u);

	BtrcWinPromptState state;
	memset(&state, 0, sizeof(state));
	wchar_t* wTitle = btrcWinWide(title ? title : "");
	wchar_t* wMsg = btrcWinWide(message ? message : "");
	wchar_t* wDef = btrcWinWide(defaultValue ? defaultValue : "");
	wchar_t* wPh = btrcWinWide(placeholder ? placeholder : "");
	wchar_t* wOk = btrcWinWide((confirmLabel && confirmLabel[0] != '\0') ? confirmLabel : "OK");
	wchar_t* wCancel = btrcWinWide((cancelLabel && cancelLabel[0] != '\0') ? cancelLabel : "Cancel");
	state.title = wTitle;
	state.message = wMsg;
	state.defaultValue = wDef;
	state.placeholder = wPh;
	state.confirmLabel = wOk;
	state.cancelLabel = wCancel;
	INT_PTR res = DialogBoxIndirectParamW(btrcWinModule(), (LPCDLGTEMPLATEW)(const void*)storage, window ? window->handle : NULL, btrcWinPromptProc, (LPARAM)&state);
	free(wTitle);
	free(wMsg);
	free(wDef);
	free(wPh);
	free(wOk);
	free(wCancel);
	if (res != IDOK) {
		free(state.result);
		return NULL;
	}
	return state.result;
}

void btrcShimWindowSetExtendedDynamicRange(BtrcShimWindow* window, bool enabled) {
	if (window != NULL) { window->edrEnabled = enabled; }
}

double btrcShimWindowCurrentEdrHeadroom(BtrcShimWindow* window) {
	if (window == NULL || window->handle == NULL || (!window->edrEnabled && !window->extendedSpace)) { return 1.0; }
	return btrcWinQueryMonitorEdrHeadroom(MonitorFromWindow(window->handle, MONITOR_DEFAULTTONEAREST));
}

/* The Vulkan swapchain carries its color space to the desktop compositor.
 * What is kept here is whether frames carry values above SDR white, which
 * decides the headroom the window reports. */
void btrcShimWindowSetColorSpace(BtrcShimWindow* window, int colorSpace) {
	if (window != NULL) { window->extendedSpace = colorSpace == 3; }
}

double btrcShimWindowPotentialEdrHeadroom(BtrcShimWindow* window) {
	if (window == NULL || window->handle == NULL) { return 1.0; }
	return btrcWinQueryMonitorEdrHeadroom(MonitorFromWindow(window->handle, MONITOR_DEFAULTTONEAREST));
}

void btrcShimWindowShowMessage(BtrcShimWindow* window, const char* title, const char* message) {
	wchar_t* heading = btrcWinWide(title);
	wchar_t* body = btrcWinWide(message);
	if (heading != NULL && body != NULL) { MessageBoxW(window->handle, body, heading, MB_OK | MB_ICONINFORMATION); }
	free(heading);
	free(body);
}

/* Frames are presented on the content window's surface, never as pictures. */
bool btrcShimWindowSupportsSoftware(BtrcShimWindow* window) { (void)window; return false; }

bool btrcShimWindowShowsPictures(BtrcShimWindow* window) { (void)window; return false; }

void btrcShimWindowShowPicture(BtrcShimWindow* window, const unsigned char* pixels, int pixelWidth, int pixelHeight) {
	(void)window;
	(void)pixels;
	(void)pixelWidth;
	(void)pixelHeight;
}

/* Text a key types always arrives as TEXT_INPUT. Composition by an input
 * method is not reported: the provider's own editor is not used here. */
void btrcShimWindowStartTextInput(BtrcShimWindow* window) { window->textInput = true; }

void btrcShimWindowStopTextInput(BtrcShimWindow* window) { window->textInput = false; }

bool btrcShimWindowTextInputActive(BtrcShimWindow* window) { return window->textInput; }

void btrcShimWindowClearComposition(BtrcShimWindow* window) { (void)window; }

void btrcShimWindowSetTextInputArea(BtrcShimWindow* window, int x, int y, int width, int height) {
	(void)window;
	(void)x;
	(void)y;
	(void)width;
	(void)height;
}

static bool btrcWinOpenClipboardWithRetry(HWND owner) {
	for (int attempt = 0; attempt < 5; attempt++) {
		if (OpenClipboard(owner)) { return true; }
		Sleep(2u);
	}
	return owner != NULL && OpenClipboard(NULL) != 0;
}

bool btrcShimSetClipboardText(const char* text) {
	if (text == NULL) { return false; }
	wchar_t* wide = btrcWinWide(text);
	BtrcShimWindow* first = btrcWinFirstWindow();
	HWND owner = first != NULL ? first->handle : NULL;
	if (wide == NULL || !btrcWinOpenClipboardWithRetry(owner)) { free(wide); return false; }
	size_t bytes = (wcslen(wide) + 1u) * sizeof *wide;
	HGLOBAL memory = GlobalAlloc(GMEM_MOVEABLE, bytes);
	bool set = false;
	if (memory != NULL) {
		void* target = GlobalLock(memory);
		if (target != NULL) {
			memcpy(target, wide, bytes);
			GlobalUnlock(memory);
			if (EmptyClipboard()) {
				set = SetClipboardData(CF_UNICODETEXT, memory) != NULL;
			}
		}
		if (!set) { GlobalFree(memory); }
	}
	CloseClipboard();
	free(wide);
	return set;
}

bool btrcShimHasClipboardText(void) { return IsClipboardFormatAvailable(CF_UNICODETEXT) != 0; }

char* btrcShimGetClipboardText(void) {
	char* text = NULL;
	BtrcShimWindow* first = btrcWinFirstWindow();
	HWND owner = first != NULL ? first->handle : NULL;
	if (!btrcWinOpenClipboardWithRetry(owner)) { return NULL; }
	HANDLE memory = GetClipboardData(CF_UNICODETEXT);
	if (memory != NULL) {
		const wchar_t* wide = GlobalLock(memory);
		if (wide != NULL) { text = btrcWinNarrow(wide); GlobalUnlock(memory); }
	}
	CloseClipboard();
	return text;
}

void btrcShimFree(char* text) { free(text); }

/* GDI draws the line in white on black; what it drew is the coverage. */
unsigned char* btrcShimRasterizeText(const char* text, double pixelSize, bool bold, int lineHeight, int* width, int* height) {
	if (text == NULL || width == NULL || height == NULL || pixelSize <= 0.0) { btrcWinFail("invalid text run"); return NULL; }
	wchar_t* wide = btrcWinWide(text);
	HDC screen = GetDC(NULL);
	HDC drawing = CreateCompatibleDC(screen);
	HFONT font = CreateFontW(-(int)(pixelSize + 0.5), 0, 0, 0, bold ? FW_BOLD : FW_NORMAL, FALSE, FALSE, FALSE, DEFAULT_CHARSET, OUT_DEFAULT_PRECIS, CLIP_DEFAULT_PRECIS, ANTIALIASED_QUALITY, DEFAULT_PITCH | FF_DONTCARE, L"Segoe UI");
	unsigned char* pixels = NULL;
	if (wide != NULL && drawing != NULL && font != NULL) {
		HGDIOBJ previousFont = SelectObject(drawing, font);
		SIZE extent = {0, 0};
		int length = (int)wcslen(wide);
		GetTextExtentPoint32W(drawing, wide, length, &extent);
		int drawnWidth = extent.cx > 0 ? extent.cx : 1;
		int drawnHeight = extent.cy > lineHeight ? extent.cy : lineHeight;
		if (drawnWidth <= 4096 && drawnHeight <= 4096) {
			BITMAPINFO info;
			memset(&info, 0, sizeof info);
			info.bmiHeader.biSize = sizeof info.bmiHeader;
			info.bmiHeader.biWidth = drawnWidth;
			info.bmiHeader.biHeight = -drawnHeight;
			info.bmiHeader.biPlanes = 1;
			info.bmiHeader.biBitCount = 32;
			info.bmiHeader.biCompression = BI_RGB;
			void* bits = NULL;
			HBITMAP bitmap = CreateDIBSection(drawing, &info, DIB_RGB_COLORS, &bits, NULL, 0u);
			if (bitmap != NULL && bits != NULL) {
				HGDIOBJ previousBitmap = SelectObject(drawing, bitmap);
				memset(bits, 0, (size_t)drawnWidth * (size_t)drawnHeight * 4u);
				SetBkMode(drawing, TRANSPARENT);
				SetTextColor(drawing, RGB(255, 255, 255));
				TextOutW(drawing, 0, (drawnHeight - extent.cy) / 2, wide, length);
				GdiFlush();
				pixels = malloc((size_t)drawnWidth * (size_t)drawnHeight * 4u);
				if (pixels != NULL) {
					const unsigned char* drawn = bits;
					for (size_t index = 0; index < (size_t)drawnWidth * (size_t)drawnHeight; index++) {
						pixels[index * 4u] = 255u;
						pixels[index * 4u + 1u] = 255u;
						pixels[index * 4u + 2u] = 255u;
						pixels[index * 4u + 3u] = drawn[index * 4u + 1u];
					}
					*width = drawnWidth;
					*height = drawnHeight;
				}
				SelectObject(drawing, previousBitmap);
			}
			if (bitmap != NULL) { DeleteObject(bitmap); }
		}
		SelectObject(drawing, previousFont);
	}
	if (font != NULL) { DeleteObject(font); }
	if (drawing != NULL) { DeleteDC(drawing); }
	ReleaseDC(NULL, screen);
	free(wide);
	if (pixels == NULL) { btrcWinFail("the text run cannot be drawn"); }
	return pixels;
}

void btrcShimFreePixels(unsigned char* pixels) { free(pixels); }

static bool btrcWinPumpOne(void) {
	MSG message;
	if (!PeekMessageW(&message, NULL, 0u, 0u, PM_REMOVE)) { return false; }
	btrcWinSerial++;
	if (btrcWinMenuShortcut(&message)) return true;
	TranslateMessage(&message);
	DispatchMessageW(&message);
	return true;
}

/* Let every message already posted run, without waiting. */
static void btrcWinPump(void) {
	while (btrcWinPumpOne()) {}
}

static int btrcWinPop(BtrcShimEvent* out) {
	int popped = 0;
	free(btrcWinQueue.handed);
	btrcWinQueue.handed = NULL;
	EnterCriticalSection(&btrcWinQueue.lock);
	if (btrcWinQueue.count > 0u) {
		unsigned int slot = btrcWinQueue.head;
		*out = btrcWinQueue.events[slot];
		btrcWinQueue.handed = btrcWinQueue.texts[slot];
		btrcWinQueue.texts[slot] = NULL;
		out->text = btrcWinQueue.handed;
		btrcWinQueue.head = (btrcWinQueue.head + 1u) % BTRC_WIN_QUEUE;
		btrcWinQueue.count--;
		popped = 1;
	}
	LeaveCriticalSection(&btrcWinQueue.lock);
	return popped;
}

int btrcShimPollEvent(BtrcShimEvent* out) {
	btrcWinPump();
	return btrcWinPop(out);
}

int btrcShimWaitEvent(BtrcShimEvent* out, int timeoutMilliseconds) {
	btrcWinPump();
	if (btrcWinPop(out)) { return 1; }
	MsgWaitForMultipleObjectsEx(1u, &btrcWinQueue.wake, timeoutMilliseconds < 0 ? INFINITE : (DWORD)timeoutMilliseconds, QS_ALLINPUT, MWMO_INPUTAVAILABLE);
	btrcWinPump();
	return btrcWinPop(out);
}

bool btrcShimPushWake(void) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_USER;
	bool queued = btrcWinPush(&event, NULL);
	SetEvent(btrcWinQueue.wake);
	return queued;
}

static char* btrcWinDup(const char* text) {
	if (text == NULL || text[0] == '\0') { return NULL; }
	size_t len = strlen(text) + 1u;
	char* copy = malloc(len);
	if (copy != NULL) { memcpy(copy, text, len); }
	return copy;
}

static void btrcWinFolderDialogDrop(BtrcShimFolderDialog* dialog) {
	if (dialog == NULL) { return; }
	if (InterlockedDecrement(&dialog->refCount) > 0) { return; }
	free(dialog->title);
	free(dialog->initialDirectory);
	free(dialog->path);
	free(dialog);
}

static DWORD WINAPI btrcWinFolderDialogThread(LPVOID param) {
	BtrcShimFolderDialog* dialog = (BtrcShimFolderDialog*)param;
	LONG finalState = 3;
	HRESULT initialized = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
	IFileOpenDialog* picker = NULL;
	if (SUCCEEDED(CoCreateInstance(&CLSID_FileOpenDialog, NULL, CLSCTX_INPROC_SERVER, &IID_IFileOpenDialog, (void**)&picker))) {
		DWORD options = 0u;
		picker->lpVtbl->GetOptions(picker, &options);
		picker->lpVtbl->SetOptions(picker, options | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM);
		wchar_t* heading = btrcWinWide(dialog->title);
		if (heading != NULL && heading[0] != L'\0') { picker->lpVtbl->SetTitle(picker, heading); }
		free(heading);
		wchar_t* start = btrcWinWide(dialog->initialDirectory);
		IShellItem* folder = NULL;
		if (start != NULL && start[0] != L'\0' && SUCCEEDED(SHCreateItemFromParsingName(start, NULL, &IID_IShellItem, (void**)&folder))) {
			picker->lpVtbl->SetFolder(picker, folder);
			folder->lpVtbl->Release(folder);
		}
		free(start);
		HRESULT shown = HRESULT_FROM_WIN32(ERROR_CANCELLED);
		if (InterlockedCompareExchange(&dialog->cancelled, 0, 0) == 0) {
			shown = picker->lpVtbl->Show(picker, NULL);
		}
		if (InterlockedCompareExchange(&dialog->cancelled, 0, 0) != 0) {
			finalState = 2;
		} else if (shown == HRESULT_FROM_WIN32(ERROR_CANCELLED)) {
			finalState = 2;
		} else if (SUCCEEDED(shown)) {
			IShellItem* chosen = NULL;
			wchar_t* path = NULL;
			if (SUCCEEDED(picker->lpVtbl->GetResult(picker, &chosen)) && SUCCEEDED(chosen->lpVtbl->GetDisplayName(chosen, SIGDN_FILESYSPATH, &path))) {
				dialog->path = btrcWinNarrow(path);
				finalState = dialog->path != NULL ? 1 : 3;
				CoTaskMemFree(path);
			}
			if (chosen != NULL) { chosen->lpVtbl->Release(chosen); }
		}
		picker->lpVtbl->Release(picker);
	}
	if (SUCCEEDED(initialized)) { CoUninitialize(); }
	InterlockedExchange(&dialog->state, finalState);
	btrcShimPushWake();
	btrcWinFolderDialogDrop(dialog);
	return 0;
}

/* The shell's folder picker runs on a dedicated STA thread so both sync and async
 * callers keep the UI loop responsive and wake immediately on completion. */
BtrcShimFolderDialog* btrcShimFolderDialogOpen(BtrcShimWindow* window, const char* initialDirectory, const char* title) {
	(void)window;
	BtrcShimFolderDialog* dialog = calloc(1, sizeof *dialog);
	if (dialog == NULL) { return NULL; }
	dialog->refCount = 2;
	dialog->state = 0;
	dialog->title = btrcWinDup(title);
	dialog->initialDirectory = btrcWinDup(initialDirectory);
	HANDLE thread = CreateThread(NULL, 0, btrcWinFolderDialogThread, dialog, 0, NULL);
	if (thread == NULL) {
		dialog->refCount = 1;
		dialog->state = 3;
		btrcWinFail("cannot start folder dialog thread");
		return dialog;
	}
	CloseHandle(thread);
	return dialog;
}

int btrcShimFolderDialogState(BtrcShimFolderDialog* dialog) { return dialog == NULL ? 3 : (int)InterlockedCompareExchange(&dialog->state, 0, 0); }

const char* btrcShimFolderDialogPath(const BtrcShimFolderDialog* dialog) { return dialog == NULL || dialog->path == NULL ? "" : dialog->path; }

void btrcShimFolderDialogRelease(BtrcShimFolderDialog* dialog) {
	if (dialog == NULL) { return; }
	InterlockedExchange(&dialog->cancelled, 1);
	btrcWinFolderDialogDrop(dialog);
}

static bool btrcWinFileDialogAppend(BtrcShimFileDialog* dialog, IShellItem* item) {
	if (dialog == NULL || item == NULL) { return false; }
	wchar_t* widePath = NULL;
	if (FAILED(item->lpVtbl->GetDisplayName(item, SIGDN_FILESYSPATH, &widePath)) || widePath == NULL) { return false; }
	char* narrow = btrcWinNarrow(widePath);
	CoTaskMemFree(widePath);
	if (narrow == NULL || narrow[0] == '\0') { free(narrow); return false; }
	char** grown = realloc(dialog->paths, (size_t)(dialog->pathCount + 1) * sizeof(char*));
	if (grown == NULL) { free(narrow); return false; }
	dialog->paths = grown;
	dialog->paths[dialog->pathCount++] = narrow;
	return true;
}

static void btrcWinApplyFilters(IFileDialog* dialog, const char* filters, bool setDefaultExtension) {
	if (dialog == NULL || filters == NULL || filters[0] == '\0') { return; }
	UINT count = 0u;
	COMDLG_FILTERSPEC* specs = NULL;
	wchar_t** owned = NULL;
	UINT ownedCount = 0u;
	wchar_t* firstExt = NULL;
	const char* cursor = filters;
	while (*cursor != '\0') {
		const char* lineEnd = strchr(cursor, '\n');
		size_t lineLen = lineEnd == NULL ? strlen(cursor) : (size_t)(lineEnd - cursor);
		const char* tab = memchr(cursor, '\t', lineLen);
		if (tab != NULL && tab > cursor && tab + 1 < cursor + lineLen) {
			size_t labelLen = (size_t)(tab - cursor);
			char* labelUtf8 = calloc(labelLen + 1, 1);
			size_t extBytes = (size_t)((cursor + lineLen) - (tab + 1));
			char* specUtf8 = calloc(extBytes * 3 + 4, 1);
			if (labelUtf8 != NULL && specUtf8 != NULL) {
				memcpy(labelUtf8, cursor, labelLen);
				size_t outAt = 0;
				const char* extStart = tab + 1;
				const char* extLimit = cursor + lineLen;
				while (extStart < extLimit) {
					const char* comma = memchr(extStart, ',', (size_t)(extLimit - extStart));
					size_t extLen = comma == NULL ? (size_t)(extLimit - extStart) : (size_t)(comma - extStart);
					if (extLen > 0) {
						if (outAt > 0) { specUtf8[outAt++] = ';'; }
						specUtf8[outAt++] = '*';
						specUtf8[outAt++] = '.';
						memcpy(specUtf8 + outAt, extStart, extLen);
						outAt += extLen;
						if (firstExt == NULL) {
							char* extCopy = calloc(extLen + 1, 1);
							if (extCopy != NULL) {
								memcpy(extCopy, extStart, extLen);
								firstExt = btrcWinWide(extCopy);
								free(extCopy);
							}
						}
					}
					if (comma == NULL) { break; }
					extStart = comma + 1;
				}
				wchar_t* wLabel = btrcWinWide(labelUtf8);
				wchar_t* wSpec = btrcWinWide(specUtf8);
				if (wLabel != NULL && wSpec != NULL && wSpec[0] != L'\0') {
					COMDLG_FILTERSPEC* nextSpecs = realloc(specs, (size_t)(count + 1) * sizeof *specs);
					if (nextSpecs != NULL) { specs = nextSpecs; }
					wchar_t** nextOwned = realloc(owned, (size_t)(ownedCount + 2) * sizeof *owned);
					if (nextOwned != NULL) { owned = nextOwned; }
					if (nextSpecs != NULL && nextOwned != NULL) {
						specs[count].pszName = wLabel;
						specs[count].pszSpec = wSpec;
						count++;
						owned[ownedCount++] = wLabel;
						owned[ownedCount++] = wSpec;
					} else {
						free(wLabel);
						free(wSpec);
					}
				} else {
					free(wLabel);
					free(wSpec);
				}
			}
			free(labelUtf8);
			free(specUtf8);
		}
		if (lineEnd == NULL) { break; }
		cursor = lineEnd + 1;
	}
	if (count > 0u) {
		dialog->lpVtbl->SetFileTypes(dialog, count, specs);
		dialog->lpVtbl->SetFileTypeIndex(dialog, 1u);
		if (setDefaultExtension && firstExt != NULL && firstExt[0] != L'\0') {
			dialog->lpVtbl->SetDefaultExtension(dialog, firstExt);
		}
	}
	free(firstExt);
	for (UINT i = 0u; i < ownedCount; i++) { free(owned[i]); }
	free(owned);
	free(specs);
}

static void btrcWinFileDialogDrop(BtrcShimFileDialog* dialog) {
	if (dialog == NULL) { return; }
	if (InterlockedDecrement(&dialog->refCount) > 0) { return; }
	free(dialog->title);
	free(dialog->initialDirectory);
	free(dialog->defaultName);
	free(dialog->filters);
	for (int i = 0; i < dialog->pathCount; i++) { free(dialog->paths[i]); }
	free(dialog->paths);
	free(dialog);
}

static DWORD WINAPI btrcWinFileDialogThread(LPVOID param) {
	BtrcShimFileDialog* dialog = (BtrcShimFileDialog*)param;
	LONG finalState = 3;
	HRESULT initialized = CoInitializeEx(NULL, COINIT_APARTMENTTHREADED | COINIT_DISABLE_OLE1DDE);
	if (dialog->mode == 6) {
		IFileSaveDialog* saver = NULL;
		if (SUCCEEDED(CoCreateInstance(&CLSID_FileSaveDialog, NULL, CLSCTX_INPROC_SERVER, &IID_IFileSaveDialog, (void**)&saver))) {
			DWORD options = 0u;
			saver->lpVtbl->GetOptions(saver, &options);
			saver->lpVtbl->SetOptions(saver, options | FOS_FORCEFILESYSTEM | FOS_OVERWRITEPROMPT);
			wchar_t* heading = btrcWinWide(dialog->title);
			if (heading != NULL && heading[0] != L'\0') { saver->lpVtbl->SetTitle(saver, heading); }
			free(heading);
			wchar_t* start = btrcWinWide(dialog->initialDirectory);
			IShellItem* folder = NULL;
			if (start != NULL && start[0] != L'\0' && SUCCEEDED(SHCreateItemFromParsingName(start, NULL, &IID_IShellItem, (void**)&folder))) {
				saver->lpVtbl->SetFolder(saver, folder);
				folder->lpVtbl->Release(folder);
			}
			free(start);
			wchar_t* fileName = btrcWinWide(dialog->defaultName);
			if (fileName != NULL && fileName[0] != L'\0') { saver->lpVtbl->SetFileName(saver, fileName); }
			free(fileName);
			btrcWinApplyFilters((IFileDialog*)saver, dialog->filters, true);
			HRESULT shown = HRESULT_FROM_WIN32(ERROR_CANCELLED);
			if (InterlockedCompareExchange(&dialog->cancelled, 0, 0) == 0) {
				shown = saver->lpVtbl->Show(saver, NULL);
			}
			if (InterlockedCompareExchange(&dialog->cancelled, 0, 0) != 0) { finalState = 2; }
			else if (shown == HRESULT_FROM_WIN32(ERROR_CANCELLED)) { finalState = 2; }
			else if (SUCCEEDED(shown)) {
				IShellItem* chosen = NULL;
				if (SUCCEEDED(saver->lpVtbl->GetResult(saver, &chosen)) && btrcWinFileDialogAppend(dialog, chosen)) {
					finalState = 1;
				}
				if (chosen != NULL) { chosen->lpVtbl->Release(chosen); }
			}
			saver->lpVtbl->Release(saver);
		}
	} else {
		IFileOpenDialog* picker = NULL;
		if (SUCCEEDED(CoCreateInstance(&CLSID_FileOpenDialog, NULL, CLSCTX_INPROC_SERVER, &IID_IFileOpenDialog, (void**)&picker))) {
			DWORD options = 0u;
			picker->lpVtbl->GetOptions(picker, &options);
			options |= FOS_FORCEFILESYSTEM;
			if (dialog->mode == 3 || dialog->mode == 4) { options |= FOS_PICKFOLDERS; }
			else { options |= FOS_FILEMUSTEXIST; }
			bool allowsMultiple = (dialog->mode == 2 || dialog->mode == 4);
			if (allowsMultiple) { options |= FOS_ALLOWMULTISELECT; }
			picker->lpVtbl->SetOptions(picker, options);
			wchar_t* heading = btrcWinWide(dialog->title);
			if (heading != NULL && heading[0] != L'\0') { picker->lpVtbl->SetTitle(picker, heading); }
			free(heading);
			wchar_t* start = btrcWinWide(dialog->initialDirectory);
			IShellItem* folder = NULL;
			if (start != NULL && start[0] != L'\0' && SUCCEEDED(SHCreateItemFromParsingName(start, NULL, &IID_IShellItem, (void**)&folder))) {
				picker->lpVtbl->SetFolder(picker, folder);
				folder->lpVtbl->Release(folder);
			}
			free(start);
			if (dialog->mode == 1 || dialog->mode == 2) { btrcWinApplyFilters((IFileDialog*)picker, dialog->filters, false); }
			HRESULT shown = HRESULT_FROM_WIN32(ERROR_CANCELLED);
			if (InterlockedCompareExchange(&dialog->cancelled, 0, 0) == 0) {
				shown = picker->lpVtbl->Show(picker, NULL);
			}
			if (InterlockedCompareExchange(&dialog->cancelled, 0, 0) != 0) { finalState = 2; }
			else if (shown == HRESULT_FROM_WIN32(ERROR_CANCELLED)) { finalState = 2; }
			else if (SUCCEEDED(shown)) {
				if (allowsMultiple) {
					IShellItemArray* items = NULL;
					DWORD count = 0u;
					if (SUCCEEDED(picker->lpVtbl->GetResults(picker, &items)) && items != NULL && SUCCEEDED(items->lpVtbl->GetCount(items, &count)) && count > 0u) {
						bool ok = true;
						for (DWORD i = 0u; i < count && ok; i++) {
							IShellItem* item = NULL;
							if (SUCCEEDED(items->lpVtbl->GetItemAt(items, i, &item)) && item != NULL) {
								ok = btrcWinFileDialogAppend(dialog, item);
								item->lpVtbl->Release(item);
							} else {
								ok = false;
							}
						}
						if (ok && dialog->pathCount > 0) { finalState = 1; }
					}
					if (items != NULL) { items->lpVtbl->Release(items); }
				} else {
					IShellItem* chosen = NULL;
					if (SUCCEEDED(picker->lpVtbl->GetResult(picker, &chosen)) && btrcWinFileDialogAppend(dialog, chosen)) {
						finalState = 1;
					}
					if (chosen != NULL) { chosen->lpVtbl->Release(chosen); }
				}
			}
			picker->lpVtbl->Release(picker);
		}
	}
	if (SUCCEEDED(initialized)) { CoUninitialize(); }
	InterlockedExchange(&dialog->state, finalState);
	btrcShimPushWake();
	btrcWinFileDialogDrop(dialog);
	return 0;
}

BtrcShimFileDialog* btrcShimFileDialogOpen(BtrcShimWindow* window, int mode, const char* title, const char* initialDirectory, const char* defaultName, const char* filters, bool canCreateDirectories) {
	(void)window;
	(void)canCreateDirectories;
	BtrcShimFileDialog* dialog = calloc(1, sizeof *dialog);
	if (dialog == NULL) { return NULL; }
	dialog->refCount = 1;
	if (mode == 5) {
		btrcWinFail("Windows file dialogs cannot select files and folders together");
		dialog->state = 4;
		return dialog;
	}
	if (mode < 1 || mode > 6) {
		btrcWinFail("invalid file picker mode");
		dialog->state = 3;
		return dialog;
	}
	dialog->mode = mode;
	dialog->title = btrcWinDup(title);
	dialog->initialDirectory = btrcWinDup(initialDirectory);
	dialog->defaultName = btrcWinDup(defaultName);
	dialog->filters = btrcWinDup(filters);
	dialog->refCount = 2;
	dialog->state = 0;
	HANDLE thread = CreateThread(NULL, 0, btrcWinFileDialogThread, dialog, 0, NULL);
	if (thread == NULL) {
		dialog->refCount = 1;
		dialog->state = 3;
		btrcWinFail("cannot start file dialog thread");
		return dialog;
	}
	CloseHandle(thread);
	return dialog;
}

int btrcShimFileDialogState(BtrcShimFileDialog* dialog) { return dialog == NULL ? 3 : (int)InterlockedCompareExchange(&dialog->state, 0, 0); }

int btrcShimFileDialogPathCount(const BtrcShimFileDialog* dialog) { return dialog == NULL ? 0 : dialog->pathCount; }

const char* btrcShimFileDialogPathAt(const BtrcShimFileDialog* dialog, int index) {
	if (dialog == NULL || index < 0 || index >= dialog->pathCount || dialog->paths[index] == NULL) { return ""; }
	return dialog->paths[index];
}

void btrcShimFileDialogRelease(BtrcShimFileDialog* dialog) {
	if (dialog == NULL) { return; }
	InterlockedExchange(&dialog->cancelled, 1);
	btrcWinFileDialogDrop(dialog);
}

int btrcShimAutomationDisplay(void) { return BTRC_SHIM_DISPLAY_WIN32; }

unsigned int btrcShimWindowNamed(const char* title) {
	wchar_t* wanted = btrcWinWide(title);
	unsigned int found = 0u;
	for (BtrcShimWindow* window = btrcWinWindows; wanted != NULL && window != NULL && found == 0u; window = window->next) {
		wchar_t name[512];
		if (GetWindowTextW(window->handle, name, 512) >= 0 && wcscmp(name, wanted) == 0) { found = window->id; }
	}
	free(wanted);
	return found;
}

unsigned long btrcShimAutomationSerial(void) { return btrcWinSerial; }

int btrcShimAutomationAwait(unsigned long serial, int timeoutMilliseconds) {
	unsigned long long deadline = btrcShimTicksNS() + (unsigned long long)(timeoutMilliseconds < 0 ? 0 : timeoutMilliseconds) * 1000000ULL;
	unsigned long seen = btrcWinSerial;
	for (;;) {
		bool dispatched = btrcWinPumpOne();
		unsigned long long now = btrcShimTicksNS();
		if (now >= deadline) { return btrcWinSerial != serial; }
		if (dispatched) { continue; }
		DWORD wait = (DWORD)((deadline - now + 999999ULL) / 1000000ULL);
		if (btrcWinSerial != serial) {
			/* Something arrived. Let a burst settle within the caller's timeout. */
			if (btrcWinSerial == seen) { return 1; }
			seen = btrcWinSerial;
			if (wait > 5u) { wait = 5u; }
		}
		MsgWaitForMultipleObjectsEx(0u, NULL, wait, QS_ALLINPUT, MWMO_INPUTAVAILABLE);
	}
}

/* Asked of the system and not remembered from messages: over a web view
 * the pointer's messages go to the engine's own window. */
int btrcShimAutomationPointer(unsigned int window, double* x, double* y) {
	for (BtrcShimWindow* candidate = btrcWinWindows; candidate != NULL; candidate = candidate->next) {
		if (candidate->id != window) { continue; }
		POINT cursor;
		RECT client;
		if (!GetCursorPos(&cursor)) { return 0; }
		HWND under = WindowFromPoint(cursor);
		if (under == NULL || GetAncestor(under, GA_ROOT) != candidate->handle) { return 0; }
		if (!ScreenToClient(candidate->handle, &cursor) || !GetClientRect(candidate->handle, &client) || !PtInRect(&client, cursor)) { return 0; }
		double scale = btrcWinScale(candidate->handle);
		*x = (double)cursor.x / scale;
		*y = (double)cursor.y / scale;
		return 1;
	}
	return 0;
}

int btrcShimAutomationWindows(void) {
	int count = 0;
	for (BtrcShimWindow* window = btrcWinWindows; window != NULL; window = window->next) { count++; }
	return count;
}

int btrcShimAutomationTextFocused(unsigned int window) {
	for (BtrcShimWindow* candidate = btrcWinWindows; candidate != NULL; candidate = candidate->next) {
		if (candidate->id != window) { continue; }
		HWND focus = GetFocus();
		wchar_t name[32];
		return focus != NULL && IsChild(candidate->handle, focus) && GetClassNameW(focus, name, 32) > 0 && lstrcmpiW(name, L"Edit") == 0 ? 1 : 0;
	}
	return 0;
}

static BtrcShimWindow* btrcWinWindowById(unsigned int windowId) {
	for (BtrcShimWindow* candidate = btrcWinWindows; candidate != NULL; candidate = candidate->next) {
		if (candidate->id == windowId) { return candidate; }
	}
	return NULL;
}

static bool btrcWinInjectEmit(void* ctx, const BtrcShimEvent* event, const char* text) {
	(void)ctx;
	return btrcWinPush(event, text);
}

bool btrcShimInjectClick(unsigned int windowId, double x, double y, int button, int clickCount) {
	if (btrcWinWindowById(windowId) == NULL) { return false; }
	return btrcShimEmitClickEvents(btrcWinInjectEmit, NULL, windowId, x, y, button, clickCount);
}

bool btrcShimInjectDrag(unsigned int windowId, double fromX, double fromY, double toX, double toY, int steps) {
	if (btrcWinWindowById(windowId) == NULL) { return false; }
	return btrcShimEmitDragEvents(btrcWinInjectEmit, NULL, windowId, fromX, fromY, toX, toY, steps);
}

bool btrcShimInjectScroll(unsigned int windowId, double x, double y, double dx, double dy, bool momentum) {
	if (btrcWinWindowById(windowId) == NULL) { return false; }
	return btrcShimEmitScrollEvents(btrcWinInjectEmit, NULL, windowId, x, y, dx, dy, momentum);
}

bool btrcShimInjectTwoFingerSwipe(unsigned int windowId, double x, double y, double dx, double dy, int steps) {
	if (btrcWinWindowById(windowId) == NULL) { return false; }
	double nowSec = (double)btrcShimTicksNS() / 1e9;
	return btrcShimEmitTwoFingerSwipeEvents(btrcWinInjectEmit, NULL, windowId, x, y, dx, dy, steps, nowSec);
}

bool btrcShimInjectPinch(unsigned int windowId, double x, double y, double magnification, int steps) {
	if (btrcWinWindowById(windowId) == NULL) { return false; }
	double nowSec = (double)btrcShimTicksNS() / 1e9;
	return btrcShimEmitPinchEvents(btrcWinInjectEmit, NULL, windowId, x, y, magnification, steps, nowSec);
}

bool btrcShimInjectKey(unsigned int windowId, const char* keyName, const char* text, unsigned int modifiers) {
	if (btrcWinWindowById(windowId) == NULL) { return false; }
	return btrcShimEmitKeyEvents(btrcWinInjectEmit, NULL, windowId, keyName, text, modifiers);
}

#ifndef PW_CLIENTONLY
#define PW_CLIENTONLY 0x00000001u
#endif
#ifndef PW_RENDERFULLCONTENT
#define PW_RENDERFULLCONTENT 0x00000002u
#endif

unsigned char* btrcShimCaptureWindowRgba(unsigned int windowId, int* outWidth, int* outHeight) {
	if (outWidth == NULL || outHeight == NULL) { return NULL; }
	*outWidth = 0;
	*outHeight = 0;
	BtrcShimWindow* window = btrcWinWindowById(windowId);
	if (window == NULL || window->handle == NULL) { return NULL; }
	int pw = btrcShimWindowPixelWidth(window);
	int ph = btrcShimWindowPixelHeight(window);
	if (pw <= 0 || ph <= 0) { return NULL; }
	if ((size_t)pw > SIZE_MAX / 4u || (size_t)ph > (SIZE_MAX / 4u) / (size_t)pw) { return NULL; }
	size_t byteCount = (size_t)pw * (size_t)ph * 4u;
	unsigned char* rgba = (unsigned char*)calloc(1u, byteCount);
	if (rgba == NULL) { return NULL; }

	bool captured = false;
	HDC windowDc = GetDC(window->handle);
	if (windowDc != NULL) {
		HDC memDc = CreateCompatibleDC(windowDc);
		if (memDc != NULL) {
			BITMAPINFO bmi;
			memset(&bmi, 0, sizeof(bmi));
			bmi.bmiHeader.biSize = sizeof(BITMAPINFOHEADER);
			bmi.bmiHeader.biWidth = pw;
			bmi.bmiHeader.biHeight = -ph;
			bmi.bmiHeader.biPlanes = 1;
			bmi.bmiHeader.biBitCount = 32;
			bmi.bmiHeader.biCompression = BI_RGB;
			void* bits = NULL;
			HBITMAP dib = CreateDIBSection(memDc, &bmi, DIB_RGB_COLORS, &bits, NULL, 0u);
			if (dib != NULL && bits != NULL) {
				HGDIOBJ prev = SelectObject(memDc, dib);
				if (PrintWindow(window->handle, memDc, PW_CLIENTONLY | PW_RENDERFULLCONTENT) ||
				    PrintWindow(window->handle, memDc, PW_CLIENTONLY) ||
				    BitBlt(memDc, 0, 0, pw, ph, windowDc, 0, 0, SRCCOPY)) {
					const unsigned char* bgra = (const unsigned char*)bits;
					for (size_t i = 0u; i < byteCount; i += 4u) {
						rgba[i + 0u] = bgra[i + 2u];
						rgba[i + 1u] = bgra[i + 1u];
						rgba[i + 2u] = bgra[i + 0u];
						rgba[i + 3u] = 255u;
					}
					captured = true;
				}
				SelectObject(memDc, prev);
			}
			if (dib != NULL) { DeleteObject(dib); }
			DeleteDC(memDc);
		}
		ReleaseDC(window->handle, windowDc);
	}
	if (!captured) {
		for (size_t i = 0u; i < byteCount; i += 4u) {
			rgba[i + 3u] = 255u;
		}
		(void)btrcShimWindowDrawControls(window, rgba, pw, ph);
	}
	*outWidth = pw;
	*outHeight = ph;
	return rgba;
}
