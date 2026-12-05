#include "Windows/Win32ShimPrivate.h"
#include "Shim/Menu.h"
#include <assert.h>
#include <stdio.h>
#include <string.h>

typedef HANDLE (WINAPI *CreateSynthFn)(POINTER_INPUT_TYPE, ULONG, POINTER_FEEDBACK_MODE);
typedef BOOL (WINAPI *InjectSynthFn)(HANDLE, const POINTER_TYPE_INFO *, UINT32);
typedef void (WINAPI *DestroySynthFn)(HANDLE);

typedef struct TouchInjector {
    CreateSynthFn createSynth;
    InjectSynthFn injectSynth;
    DestroySynthFn destroySynth;
    HANDLE synth;
    bool useSynth;
    bool legacyReady;
} TouchInjector;

static void injectorInit(TouchInjector *inj) {
    memset(inj, 0, sizeof *inj);
    HMODULE user = GetModuleHandleW(L"user32.dll");
    if (user) {
        FARPROC c = GetProcAddress(user, "CreateSyntheticPointerDevice");
        FARPROC i = GetProcAddress(user, "InjectSyntheticPointerInput");
        FARPROC d = GetProcAddress(user, "DestroySyntheticPointerDevice");
        if (c && i && d) {
            memcpy(&inj->createSynth, &c, sizeof inj->createSynth);
            memcpy(&inj->injectSynth, &i, sizeof inj->injectSynth);
            memcpy(&inj->destroySynth, &d, sizeof inj->destroySynth);
        }
    }
    if (inj->createSynth) {
        inj->synth = inj->createSynth(PT_TOUCH, 4, POINTER_FEEDBACK_NONE);
        if (inj->synth) {
            inj->useSynth = true;
            return;
        }
    }
    assert(InitializeTouchInjection(4, TOUCH_FEEDBACK_NONE));
    inj->legacyReady = true;
}

static bool injectorSwitchToLegacy(TouchInjector *inj) {
    if (!inj->useSynth) return false;
    if (inj->synth && inj->destroySynth) {
        inj->destroySynth(inj->synth);
        inj->synth = NULL;
    }
    inj->useSynth = false;
    if (!inj->legacyReady) {
        if (!InitializeTouchInjection(4, TOUCH_FEEDBACK_NONE)) return false;
        inj->legacyReady = true;
    }
    return true;
}

static void injectorClose(TouchInjector *inj) {
    if (inj->synth && inj->destroySynth) {
        inj->destroySynth(inj->synth);
        inj->synth = NULL;
    }
}

static void buildContacts(POINTER_TOUCH_INFO contacts[2], POINTER_FLAGS flags, POINT origin, bool withArea) {
    memset(contacts, 0, 2 * sizeof contacts[0]);
    for (unsigned i = 0; i < 2; i++) {
        contacts[i].pointerInfo.pointerType = PT_TOUCH;
        contacts[i].pointerInfo.pointerId = i;
        contacts[i].pointerInfo.pointerFlags = flags;
        contacts[i].pointerInfo.ptPixelLocation = (POINT){origin.x + 40 + (LONG)i * 40, origin.y + 40};
        contacts[i].touchFlags = TOUCH_FLAG_NONE;
        if (withArea) {
            contacts[i].touchMask = TOUCH_MASK_CONTACTAREA | TOUCH_MASK_PRESSURE;
            POINT p = contacts[i].pointerInfo.ptPixelLocation;
            contacts[i].rcContact = (RECT){p.x - 2, p.y - 2, p.x + 2, p.y + 2};
            contacts[i].pressure = 512;
        } else {
            contacts[i].touchMask = TOUCH_MASK_NONE;
        }
    }
}

static bool tryInject(TouchInjector *inj, POINTER_FLAGS flags, POINT origin, bool withArea, DWORD *outErr) {
    POINTER_TOUCH_INFO contacts[2];
    buildContacts(contacts, flags, origin, withArea);
    POINTER_TYPE_INFO items[2];
    if (inj->useSynth) {
        memset(items, 0, sizeof items);
        for (unsigned i = 0; i < 2; i++) {
            items[i].type = PT_TOUCH;
            items[i].touchInfo = contacts[i];
        }
    }
    DWORD err = 0;
    for (int attempt = 0; attempt < 25; attempt++) {
        BOOL ok = inj->useSynth ? inj->injectSynth(inj->synth, items, 2) : InjectTouchInput(2, contacts);
        if (ok) return true;
        err = GetLastError();
        if (err != ERROR_NOT_READY && err != ERROR_DEVICE_NOT_CONNECTED && err != ERROR_TIMEOUT) break;
        Sleep(25);
    }
    if (outErr) *outErr = err;
    return false;
}

static bool isCoreWindow(HWND w) {
    if (!w) return false;
    wchar_t cls[64] = L"";
    return GetClassNameW(w, cls, 64) > 0 && wcscmp(cls, L"Windows.UI.Core.CoreWindow") == 0;
}

static void describeWindow(const char *tag, HWND w) {
    wchar_t cls[64] = L"";
    wchar_t exe[MAX_PATH] = L"";
    const wchar_t *base = L"";
    DWORD pid = 0;
    RECT rc = {0, 0, 0, 0};
    if (w) {
        GetClassNameW(w, cls, 64);
        GetWindowThreadProcessId(w, &pid);
        GetWindowRect(w, &rc);
        if (pid) {
            HANDLE proc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, FALSE, pid);
            if (proc) {
                DWORD len = MAX_PATH;
                if (QueryFullProcessImageNameW(proc, 0, exe, &len)) {
                    const wchar_t *slash = wcsrchr(exe, L'\\');
                    base = slash ? slash + 1 : exe;
                }
                CloseHandle(proc);
            }
        }
    }
    fprintf(stderr, " %s=%p[%ls exe=%ls pid=%lu rect=(%ld,%ld,%ld,%ld)]", tag, (void *)w, cls, base, (unsigned long)pid,
        (long)rc.left, (long)rc.top, (long)rc.right, (long)rc.bottom);
}

static void failInject(TouchInjector *inj, POINTER_FLAGS flags, POINT origin, const char *label, DWORD err, ULONGLONG elapsedMs) {
    DWORD session = 0;
    ProcessIdToSessionId(GetCurrentProcessId(), &session);
    HDESK input = OpenInputDesktop(0, FALSE, GENERIC_READ);
    wchar_t desktop[64] = L"(none)";
    DWORD needed = 0;
    if (input) {
        GetUserObjectInformationW(input, UOI_NAME, desktop, sizeof desktop, &needed);
        CloseDesktop(input);
    }
    fprintf(stderr, "Inject(%s, mode=%s, flags=0x%lx) failed: err=%lu elapsed=%llums origin=(%ld,%ld) screen=(%d,%d) session=%lu desktop=%ls\n",
        label, inj->useSynth ? "synth" : "legacy", (unsigned long)flags, (unsigned long)err, (unsigned long long)elapsedMs,
        (long)origin.x, (long)origin.y, GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN), (unsigned long)session, desktop);
    fflush(stderr);
    assert(false && "touch injection failed");
}

static void inject(TouchInjector *inj, POINTER_FLAGS flags, POINT origin, const char *label, bool withArea, ULONGLONG startTick) {
    DWORD err = 0;
    if (tryInject(inj, flags, origin, withArea, &err)) return;
    failInject(inj, flags, origin, label, err, GetTickCount64() - startTick);
}

static void tapKey(WORD vk) {
    INPUT inputs[2];
    memset(inputs, 0, sizeof inputs);
    inputs[0].type = INPUT_KEYBOARD;
    inputs[0].ki.wVk = vk;
    inputs[1].type = INPUT_KEYBOARD;
    inputs[1].ki.wVk = vk;
    inputs[1].ki.dwFlags = KEYEVENTF_KEYUP;
    SendInput(2, inputs, sizeof inputs[0]);
}

static bool isWindowExposedAndFront(HWND window, HWND *outUnderRoot) {
    POINT origin = {0, 0};
    HWND root = NULL;
    if (ClientToScreen(window, &origin)) {
        HWND under = WindowFromPoint((POINT){origin.x + 40, origin.y + 40});
        root = under ? GetAncestor(under, GA_ROOT) : NULL;
    }
    if (outUnderRoot) *outUnderRoot = root;
    return root == window && GetForegroundWindow() == window;
}

static void pumpSettle(void) {
    BtrcShimEvent ev;
    for (int settle = 0; settle < 5; settle++) {
        while (btrcShimPollEvent(&ev)) {}
        Sleep(20);
    }
}

static void bringToFront(HWND window) {
    int screenW = GetSystemMetrics(SM_CXSCREEN);
    int screenH = GetSystemMetrics(SM_CYSCREEN);
    int left = screenW > 400 ? (screenW - 340) / 2 : 40;
    int top = screenH > 320 ? (screenH - 280) / 2 : 40;
    SetWindowPos(window, HWND_TOPMOST, left, top, 0, 0, SWP_NOSIZE | SWP_SHOWWINDOW);
    BringWindowToTop(window);
    SetForegroundWindow(window);
    UpdateWindow(window);
    pumpSettle();
    HWND underRoot = NULL;
    if (isWindowExposedAndFront(window, &underRoot)) return;
    /* A Windows 11 CoreWindow shell overlay (sign-in panel, Start, Search) sits
     * above HWND_TOPMOST. Only dismiss/activate when another window holds the
     * foreground or covers our client area so VK_MENU never hits our window. */
    for (int attempt = 0; attempt < 3; attempt++) {
        HWND front = GetForegroundWindow();
        if (underRoot && underRoot != window && isCoreWindow(underRoot)) {
            PostMessageW(underRoot, WM_CLOSE, 0, 0);
        }
        if (front && front != window && front != underRoot && isCoreWindow(front)) {
            PostMessageW(front, WM_CLOSE, 0, 0);
        }
        if (GetForegroundWindow() != window) {
            tapKey(VK_ESCAPE);
            Sleep(120);
        }
        front = GetForegroundWindow();
        if (front != window) {
            tapKey(VK_MENU);
            DWORD other = front ? GetWindowThreadProcessId(front, NULL) : 0;
            DWORD self = GetCurrentThreadId();
            bool joined = other != 0 && other != self && AttachThreadInput(self, other, TRUE);
            SetWindowPos(window, HWND_TOPMOST, left, top, 0, 0, SWP_NOSIZE | SWP_SHOWWINDOW);
            BringWindowToTop(window);
            SetForegroundWindow(window);
            if (joined) AttachThreadInput(self, other, FALSE);
        } else {
            SetWindowPos(window, HWND_TOPMOST, left, top, 0, 0, SWP_NOSIZE | SWP_SHOWWINDOW);
            BringWindowToTop(window);
        }
        UpdateWindow(window);
        pumpSettle();
        if (isWindowExposedAndFront(window, &underRoot)) return;
        Sleep(100);
    }
}

static unsigned waitTouches(TouchInjector *inj, HWND window, unsigned phase, POINT origin, bool keepAlive, ULONGLONG timeoutMs, unsigned *outOtherEvents, unsigned *outAnyTouch) {
    unsigned seen = 0;
    unsigned otherEvents = 0;
    unsigned anyTouch = 0;
    ULONGLONG deadline = GetTickCount64() + timeoutMs;
    ULONGLONG lastKeepAlive = GetTickCount64();
    while (seen < 2 && GetTickCount64() < deadline) {
        BtrcShimEvent event;
        if (btrcShimWaitEvent(&event, 10)) {
            if (event.type == BTRC_SHIM_EVENT_TOUCH) {
                anyTouch++;
                if (event.touchPhase == phase) {
                    assert(event.touchKind == BTRC_SHIM_TOUCH_DIRECT);
                    assert(event.x > 0 && event.y > 0 && event.touchWidth > 0 && event.touchHeight > 0);
                    assert(event.touchRemaining <= 1);
                    seen++;
                }
            } else {
                otherEvents++;
            }
        }
        /* Windows auto-cancels idle injected touch contacts if no update frame
         * arrives within ~500 ms. Keep contacts alive on loaded CI runners. */
        if (keepAlive && seen < 2 && GetTickCount64() - lastKeepAlive >= 80) {
            DWORD ignored = 0;
            tryInject(inj, POINTER_FLAG_UPDATE | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT, origin, true, &ignored);
            lastKeepAlive = GetTickCount64();
        }
    }
    if (outOtherEvents) *outOtherEvents = otherEvents;
    if (outAnyTouch) *outAnyTouch = anyTouch;
    (void)window;
    return seen;
}

static void logTouchFailure(TouchInjector *inj, HWND window, unsigned phase, unsigned seen, unsigned otherEvents, unsigned anyTouch, POINT origin) {
    POINT target = {origin.x + 40, origin.y + 40};
    HWND under = WindowFromPoint(target);
    HWND root = under ? GetAncestor(under, GA_ROOT) : NULL;
    fprintf(stderr, "touches(phase=%u, mode=%s) failed: seen=%u anyTouch=%u otherEvents=%u origin=(%ld,%ld) target=(%ld,%ld) screen=(%d,%d) dpi=%u selfPid=%lu",
        phase, inj->useSynth ? "synth" : "legacy", seen, anyTouch, otherEvents,
        (long)origin.x, (long)origin.y, (long)target.x, (long)target.y,
        GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN), (unsigned)GetDpiForWindow(window), (unsigned long)GetCurrentProcessId());
    describeWindow("win", window);
    describeWindow("fg", GetForegroundWindow());
    describeWindow("under", under);
    describeWindow("underRoot", root);
    fputc('\n', stderr);
    fflush(stderr);
}

int main(void) {
    assert(btrcShimInit());
    BtrcShimMenu *tree = btrcShimMenuCreate(41, true);
    assert(tree);
    assert(btrcShimMenuAdd(tree, 0, BTRC_MENU_SUBMENU, 0, "File", true, false, "", 0, "") == 1);
    assert(btrcShimMenuAdd(tree, 1, BTRC_MENU_ACTION, 90000, "Save & Keep", true, true, "S", BTRC_SHIM_MOD_CTRL, "Ctrl+S"));
    assert(btrcShimMenuAdd(tree, 1, BTRC_MENU_SEPARATOR, 0, "", false, false, "", 0, ""));
    assert(btrcShimMenuAdd(tree, 1, BTRC_MENU_ACTION, 2, "Unavailable", false, false, "", 0, ""));
    assert(btrcShimMenuPresent(tree, NULL, 0, 0));
    BtrcShimWindow *window = btrcShimWindowCreate("Menu and contacts", 320, 240);
    assert(window);
    btrcShimWindowShow(window);
    HMENU root = GetMenu(window->handle), file = GetSubMenu(root, 0);
    assert(root && file && GetMenuItemCount(file) == 3);
    assert(GetMenuState(file, 0, MF_BYPOSITION) & MF_CHECKED);
    assert(GetMenuState(file, 1, MF_BYPOSITION) & MF_SEPARATOR);
    assert(GetMenuState(file, 2, MF_BYPOSITION) & (MF_DISABLED | MF_GRAYED));
    SendMessageW(window->handle, WM_MENUCOMMAND, 0, (LPARAM)file);
    BtrcShimEvent event;
    bool chosen = false;
    while (btrcShimPollEvent(&event)) if (event.type == BTRC_SHIM_EVENT_MENU_CHOSEN) {
        assert(event.data1 == 41 && event.data2 == 90000);
        chosen = true;
    }
    assert(chosen);
    btrcShimMenuDestroy(tree);
    assert(!GetMenu(window->handle));
    bringToFront(window->handle);
    TouchInjector inj;
    injectorInit(&inj);
    for (int settle = 0; settle < 5; settle++) {
        while (btrcShimPollEvent(&event)) {}
        Sleep(20);
    }
    POINT origin = {0, 0};
    assert(ClientToScreen(window->handle, &origin));
    ULONGLONG startTick = GetTickCount64();
    inject(&inj, POINTER_FLAG_DOWN | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT, origin, "down", true, startTick);
    unsigned otherEvents = 0, anyTouch = 0;
    unsigned seen = waitTouches(&inj, window->handle, BTRC_SHIM_TOUCH_BEGAN, origin, true, 2000, &otherEvents, &anyTouch);
    if (seen != 2) {
        logTouchFailure(&inj, window->handle, BTRC_SHIM_TOUCH_BEGAN, seen, otherEvents, anyTouch, origin);
        if (injectorSwitchToLegacy(&inj)) {
            bringToFront(window->handle);
            Sleep(100);
            origin = (POINT){0, 0};
            assert(ClientToScreen(window->handle, &origin));
            startTick = GetTickCount64();
            inject(&inj, POINTER_FLAG_DOWN | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT, origin, "down-legacy", true, startTick);
            seen = waitTouches(&inj, window->handle, BTRC_SHIM_TOUCH_BEGAN, origin, true, 3000, &otherEvents, &anyTouch);
            if (seen != 2) {
                logTouchFailure(&inj, window->handle, BTRC_SHIM_TOUCH_BEGAN, seen, otherEvents, anyTouch, origin);
            }
        }
    }
    assert(seen == 2);
    Sleep(20);
    inject(&inj, POINTER_FLAG_UPDATE | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT, origin, "update", true, startTick);
    Sleep(20);
    DWORD upErr = 0;
    if (!tryInject(&inj, POINTER_FLAG_UP, origin, false, &upErr)) {
        if (!tryInject(&inj, POINTER_FLAG_UP | POINTER_FLAG_INRANGE, origin, false, &upErr)) {
            failInject(&inj, POINTER_FLAG_UP, origin, "up", upErr, GetTickCount64() - startTick);
        }
        Sleep(20);
        inject(&inj, POINTER_FLAG_UPDATE, origin, "hover-end", false, startTick);
    }
    seen = waitTouches(&inj, window->handle, BTRC_SHIM_TOUCH_ENDED, origin, false, 3000, &otherEvents, &anyTouch);
    if (seen != 2) {
        logTouchFailure(&inj, window->handle, BTRC_SHIM_TOUCH_ENDED, seen, otherEvents, anyTouch, origin);
    }
    assert(seen == 2);
    injectorClose(&inj);
    btrcShimWindowDestroy(window);
    puts("PASS Windows menus and two contacts");
    return 0;
}
