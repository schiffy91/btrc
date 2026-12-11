#ifndef UNICODE
#define UNICODE
#endif
#ifndef _UNICODE
#define _UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#include "Win32Tray.h"
#include <windows.h>
#include <shellapi.h>
#include <stdlib.h>
#include <string.h>

#define BTRC_TRAY_MSG (WM_APP + 1)
#define BTRC_TRAY_CLICK_EVENT (-2)

typedef struct BtrcWin32TrayItem {
	int id;
	wchar_t* label;
	bool enabled;
	bool checked;
} BtrcWin32TrayItem;

struct BtrcWin32Tray {
	HWND hwnd;
	NOTIFYICONDATAW nid;
	HICON customIcon;
	BtrcWin32TrayItem* items;
	int itemCount;
	int itemCap;
	int pendingEvent;
	bool running;
	bool shown;
};

static wchar_t* btrcTrayUtf8ToWide(const char* text) {
	if (text == NULL) { text = ""; }
	int needed = MultiByteToWideChar(CP_UTF8, 0, text, -1, NULL, 0);
	if (needed <= 0) { return NULL; }
	wchar_t* out = (wchar_t*)calloc((size_t)needed, sizeof(wchar_t));
	if (out != NULL) { MultiByteToWideChar(CP_UTF8, 0, text, -1, out, needed); }
	return out;
}

static HICON btrcTrayLoadIcon(const char* iconPath, bool* owned) {
	*owned = false;
	if (iconPath != NULL && iconPath[0] != '\0') {
		wchar_t* wpath = btrcTrayUtf8ToWide(iconPath);
		if (wpath != NULL) {
			HICON icon = (HICON)LoadImageW(NULL, wpath, IMAGE_ICON, 0, 0, LR_LOADFROMFILE | LR_DEFAULTSIZE);
			free(wpath);
			if (icon != NULL) { *owned = true; return icon; }
		}
	}
	return LoadIconW(NULL, IDI_APPLICATION);
}

static void btrcTrayShowContextMenu(BtrcWin32Tray* tray) {
	if (tray == NULL || tray->itemCount <= 0) { return; }
	HMENU menu = CreatePopupMenu();
	if (menu == NULL) { return; }
	for (int i = 0; i < tray->itemCount; i++) {
		UINT flags = MF_STRING;
		if (!tray->items[i].enabled) { flags |= MF_GRAYED; }
		if (tray->items[i].checked) { flags |= MF_CHECKED; }
		AppendMenuW(menu, flags, (UINT_PTR)(1000 + tray->items[i].id), tray->items[i].label ? tray->items[i].label : L"");
	}
	POINT pt;
	GetCursorPos(&pt);
	SetForegroundWindow(tray->hwnd);
	UINT cmd = (UINT)TrackPopupMenuEx(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON | TPM_NONOTIFY, pt.x, pt.y, tray->hwnd, NULL);
	DestroyMenu(menu);
	if (cmd >= 1000u) { tray->pendingEvent = (int)(cmd - 1000u); }
}

static LRESULT CALLBACK btrcTrayWndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
	BtrcWin32Tray* tray = (BtrcWin32Tray*)GetWindowLongPtrW(hwnd, GWLP_USERDATA);
	if (msg == BTRC_TRAY_MSG && tray != NULL) {
		UINT ev = LOWORD(lp);
		if (ev == WM_LBUTTONUP) {
			tray->pendingEvent = BTRC_TRAY_CLICK_EVENT;
		} else if (ev == WM_RBUTTONUP || ev == WM_CONTEXTMENU) {
			btrcTrayShowContextMenu(tray);
		}
		return 0;
	}
	return DefWindowProcW(hwnd, msg, wp, lp);
}

static const wchar_t* btrcTrayRegisterClass(void) {
	static const wchar_t kClassName[] = L"BtrcWin32TrayHostWindow";
	static bool registered = false;
	if (!registered) {
		WNDCLASSW wc;
		memset(&wc, 0, sizeof(wc));
		wc.lpfnWndProc = btrcTrayWndProc;
		wc.hInstance = GetModuleHandleW(NULL);
		wc.lpszClassName = kClassName;
		if (RegisterClassW(&wc) != 0 || GetLastError() == ERROR_CLASS_ALREADY_EXISTS) {
			registered = true;
		}
	}
	return kClassName;
}

BtrcWin32Tray* btrcWin32TrayCreate(const char* title, const char* tooltip, const char* iconPath) {
	BtrcWin32Tray* tray = (BtrcWin32Tray*)calloc(1u, sizeof(BtrcWin32Tray));
	if (tray == NULL) { return NULL; }
	tray->pendingEvent = -1;
	tray->running = true;
	const wchar_t* cls = btrcTrayRegisterClass();
	tray->hwnd = CreateWindowExW(0, cls, L"BtrcTray", 0, 0, 0, 0, 0, HWND_MESSAGE, NULL, GetModuleHandleW(NULL), NULL);
	if (tray->hwnd == NULL) { free(tray); return NULL; }
	SetWindowLongPtrW(tray->hwnd, GWLP_USERDATA, (LONG_PTR)tray);
	bool owned = false;
	HICON icon = btrcTrayLoadIcon(iconPath, &owned);
	if (owned) { tray->customIcon = icon; }
	memset(&tray->nid, 0, sizeof(tray->nid));
	tray->nid.cbSize = sizeof(tray->nid);
	tray->nid.hWnd = tray->hwnd;
	tray->nid.uID = 1u;
	tray->nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
	tray->nid.uCallbackMessage = BTRC_TRAY_MSG;
	tray->nid.hIcon = icon;
	const char* tip = (tooltip != NULL && tooltip[0] != '\0') ? tooltip : (title != NULL ? title : "");
	wchar_t* wtip = btrcTrayUtf8ToWide(tip);
	if (wtip != NULL) {
		wcsncpy(tray->nid.szTip, wtip, 127u);
		tray->nid.szTip[127] = L'\0';
		free(wtip);
	}
	tray->shown = Shell_NotifyIconW(NIM_ADD, &tray->nid) == TRUE;
	return tray;
}

void btrcWin32TrayDestroy(BtrcWin32Tray* tray) {
	if (tray == NULL) { return; }
	if (tray->shown) {
		Shell_NotifyIconW(NIM_DELETE, &tray->nid);
		tray->shown = false;
	}
	btrcWin32TrayClearMenu(tray);
	free(tray->items);
	if (tray->customIcon != NULL) { DestroyIcon(tray->customIcon); tray->customIcon = NULL; }
	if (tray->hwnd != NULL) { DestroyWindow(tray->hwnd); tray->hwnd = NULL; }
	free(tray);
}

bool btrcWin32TraySetIcon(BtrcWin32Tray* tray, const char* iconPath) {
	if (tray == NULL) { return false; }
	bool owned = false;
	HICON icon = btrcTrayLoadIcon(iconPath, &owned);
	if (tray->customIcon != NULL) { DestroyIcon(tray->customIcon); tray->customIcon = NULL; }
	if (owned) { tray->customIcon = icon; }
	tray->nid.hIcon = icon;
	tray->nid.uFlags = NIF_ICON;
	return tray->shown ? (Shell_NotifyIconW(NIM_MODIFY, &tray->nid) == TRUE) : true;
}

bool btrcWin32TraySetTip(BtrcWin32Tray* tray, const char* tooltip) {
	if (tray == NULL) { return false; }
	wchar_t* wtip = btrcTrayUtf8ToWide(tooltip ? tooltip : "");
	if (wtip != NULL) {
		wcsncpy(tray->nid.szTip, wtip, 127u);
		tray->nid.szTip[127] = L'\0';
		free(wtip);
	}
	tray->nid.uFlags = NIF_TIP;
	return tray->shown ? (Shell_NotifyIconW(NIM_MODIFY, &tray->nid) == TRUE) : true;
}

void btrcWin32TrayClearMenu(BtrcWin32Tray* tray) {
	if (tray == NULL) { return; }
	for (int i = 0; i < tray->itemCount; i++) { free(tray->items[i].label); }
	tray->itemCount = 0;
}

bool btrcWin32TrayAddMenuItem(BtrcWin32Tray* tray, int itemId, const char* label, bool enabled, bool checked) {
	if (tray == NULL) { return false; }
	if (tray->itemCount >= tray->itemCap) {
		int nextCap = tray->itemCap == 0 ? 16 : tray->itemCap * 2;
		BtrcWin32TrayItem* grown = (BtrcWin32TrayItem*)realloc(tray->items, (size_t)nextCap * sizeof(BtrcWin32TrayItem));
		if (grown == NULL) { return false; }
		tray->items = grown;
		tray->itemCap = nextCap;
	}
	tray->items[tray->itemCount].id = itemId;
	tray->items[tray->itemCount].label = btrcTrayUtf8ToWide(label ? label : "");
	tray->items[tray->itemCount].enabled = enabled;
	tray->items[tray->itemCount].checked = checked;
	tray->itemCount++;
	return true;
}

int btrcWin32TrayPump(BtrcWin32Tray* tray, int timeoutMs) {
	if (tray == NULL || !tray->running) { return -1; }
	if (timeoutMs > 0) {
		MsgWaitForMultipleObjects(0, NULL, FALSE, (DWORD)timeoutMs, QS_ALLINPUT);
	}
	MSG msg;
	while (PeekMessageW(&msg, NULL, 0, 0, PM_REMOVE)) {
		if (msg.message == WM_QUIT) { tray->running = false; break; }
		TranslateMessage(&msg);
		DispatchMessageW(&msg);
	}
	int ev = tray->pendingEvent;
	tray->pendingEvent = -1;
	return ev;
}

void btrcWin32TrayQuit(BtrcWin32Tray* tray) {
	if (tray != NULL) { tray->running = false; }
}

bool btrcWin32TrayIsRunning(const BtrcWin32Tray* tray) {
	return tray != NULL && tray->running;
}

/* ---- Typed tray item --------------------------------------------------- */

#define BTRC_STATUS_ITEM_MSG (WM_APP + 2)
#define BTRC_STATUS_ITEM_CHOOSE (WM_APP + 3)
#define BTRC_STATUS_ITEM_DEPTH 16

/* One menu tree with the ids of its entries. A menu command is 16 bits wide in places, so
 * an entry's command is its position in `ids` plus one, never the caller's id. */
typedef struct BtrcStatusItemMenu {
	HMENU handle;
	int* ids;
	int idCount;
	int idCap;
} BtrcStatusItemMenu;

typedef struct BtrcStatusItemRow {
	int kind;
	int id;
	bool enabled;
	bool checked;
	char* title;
} BtrcStatusItemRow;

struct BtrcWin32StatusItem {
	HWND hwnd;
	int token;
	BtrcWin32StatusItemChosenFn chosen;
	NOTIFYICONDATAW nid;
	HICON customIcon;
	wchar_t* title;
	wchar_t* toolTip;
	BtrcStatusItemMenu* menu;
	BtrcStatusItemMenu* pending;
	HMENU open[BTRC_STATUS_ITEM_DEPTH];
	int openCount;
	bool pendingFailed;
	BtrcStatusItemRow* rows;
	int rowCount;
	int rowCap;
	/* The menu an open popup is showing; it outlives a replacement until the popup returns. */
	BtrcStatusItemMenu* tracked;
	bool wanted;
	bool shown;
	bool closing;
};

static UINT btrcStatusItemTaskbarCreated = 0u;

static char* btrcTrayWideToUtf8(const wchar_t* text) {
	if (text == NULL) { text = L""; }
	int needed = WideCharToMultiByte(CP_UTF8, 0, text, -1, NULL, 0, NULL, NULL);
	if (needed <= 0) { return NULL; }
	char* out = (char*)calloc((size_t)needed, sizeof(char));
	if (out != NULL) { WideCharToMultiByte(CP_UTF8, 0, text, -1, out, needed, NULL, NULL); }
	return out;
}

static void btrcStatusItemMenuFree(BtrcStatusItemMenu* menu) {
	if (menu == NULL) { return; }
	/* DestroyMenu takes the submenus that are attached to it along. */
	if (menu->handle != NULL) { DestroyMenu(menu->handle); }
	free(menu->ids);
	free(menu);
}

static void btrcStatusItemRowsFree(BtrcWin32StatusItem* item) {
	for (int i = 0; i < item->rowCount; i++) { free(item->rows[i].title); }
	item->rowCount = 0;
}

static void btrcStatusItemFree(BtrcWin32StatusItem* item) {
	btrcStatusItemMenuFree(item->menu);
	btrcStatusItemMenuFree(item->pending);
	btrcStatusItemRowsFree(item);
	free(item->rows);
	free(item->title);
	free(item->toolTip);
	if (item->customIcon != NULL) { DestroyIcon(item->customIcon); }
	if (item->hwnd != NULL) {
		SetWindowLongPtrW(item->hwnd, GWLP_USERDATA, 0);
		DestroyWindow(item->hwnd);
	}
	free(item);
}

/* What the shell shows on hover: the tooltip, or the title while there is none. */
static void btrcStatusItemFillTip(BtrcWin32StatusItem* item) {
	const wchar_t* tip = (item->toolTip != NULL && item->toolTip[0] != L'\0') ? item->toolTip : item->title;
	size_t capacity = sizeof(item->nid.szTip) / sizeof(item->nid.szTip[0]);
	memset(item->nid.szTip, 0, sizeof(item->nid.szTip));
	if (tip != NULL) { wcsncpy(item->nid.szTip, tip, capacity - 1u); }
}

static bool btrcStatusItemAdd(BtrcWin32StatusItem* item) {
	item->nid.uFlags = NIF_MESSAGE | NIF_ICON | NIF_TIP;
	item->shown = Shell_NotifyIconW(NIM_ADD, &item->nid) == TRUE;
	return item->shown;
}

static bool btrcStatusItemModify(BtrcWin32StatusItem* item, UINT flags) {
	if (!item->shown) { return true; }
	item->nid.uFlags = flags;
	return Shell_NotifyIconW(NIM_MODIFY, &item->nid) == TRUE;
}

/* The entry behind a command of `menu`, reported to the owner. */
static void btrcStatusItemChoose(BtrcWin32StatusItem* item, const BtrcStatusItemMenu* menu, int command) {
	if (menu == NULL || command < 1 || command > menu->idCount || item->closing || item->chosen == NULL) { return; }
	item->chosen(item->token, menu->ids[command - 1]);
}

static void btrcStatusItemShowMenu(BtrcWin32StatusItem* item) {
	BtrcStatusItemMenu* menu = item->menu;
	if (menu == NULL || item->tracked != NULL || GetMenuItemCount(menu->handle) <= 0) { return; }
	POINT point;
	if (!GetCursorPos(&point)) { return; }
	/* Without this the menu stays up when the person clicks somewhere else. */
	SetForegroundWindow(item->hwnd);
	item->tracked = menu;
	int command = (int)TrackPopupMenuEx(menu->handle, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON, point.x, point.y, item->hwnd, NULL);
	if (!item->closing) {
		PostMessageW(item->hwnd, WM_NULL, 0, 0);
		/* The item still counts as tracking here, so a destroy from inside the report waits. */
		btrcStatusItemChoose(item, menu, command);
	}
	item->tracked = NULL;
	if (item->closing) {
		if (item->menu != menu) { btrcStatusItemMenuFree(menu); }
		btrcStatusItemFree(item);
		return;
	}
	if (item->menu != menu) { btrcStatusItemMenuFree(menu); }
}

static LRESULT CALLBACK btrcStatusItemWndProc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp) {
	BtrcWin32StatusItem* item = (BtrcWin32StatusItem*)GetWindowLongPtrW(hwnd, GWLP_USERDATA);
	if (item != NULL) {
		if (msg == BTRC_STATUS_ITEM_MSG) {
			UINT event = LOWORD(lp);
			if (event == WM_LBUTTONUP || event == WM_RBUTTONUP || event == WM_CONTEXTMENU || event == NIN_KEYSELECT) {
				btrcStatusItemShowMenu(item);
			}
			return 0;
		}
		if (msg == BTRC_STATUS_ITEM_CHOOSE) {
			btrcStatusItemChoose(item, item->menu, (int)wp);
			return 0;
		}
		/* A restarted shell has forgotten every icon and says so to top-level windows. */
		if (btrcStatusItemTaskbarCreated != 0u && msg == btrcStatusItemTaskbarCreated) {
			item->shown = false;
			if (item->wanted) { btrcStatusItemAdd(item); }
			return 0;
		}
	}
	return DefWindowProcW(hwnd, msg, wp, lp);
}

static const wchar_t* btrcStatusItemRegisterClass(void) {
	static const wchar_t kClassName[] = L"BtrcWin32StatusItemWindow";
	static bool registered = false;
	if (!registered) {
		WNDCLASSW wc;
		memset(&wc, 0, sizeof(wc));
		wc.lpfnWndProc = btrcStatusItemWndProc;
		wc.hInstance = GetModuleHandleW(NULL);
		wc.lpszClassName = kClassName;
		if (RegisterClassW(&wc) != 0 || GetLastError() == ERROR_CLASS_ALREADY_EXISTS) { registered = true; }
		btrcStatusItemTaskbarCreated = RegisterWindowMessageW(L"TaskbarCreated");
	}
	return kClassName;
}

BtrcWin32StatusItem* btrcWin32StatusItemCreate(int token, BtrcWin32StatusItemChosenFn chosen) {
	BtrcWin32StatusItem* item = (BtrcWin32StatusItem*)calloc(1u, sizeof(BtrcWin32StatusItem));
	if (item == NULL) { return NULL; }
	item->token = token;
	item->chosen = chosen;
	/* A top-level window that is never shown: a message-only window would not hear the
	 * shell's TaskbarCreated broadcast. */
	item->hwnd = CreateWindowExW(WS_EX_TOOLWINDOW, btrcStatusItemRegisterClass(), L"", WS_POPUP, 0, 0, 0, 0, NULL, NULL, GetModuleHandleW(NULL), NULL);
	if (item->hwnd == NULL) { free(item); return NULL; }
	SetWindowLongPtrW(item->hwnd, GWLP_USERDATA, (LONG_PTR)item);
	item->nid.cbSize = sizeof(item->nid);
	item->nid.hWnd = item->hwnd;
	item->nid.uID = 1u;
	item->nid.uCallbackMessage = BTRC_STATUS_ITEM_MSG;
	item->nid.hIcon = LoadIconW(NULL, IDI_APPLICATION);
	return item;
}

void btrcWin32StatusItemDestroy(BtrcWin32StatusItem* item) {
	if (item == NULL || item->closing) { return; }
	item->wanted = false;
	if (item->shown) {
		Shell_NotifyIconW(NIM_DELETE, &item->nid);
		item->shown = false;
	}
	if (item->tracked != NULL) {
		/* TrackPopupMenuEx is on this thread's stack and still uses the window and the menu. */
		item->closing = true;
		SendMessageW(item->hwnd, WM_CANCELMODE, 0, 0);
		return;
	}
	btrcStatusItemFree(item);
}

static bool btrcStatusItemSetText(wchar_t** slot, const char* text) {
	wchar_t* wide = btrcTrayUtf8ToWide(text);
	if (wide == NULL) { return false; }
	free(*slot);
	*slot = wide;
	return true;
}

bool btrcWin32StatusItemSetTitle(BtrcWin32StatusItem* item, const char* title) {
	if (item == NULL || !btrcStatusItemSetText(&item->title, title)) { return false; }
	btrcStatusItemFillTip(item);
	return btrcStatusItemModify(item, NIF_TIP);
}

bool btrcWin32StatusItemSetToolTip(BtrcWin32StatusItem* item, const char* toolTip) {
	if (item == NULL || !btrcStatusItemSetText(&item->toolTip, toolTip)) { return false; }
	btrcStatusItemFillTip(item);
	return btrcStatusItemModify(item, NIF_TIP);
}

/* An icon from straight-alpha RGBA: a 32-bit colour bitmap that carries the alpha, and the
 * monochrome mask CreateIconIndirect asks for beside it. */
static HICON btrcStatusItemIconFromRgba(const unsigned char* rgba, int width, int height) {
	BITMAPV5HEADER header;
	memset(&header, 0, sizeof(header));
	header.bV5Size = sizeof(header);
	header.bV5Width = width;
	header.bV5Height = -height;
	header.bV5Planes = 1;
	header.bV5BitCount = 32;
	header.bV5Compression = BI_BITFIELDS;
	header.bV5RedMask = 0x00ff0000u;
	header.bV5GreenMask = 0x0000ff00u;
	header.bV5BlueMask = 0x000000ffu;
	header.bV5AlphaMask = 0xff000000u;
	void* bits = NULL;
	HDC screen = GetDC(NULL);
	HBITMAP color = CreateDIBSection(screen, (const BITMAPINFO*)&header, DIB_RGB_COLORS, &bits, NULL, 0u);
	ReleaseDC(NULL, screen);
	if (color == NULL || bits == NULL) {
		if (color != NULL) { DeleteObject(color); }
		return NULL;
	}
	HBITMAP mask = CreateBitmap(width, height, 1u, 1u, NULL);
	if (mask == NULL) { DeleteObject(color); return NULL; }
	unsigned char* target = (unsigned char*)bits;
	size_t count = (size_t)width * (size_t)height;
	for (size_t i = 0; i < count; i++) {
		target[i * 4u] = rgba[i * 4u + 2u];
		target[i * 4u + 1u] = rgba[i * 4u + 1u];
		target[i * 4u + 2u] = rgba[i * 4u];
		target[i * 4u + 3u] = rgba[i * 4u + 3u];
	}
	ICONINFO info;
	memset(&info, 0, sizeof(info));
	info.fIcon = TRUE;
	info.hbmMask = mask;
	info.hbmColor = color;
	HICON icon = CreateIconIndirect(&info);
	DeleteObject(color);
	DeleteObject(mask);
	return icon;
}

bool btrcWin32StatusItemSetIcon(BtrcWin32StatusItem* item, const unsigned char* rgba, int width, int height) {
	if (item == NULL) { return false; }
	HICON custom = NULL;
	if (rgba != NULL) {
		if (width <= 0 || height <= 0 || width > 1024 || height > 1024) { return false; }
		custom = btrcStatusItemIconFromRgba(rgba, width, height);
		if (custom == NULL) { return false; }
	}
	HICON previous = item->customIcon;
	item->customIcon = custom;
	item->nid.hIcon = custom != NULL ? custom : LoadIconW(NULL, IDI_APPLICATION);
	bool modified = btrcStatusItemModify(item, NIF_ICON);
	/* The shell has copied the new icon by now, so the one it showed before can go. */
	if (previous != NULL) { DestroyIcon(previous); }
	return modified;
}

bool btrcWin32StatusItemSetVisible(BtrcWin32StatusItem* item, bool visible) {
	if (item == NULL) { return false; }
	item->wanted = visible;
	if (visible == item->shown) { return true; }
	if (visible) {
		btrcStatusItemFillTip(item);
		return btrcStatusItemAdd(item);
	}
	Shell_NotifyIconW(NIM_DELETE, &item->nid);
	item->shown = false;
	return true;
}

bool btrcWin32StatusItemIsVisible(const BtrcWin32StatusItem* item) {
	return item != NULL && item->shown;
}

void btrcWin32StatusItemMenuBegin(BtrcWin32StatusItem* item) {
	if (item == NULL) { return; }
	btrcStatusItemMenuFree(item->pending);
	item->pending = (BtrcStatusItemMenu*)calloc(1u, sizeof(BtrcStatusItemMenu));
	item->openCount = 0;
	item->pendingFailed = item->pending == NULL;
	if (item->pending == NULL) { return; }
	item->pending->handle = CreatePopupMenu();
	if (item->pending->handle == NULL) { item->pendingFailed = true; return; }
	item->open[0] = item->pending->handle;
	item->openCount = 1;
}

static HMENU btrcStatusItemInnermost(BtrcWin32StatusItem* item) {
	if (item == NULL || item->pending == NULL || item->pendingFailed || item->openCount < 1) { return NULL; }
	return item->open[item->openCount - 1];
}

static bool btrcStatusItemAppend(BtrcWin32StatusItem* item, HMENU menu, UINT flags, UINT_PTR value, const char* title) {
	wchar_t* wide = btrcTrayUtf8ToWide(title);
	bool appended = wide != NULL && AppendMenuW(menu, flags, value, wide) != 0;
	free(wide);
	if (!appended) { item->pendingFailed = true; }
	return appended;
}

bool btrcWin32StatusItemMenuAction(BtrcWin32StatusItem* item, int id, const char* title, bool enabled, bool checked) {
	HMENU menu = btrcStatusItemInnermost(item);
	if (menu == NULL) { return false; }
	BtrcStatusItemMenu* pending = item->pending;
	if (pending->idCount >= pending->idCap) {
		int cap = pending->idCap == 0 ? 16 : pending->idCap * 2;
		int* grown = (int*)realloc(pending->ids, (size_t)cap * sizeof(int));
		if (grown == NULL) { item->pendingFailed = true; return false; }
		pending->ids = grown;
		pending->idCap = cap;
	}
	UINT flags = MF_STRING | (enabled ? MF_ENABLED : MF_GRAYED) | (checked ? MF_CHECKED : MF_UNCHECKED);
	if (!btrcStatusItemAppend(item, menu, flags, (UINT_PTR)(pending->idCount + 1), title)) { return false; }
	pending->ids[pending->idCount] = id;
	pending->idCount++;
	return true;
}

bool btrcWin32StatusItemMenuSeparator(BtrcWin32StatusItem* item) {
	HMENU menu = btrcStatusItemInnermost(item);
	if (menu == NULL) { return false; }
	if (AppendMenuW(menu, MF_SEPARATOR, 0u, NULL) == 0) { item->pendingFailed = true; return false; }
	return true;
}

bool btrcWin32StatusItemMenuOpenSubmenu(BtrcWin32StatusItem* item, const char* title, bool enabled) {
	HMENU menu = btrcStatusItemInnermost(item);
	if (menu == NULL) { return false; }
	if (item->openCount >= BTRC_STATUS_ITEM_DEPTH) { item->pendingFailed = true; return false; }
	HMENU submenu = CreatePopupMenu();
	if (submenu == NULL) { item->pendingFailed = true; return false; }
	if (!btrcStatusItemAppend(item, menu, MF_POPUP | MF_STRING | (enabled ? MF_ENABLED : MF_GRAYED), (UINT_PTR)submenu, title)) {
		DestroyMenu(submenu);
		return false;
	}
	item->open[item->openCount] = submenu;
	item->openCount++;
	return true;
}

bool btrcWin32StatusItemMenuCloseSubmenu(BtrcWin32StatusItem* item) {
	if (btrcStatusItemInnermost(item) == NULL) { return false; }
	if (item->openCount < 2) { item->pendingFailed = true; return false; }
	item->openCount--;
	return true;
}

/* The menu a popup is tracking stays alive until the popup returns; any other can go now. */
static void btrcStatusItemInstall(BtrcWin32StatusItem* item, BtrcStatusItemMenu* menu) {
	BtrcStatusItemMenu* previous = item->menu;
	item->menu = menu;
	if (previous != NULL && previous != item->tracked) { btrcStatusItemMenuFree(previous); }
}

bool btrcWin32StatusItemMenuCommit(BtrcWin32StatusItem* item) {
	if (item == NULL || item->pending == NULL) { return false; }
	BtrcStatusItemMenu* pending = item->pending;
	bool complete = !item->pendingFailed && item->openCount == 1;
	item->pending = NULL;
	item->openCount = 0;
	item->pendingFailed = false;
	if (!complete) { btrcStatusItemMenuFree(pending); return false; }
	btrcStatusItemInstall(item, pending);
	return true;
}

void btrcWin32StatusItemMenuDiscard(BtrcWin32StatusItem* item) {
	if (item == NULL) { return; }
	btrcStatusItemMenuFree(item->pending);
	item->pending = NULL;
	item->openCount = 0;
	item->pendingFailed = false;
}

void btrcWin32StatusItemMenuClear(BtrcWin32StatusItem* item) {
	if (item == NULL) { return; }
	btrcWin32StatusItemMenuDiscard(item);
	btrcStatusItemInstall(item, NULL);
}

static BtrcStatusItemRow* btrcStatusItemAddRow(BtrcWin32StatusItem* item, int kind) {
	if (item->rowCount >= item->rowCap) {
		int cap = item->rowCap == 0 ? 32 : item->rowCap * 2;
		BtrcStatusItemRow* grown = (BtrcStatusItemRow*)realloc(item->rows, (size_t)cap * sizeof(BtrcStatusItemRow));
		if (grown == NULL) { return NULL; }
		item->rows = grown;
		item->rowCap = cap;
	}
	BtrcStatusItemRow* row = &item->rows[item->rowCount];
	memset(row, 0, sizeof(*row));
	row->kind = kind;
	item->rowCount++;
	return row;
}

/* One row of `menu` as the system holds it. `title` receives a new wide string, or NULL
 * for a separator. */
static bool btrcStatusItemRead(HMENU menu, int position, MENUITEMINFOW* info, wchar_t** title) {
	*title = NULL;
	memset(info, 0, sizeof(*info));
	info->cbSize = sizeof(*info);
	info->fMask = MIIM_FTYPE | MIIM_STATE | MIIM_ID | MIIM_SUBMENU | MIIM_STRING;
	if (!GetMenuItemInfoW(menu, (UINT)position, TRUE, info)) { return false; }
	if ((info->fType & MFT_SEPARATOR) != 0u) { return true; }
	UINT length = info->cch;
	wchar_t* text = (wchar_t*)calloc((size_t)length + 1u, sizeof(wchar_t));
	if (text == NULL) { return false; }
	info->fMask = MIIM_STRING;
	info->dwTypeData = text;
	info->cch = length + 1u;
	if (!GetMenuItemInfoW(menu, (UINT)position, TRUE, info)) { free(text); return false; }
	*title = text;
	return true;
}

static bool btrcStatusItemReadRows(BtrcWin32StatusItem* item, const BtrcStatusItemMenu* owner, HMENU menu, int depth) {
	int count = GetMenuItemCount(menu);
	for (int position = 0; position < count; position++) {
		MENUITEMINFOW info;
		wchar_t* title = NULL;
		if (!btrcStatusItemRead(menu, position, &info, &title)) { return false; }
		UINT type = info.fType;
		UINT state = info.fState;
		UINT command = info.wID;
		HMENU submenu = info.hSubMenu;
		if ((type & MFT_SEPARATOR) != 0u) {
			if (btrcStatusItemAddRow(item, BTRC_WIN32_STATUS_ROW_SEPARATOR) == NULL) { return false; }
			continue;
		}
		BtrcStatusItemRow* row = btrcStatusItemAddRow(item, submenu != NULL ? BTRC_WIN32_STATUS_ROW_OPEN_SUBMENU : BTRC_WIN32_STATUS_ROW_ACTION);
		if (row == NULL) { free(title); return false; }
		row->title = btrcTrayWideToUtf8(title);
		free(title);
		if (row->title == NULL) { return false; }
		row->enabled = (state & (MFS_GRAYED | MFS_DISABLED)) == 0u;
		row->checked = (state & MFS_CHECKED) != 0u;
		if (submenu != NULL) {
			if (depth + 1 >= BTRC_STATUS_ITEM_DEPTH || !btrcStatusItemReadRows(item, owner, submenu, depth + 1)) { return false; }
			if (btrcStatusItemAddRow(item, BTRC_WIN32_STATUS_ROW_CLOSE_SUBMENU) == NULL) { return false; }
		} else {
			row->id = (command >= 1u && command <= (UINT)owner->idCount) ? owner->ids[command - 1u] : 0;
		}
	}
	return true;
}

int btrcWin32StatusItemRowCount(BtrcWin32StatusItem* item) {
	if (item == NULL) { return 0; }
	btrcStatusItemRowsFree(item);
	if (item->menu == NULL) { return 0; }
	if (!btrcStatusItemReadRows(item, item->menu, item->menu->handle, 0)) {
		btrcStatusItemRowsFree(item);
		return -1;
	}
	return item->rowCount;
}

static const BtrcStatusItemRow* btrcStatusItemRowAt(const BtrcWin32StatusItem* item, int row) {
	return (item != NULL && row >= 0 && row < item->rowCount) ? &item->rows[row] : NULL;
}

int btrcWin32StatusItemRowKind(const BtrcWin32StatusItem* item, int row) {
	const BtrcStatusItemRow* found = btrcStatusItemRowAt(item, row);
	return found != NULL ? found->kind : -1;
}

int btrcWin32StatusItemRowId(const BtrcWin32StatusItem* item, int row) {
	const BtrcStatusItemRow* found = btrcStatusItemRowAt(item, row);
	return found != NULL ? found->id : 0;
}

bool btrcWin32StatusItemRowEnabled(const BtrcWin32StatusItem* item, int row) {
	const BtrcStatusItemRow* found = btrcStatusItemRowAt(item, row);
	return found != NULL && found->enabled;
}

bool btrcWin32StatusItemRowChecked(const BtrcWin32StatusItem* item, int row) {
	const BtrcStatusItemRow* found = btrcStatusItemRowAt(item, row);
	return found != NULL && found->checked;
}

const char* btrcWin32StatusItemRowTitle(const BtrcWin32StatusItem* item, int row) {
	const BtrcStatusItemRow* found = btrcStatusItemRowAt(item, row);
	return (found != NULL && found->title != NULL) ? found->title : "";
}

/* The command of the entry `id` when a click could reach it: 0 when it is missing, grayed,
 * or under a grayed submenu. */
static int btrcStatusItemReachable(const BtrcStatusItemMenu* owner, HMENU menu, int id, int depth) {
	int count = GetMenuItemCount(menu);
	for (int position = 0; position < count; position++) {
		MENUITEMINFOW info;
		memset(&info, 0, sizeof(info));
		info.cbSize = sizeof(info);
		info.fMask = MIIM_FTYPE | MIIM_STATE | MIIM_ID | MIIM_SUBMENU;
		if (!GetMenuItemInfoW(menu, (UINT)position, TRUE, &info) || (info.fType & MFT_SEPARATOR) != 0u) { continue; }
		bool enabled = (info.fState & (MFS_GRAYED | MFS_DISABLED)) == 0u;
		if (info.hSubMenu != NULL) {
			if (!enabled || depth + 1 >= BTRC_STATUS_ITEM_DEPTH) { continue; }
			int found = btrcStatusItemReachable(owner, info.hSubMenu, id, depth + 1);
			if (found != 0) { return found; }
		} else if (info.wID >= 1u && info.wID <= (UINT)owner->idCount && owner->ids[info.wID - 1u] == id) {
			return enabled ? (int)info.wID : 0;
		}
	}
	return 0;
}

bool btrcWin32StatusItemPerform(BtrcWin32StatusItem* item, int id) {
	if (item == NULL || item->menu == NULL || item->closing) { return false; }
	int command = btrcStatusItemReachable(item->menu, item->menu->handle, id, 0);
	if (command == 0) { return false; }
	SendMessageW(item->hwnd, BTRC_STATUS_ITEM_CHOOSE, (WPARAM)command, 0);
	return true;
}
