/* Real input on Windows: SendInput, which the system delivers as it does a
 * person's mouse and keyboard, to whatever window is under the pointer or
 * has the keyboard. The probe also does a person's part of bringing a
 * window to the front, and asks it to close the way its title bar does. */
#include "../shim/RealInput.h"
#include "../ConformanceProbe.h"

#ifndef UNICODE
#define UNICODE
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

static HWND titled(const char *title) {
    int length = MultiByteToWideChar(CP_UTF8, 0, title, -1, NULL, 0);
    wchar_t *wide = length > 0 ? malloc((size_t)length * sizeof *wide) : NULL;
    HWND window = NULL;
    if (wide && MultiByteToWideChar(CP_UTF8, 0, title, -1, wide, length) > 0) { window = FindWindowW(L"BtrcShimWindow", wide); }
    free(wide);
    return window && IsWindowVisible(window) ? window : NULL;
}

static bool send(INPUT *inputs, UINT count) { return SendInput(count, inputs, sizeof *inputs) == count; }

/* Absolute positions are in 65536ths of the primary screen. */
static bool win32Move(double x, double y) {
    int width = GetSystemMetrics(SM_CXSCREEN);
    int height = GetSystemMetrics(SM_CYSCREEN);
    INPUT input;
    memset(&input, 0, sizeof input);
    input.type = INPUT_MOUSE;
    input.mi.dx = (LONG)(x * 65535.0 / (double)(width > 1 ? width - 1 : 1) + 0.5);
    input.mi.dy = (LONG)(y * 65535.0 / (double)(height > 1 ? height - 1 : 1) + 0.5);
    input.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE;
    return send(&input, 1);
}

static bool win32Button(bool down) {
    INPUT input;
    memset(&input, 0, sizeof input);
    input.type = INPUT_MOUSE;
    input.mi.dwFlags = down ? MOUSEEVENTF_LEFTDOWN : MOUSEEVENTF_LEFTUP;
    return send(&input, 1);
}

static bool win32Wheel(double deltaX, double deltaY) {
    INPUT inputs[2];
    UINT count = 0;
    memset(inputs, 0, sizeof inputs);
    if (deltaY != 0.0) {
        inputs[count].type = INPUT_MOUSE;
        inputs[count].mi.dwFlags = MOUSEEVENTF_WHEEL;
        inputs[count].mi.mouseData = (DWORD)(LONG)(deltaY * WHEEL_DELTA);
        count++;
    }
    if (deltaX != 0.0) {
        inputs[count].type = INPUT_MOUSE;
        inputs[count].mi.dwFlags = MOUSEEVENTF_HWHEEL;
        inputs[count].mi.mouseData = (DWORD)(LONG)(deltaX * WHEEL_DELTA);
        count++;
    }
    return count == 0 || send(inputs, count);
}

static void stroke(INPUT *input, WORD key, bool down) {
    memset(input, 0, sizeof *input);
    input->type = INPUT_KEYBOARD;
    input->ki.wVk = key;
    input->ki.wScan = (WORD)MapVirtualKeyW(key, MAPVK_VK_TO_VSC);
    /* The arrows share their scan codes with the number pad. */
    bool extended = key == VK_LEFT || key == VK_RIGHT || key == VK_UP || key == VK_DOWN;
    input->ki.dwFlags = (down ? 0u : KEYEVENTF_KEYUP) | (extended ? KEYEVENTF_EXTENDEDKEY : 0u);
}

static bool tap(WORD key, bool control) {
    INPUT inputs[4];
    UINT count = 0;
    if (control) { stroke(&inputs[count++], VK_CONTROL, true); }
    stroke(&inputs[count++], key, true);
    stroke(&inputs[count++], key, false);
    if (control) { stroke(&inputs[count++], VK_CONTROL, false); }
    return send(inputs, count);
}

/* Each UTF-16 unit is typed as itself: no layout has every character. */
static bool win32Text(const char *text, void (*typed)(void)) {
    int length = MultiByteToWideChar(CP_UTF8, MB_ERR_INVALID_CHARS, text, -1, NULL, 0);
    wchar_t *wide = length > 0 ? malloc((size_t)length * sizeof *wide) : NULL;
    bool sent = wide && MultiByteToWideChar(CP_UTF8, 0, text, -1, wide, length) > 0;
    for (int index = 0; sent && wide[index]; index++) {
        INPUT inputs[2];
        memset(inputs, 0, sizeof inputs);
        inputs[0].type = INPUT_KEYBOARD;
        inputs[0].ki.wScan = wide[index];
        inputs[0].ki.dwFlags = KEYEVENTF_UNICODE;
        inputs[1] = inputs[0];
        inputs[1].ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP;
        sent = send(inputs, 2);
        typed();
    }
    free(wide);
    return sent;
}

/* BTRC_CONFORMANCE_TRACE=1 says on stderr why a window could not be brought
 * to the front, for a host that cannot be watched. */
static void explain(HWND window, UINT sent) {
    const char *wanted = getenv("BTRC_CONFORMANCE_TRACE");
    if (!wanted || strcmp(wanted, "1") != 0) { return; }
    HWND front = GetForegroundWindow();
    wchar_t name[64] = L"";
    wchar_t desktop[64] = L"";
    DWORD session = 0;
    DWORD needed = 0;
    HDESK input = OpenInputDesktop(0, FALSE, GENERIC_READ);
    if (front) { GetClassNameW(front, name, 64); }
    if (input) { GetUserObjectInformationW(input, UOI_NAME, desktop, sizeof desktop, &needed); CloseDesktop(input); }
    ProcessIdToSessionId(GetCurrentProcessId(), &session);
    fprintf(stderr, "probe: wanted window %p in front, found %p (%ls); keys sent %u of 2, last error %lu; session %lu, input desktop %ls\n",
        (void *)window, (void *)front, name, sent, (unsigned long)GetLastError(), (unsigned long)session, input ? desktop : L"(none)");
}

/* A click on a window's title bar, in its left half: what a person does to a
 * window they want in front. It reaches nothing in the window's content. */
static void clickTitle(HWND window) {
    static DWORD last;
    RECT frame;
    DWORD now = GetTickCount();
    /* Two clicks in one place inside the double-click time would maximize it. */
    if (last != 0 && now - last < 2000u) { return; }
    if (!GetWindowRect(window, &frame) || frame.right - frame.left < 120) { return; }
    last = now;
    win32Move((double)(frame.left + (frame.right - frame.left) / 3), (double)(frame.top + 12));
    win32Button(true);
    win32Button(false);
}

/* The system lets a process bring its own window to the front only after
 * input reached it; a tap of Alt is the least input that counts. Where that
 * is not enough, the thread joins the input of the one that has the front,
 * which is allowed to hand it over. A shell surface that will not (the Start
 * menu, the search box, a first-run panel: a host that was just started may
 * have one open) is dismissed as a person dismisses it, with Escape and then
 * a click on the window wanted. */
static bool toFront(HWND window) {
    if (GetForegroundWindow() == window) { return true; }
    INPUT inputs[2];
    stroke(&inputs[0], VK_MENU, true);
    stroke(&inputs[1], VK_MENU, false);
    UINT sent = SendInput(2, inputs, sizeof *inputs);
    if (IsIconic(window)) { ShowWindow(window, SW_RESTORE); }
    for (int attempt = 0; attempt < 2; attempt++) {
        HWND front = GetForegroundWindow();
        DWORD other = front ? GetWindowThreadProcessId(front, NULL) : 0;
        DWORD self = GetCurrentThreadId();
        bool joined = other != 0 && other != self && AttachThreadInput(self, other, TRUE);
        BringWindowToTop(window);
        SetForegroundWindow(window);
        if (joined) { AttachThreadInput(self, other, FALSE); }
        if (GetForegroundWindow() == window) { return true; }
        if (attempt == 0) {
            tap(VK_ESCAPE, false);
            Sleep(120);
        }
    }
    clickTitle(window);
    Sleep(120);
    if (GetForegroundWindow() == window) { return true; }
    explain(window, sent);
    return false;
}

static bool win32Activate(const char *title) {
    HWND window = titled(title);
    return window && toFront(window);
}

/* The modal the program has open: its topmost window, other than the
 * program's own, that takes input, has a title bar, and is either owned or a
 * standard system dialog (#32770, which an STA worker-thread file/folder
 * picker shows unowned to avoid cross-thread owner deadlocks). The window an
 * owner names as its enabled popup will not do: a tooltip the modal shows
 * while the pointer rests on one of its buttons is one too, and a key sent
 * to a tooltip dismisses nothing. */
static BOOL CALLBACK owning(HWND window, LPARAM found) {
    DWORD process = 0;
    wchar_t name[32] = L"";
    GetWindowThreadProcessId(window, &process);
    if (process != GetCurrentProcessId() || !IsWindowVisible(window) || !IsWindowEnabled(window)) { return TRUE; }
    if (!GetClassNameW(window, name, 32) || wcscmp(name, L"BtrcShimWindow") == 0) { return TRUE; }
    if ((GetWindowLongPtrW(window, GWL_STYLE) & WS_CAPTION) != WS_CAPTION) { return TRUE; }
    if (GetWindow(window, GW_OWNER) == NULL && wcscmp(name, L"#32770") != 0) { return TRUE; }
    *(HWND *)found = window;
    return FALSE;
}

static bool traced(void) {
    const char *wanted = getenv("BTRC_CONFORMANCE_TRACE");
    return wanted && strcmp(wanted, "1") == 0;
}

/* BTRC_CONFORMANCE_TRACE=1: what a press to a modal is about to meet. */
static void describe(const char *what, HWND window) {
    wchar_t name[64] = L"";
    wchar_t title[64] = L"";
    DWORD process = 0;
    if (window) {
        GetClassNameW(window, name, 64);
        GetWindowTextW(window, title, 64);
        GetWindowThreadProcessId(window, &process);
    }
    fprintf(stderr, " %s %p [%ls] '%ls'%s%s%s;", what, (void *)window, name, title,
        window && process == GetCurrentProcessId() ? " ours" : "",
        window && !IsWindowVisible(window) ? " hidden" : "", window && !IsWindowEnabled(window) ? " disabled" : "");
}

static bool win32Key(int key) {
    if (traced() && (key == CONFORMANCE_KEY_RETURN || key == CONFORMANCE_KEY_ESCAPE || key == CONFORMANCE_KEY_SELECT_ALL)) {
        GUITHREADINFO thread = { .cbSize = sizeof thread };
        if (GetGUIThreadInfo(0, &thread)) {
            DWORD process = 0;
            wchar_t focusClass[64] = L"";
            if (thread.hwndFocus) {
                GetWindowThreadProcessId(thread.hwndFocus, &process);
                GetClassNameW(thread.hwndFocus, focusClass, 64);
            }
            fprintf(stderr, "probe: key %d;", key);
            describe("foreground", thread.hwndActive);
            fprintf(stderr, " focus %p [%ls] process %lu", (void *)thread.hwndFocus, focusClass, (unsigned long)process);
            if (process == GetCurrentProcessId() && _wcsicmp(focusClass, L"Edit") == 0) {
                fprintf(stderr, " length %d", GetWindowTextLengthW(thread.hwndFocus));
            }
            fputc('\n', stderr);
        }
    }
    switch (key) {
    case CONFORMANCE_KEY_RETURN: return tap(VK_RETURN, false);
    case CONFORMANCE_KEY_ESCAPE: return tap(VK_ESCAPE, false);
    case CONFORMANCE_KEY_TAB: return tap(VK_TAB, false);
    case CONFORMANCE_KEY_LEFT: return tap(VK_LEFT, false);
    case CONFORMANCE_KEY_RIGHT: return tap(VK_RIGHT, false);
    case CONFORMANCE_KEY_UP: return tap(VK_UP, false);
    case CONFORMANCE_KEY_DOWN: return tap(VK_DOWN, false);
    case CONFORMANCE_KEY_BACKSPACE: return tap(VK_BACK, false);
    case CONFORMANCE_KEY_SELECT_ALL: return tap('A', true);
    default: return false;
    }
}

/* A modal a program opens while it is not the foreground program does not
 * get the keyboard: bring it to the front as a person's click would. */
static bool win32Front(void) {
    HWND modal = NULL;
    EnumWindows(owning, (LPARAM)&modal);
    if (traced()) {
        HWND front = GetForegroundWindow();
        GUITHREADINFO threads = { .cbSize = sizeof threads };
        fprintf(stderr, "probe:");
        describe("modal", modal);
        describe("foreground", front);
        if (front && GetGUIThreadInfo(GetWindowThreadProcessId(front, NULL), &threads)) {
            describe("focus", threads.hwndFocus);
            fprintf(stderr, "%s", threads.flags & (GUI_INMENUMODE | GUI_SYSTEMMENUMODE | GUI_POPUPMENUMODE) ? " in a menu;" : "");
        }
        fprintf(stderr, "\n");
    }
    return modal && toFront(modal);
}

/* The top-level window at a screen position, when another program's. */
static bool win32Covered(double x, double y, char *name, int size) {
    POINT point = { (LONG)x, (LONG)y };
    HWND under = WindowFromPoint(point);
    HWND top = under ? GetAncestor(under, GA_ROOT) : NULL;
    DWORD process = 0;
    if (!top) { return false; }
    GetWindowThreadProcessId(top, &process);
    if (process == GetCurrentProcessId()) { return false; }
    wchar_t kind[64] = L"";
    wchar_t title[64] = L"";
    GetClassNameW(top, kind, 64);
    GetWindowTextW(top, title, 64);
    snprintf(name, (size_t)size, "[%ls] '%ls' process %lu", kind, title, (unsigned long)process);
    return true;
}

static bool win32Close(const char *title) {
    HWND window = titled(title);
    return window && PostMessageW(window, WM_CLOSE, 0, 0);
}

static bool win32Origin(const char *title, double *x, double *y) {
    HWND window = titled(title);
    POINT origin = {0, 0};
    if (!window || !ClientToScreen(window, &origin)) { return false; }
    *x = origin.x;
    *y = origin.y;
    return true;
}

static void win32Extent(double *width, double *height) {
    *width = GetSystemMetrics(SM_CXSCREEN);
    *height = GetSystemMetrics(SM_CYSCREEN);
}

/* A window has the size it asks for. */
static bool win32FillsScreen(void) { return false; }

static const RealInput win32Input = {
    .move = win32Move, .button = win32Button, .wheel = win32Wheel, .key = win32Key, .text = win32Text,
    .activate = win32Activate, .close = win32Close, .origin = win32Origin, .extent = win32Extent,
    .fillsScreen = win32FillsScreen, .front = win32Front, .covered = win32Covered,
};

/* Input needs a desktop to arrive on: a session without one has none. */
const RealInput *realInputWin32(void) { return GetDesktopWindow() && GetSystemMetrics(SM_CXSCREEN) > 0 ? &win32Input : NULL; }
