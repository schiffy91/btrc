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
