#include "Windows/Win32ShimPrivate.h"
#include "Shim/Menu.h"
#include <assert.h>
#include <stdio.h>

static bool tryInject(POINTER_FLAGS flags, POINT origin, bool withArea, DWORD *outErr) {
    POINTER_TOUCH_INFO contacts[2] = {0};
    for (unsigned i = 0; i < 2; i++) {
        contacts[i].pointerInfo.pointerType = PT_TOUCH;
        contacts[i].pointerInfo.pointerId = i;
        contacts[i].pointerInfo.pointerFlags = flags;
        contacts[i].pointerInfo.ptPixelLocation = (POINT){origin.x + 40 + (LONG)i*40, origin.y + 40};
        contacts[i].touchFlags = TOUCH_FLAG_NONE;
        if (withArea) {
            contacts[i].touchMask = TOUCH_MASK_CONTACTAREA;
            POINT p = contacts[i].pointerInfo.ptPixelLocation;
            contacts[i].rcContact = (RECT){p.x-2,p.y-2,p.x+2,p.y+2};
        } else {
            contacts[i].touchMask = TOUCH_MASK_NONE;
        }
    }
    DWORD err = 0;
    for (int attempt = 0; attempt < 25; attempt++) {
        if (InjectTouchInput(2, contacts)) return true;
        err = GetLastError();
        if (err != ERROR_NOT_READY && err != ERROR_DEVICE_NOT_CONNECTED && err != ERROR_TIMEOUT) break;
        Sleep(25);
    }
    if (outErr) *outErr = err;
    return false;
}

static void failInject(POINTER_FLAGS flags, POINT origin, const char *label, DWORD err, ULONGLONG elapsedMs) {
    DWORD session = 0;
    ProcessIdToSessionId(GetCurrentProcessId(), &session);
    HDESK input = OpenInputDesktop(0, FALSE, GENERIC_READ);
    wchar_t desktop[64] = L"(none)";
    DWORD needed = 0;
    if (input) {
        GetUserObjectInformationW(input, UOI_NAME, desktop, sizeof desktop, &needed);
        CloseDesktop(input);
    }
    fprintf(stderr, "InjectTouchInput(%s, flags=0x%lx) failed: err=%lu elapsed=%llums origin=(%ld,%ld) screen=(%d,%d) session=%lu desktop=%ls\n",
        label, (unsigned long)flags, (unsigned long)err, (unsigned long long)elapsedMs, (long)origin.x, (long)origin.y,
        GetSystemMetrics(SM_CXSCREEN), GetSystemMetrics(SM_CYSCREEN), (unsigned long)session, desktop);
    assert(false && "InjectTouchInput(2, contacts)");
}

static void inject(POINTER_FLAGS flags, POINT origin, const char *label, bool withArea, ULONGLONG startTick) {
    DWORD err = 0;
    if (tryInject(flags, origin, withArea, &err)) return;
    failInject(flags, origin, label, err, GetTickCount64() - startTick);
}

static void touches(unsigned phase, POINT origin, bool keepAlive) {
    unsigned seen = 0;
    ULONGLONG deadline = GetTickCount64() + 3000;
    ULONGLONG lastKeepAlive = GetTickCount64();
    while (seen < 2 && GetTickCount64() < deadline) {
        BtrcShimEvent event;
        if (btrcShimWaitEvent(&event, 10) && event.type == BTRC_SHIM_EVENT_TOUCH && event.touchPhase == phase) {
            assert(event.touchKind == BTRC_SHIM_TOUCH_DIRECT);
            assert(event.x > 0 && event.y > 0 && event.touchWidth > 0 && event.touchHeight > 0);
            assert(event.touchRemaining <= 1);
            seen++;
        }
        /* Windows auto-cancels idle injected touch contacts if no update frame
         * arrives within ~500 ms. Keep contacts alive on loaded CI runners. */
        if (keepAlive && seen < 2 && GetTickCount64() - lastKeepAlive >= 80) {
            DWORD ignored = 0;
            tryInject(POINTER_FLAG_UPDATE | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT, origin, true, &ignored);
            lastKeepAlive = GetTickCount64();
        }
    }
    if (seen != 2) {
        fprintf(stderr, "touches(phase=%u) failed: seen=%u origin=(%ld,%ld)\n", phase, seen, (long)origin.x, (long)origin.y);
    }
    assert(seen == 2);
}

int main(void) {
    assert(btrcShimInit());
    BtrcShimMenu *tree = btrcShimMenuCreate(41,true);
    assert(tree);
    assert(btrcShimMenuAdd(tree,0,BTRC_MENU_SUBMENU,0,"File",true,false,"",0,"") == 1);
    assert(btrcShimMenuAdd(tree,1,BTRC_MENU_ACTION,90000,"Save & Keep",true,true,"S",BTRC_SHIM_MOD_CTRL,"Ctrl+S"));
    assert(btrcShimMenuAdd(tree,1,BTRC_MENU_SEPARATOR,0,"",false,false,"",0,""));
    assert(btrcShimMenuAdd(tree,1,BTRC_MENU_ACTION,2,"Unavailable",false,false,"",0,""));
    assert(btrcShimMenuPresent(tree,NULL,0,0));
    BtrcShimWindow *window = btrcShimWindowCreate("Menu and contacts",320,240);
    assert(window);
    btrcShimWindowShow(window);
    HMENU root = GetMenu(window->handle), file = GetSubMenu(root,0);
    assert(root && file && GetMenuItemCount(file) == 3);
    assert(GetMenuState(file,0,MF_BYPOSITION) & MF_CHECKED);
    assert(GetMenuState(file,1,MF_BYPOSITION) & MF_SEPARATOR);
    assert(GetMenuState(file,2,MF_BYPOSITION) & (MF_DISABLED | MF_GRAYED));
    SendMessageW(window->handle,WM_MENUCOMMAND,0,(LPARAM)file);
    BtrcShimEvent event;
    bool chosen = false;
    while (btrcShimPollEvent(&event)) if (event.type == BTRC_SHIM_EVENT_MENU_CHOSEN) {
        assert(event.data1 == 41 && event.data2 == 90000);
        chosen = true;
    }
    assert(chosen);
    btrcShimMenuDestroy(tree);
    assert(!GetMenu(window->handle));
    SetWindowPos(window->handle, HWND_TOPMOST, 40, 40, 0, 0, SWP_NOSIZE | SWP_SHOWWINDOW);
    SetForegroundWindow(window->handle);
    UpdateWindow(window->handle);
    for (int settle = 0; settle < 5; settle++) {
        while (btrcShimPollEvent(&event)) {}
        Sleep(20);
    }
    assert(InitializeTouchInjection(4,TOUCH_FEEDBACK_NONE));
    Sleep(50);
    POINT origin = {0,0};
    assert(ClientToScreen(window->handle,&origin));
    ULONGLONG startTick = GetTickCount64();
    inject(POINTER_FLAG_DOWN | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT, origin, "down", true, startTick);
    touches(BTRC_SHIM_TOUCH_BEGAN, origin, true);
    Sleep(20);
    inject(POINTER_FLAG_UPDATE | POINTER_FLAG_INRANGE | POINTER_FLAG_INCONTACT, origin, "update", true, startTick);
    Sleep(20);
    DWORD upErr = 0;
    if (!tryInject(POINTER_FLAG_UP, origin, false, &upErr)) {
        if (!tryInject(POINTER_FLAG_UP | POINTER_FLAG_INRANGE, origin, false, &upErr)) {
            failInject(POINTER_FLAG_UP, origin, "up", upErr, GetTickCount64() - startTick);
        }
        Sleep(20);
        inject(POINTER_FLAG_UPDATE, origin, "hover-end", false, startTick);
    }
    touches(BTRC_SHIM_TOUCH_ENDED, origin, false);
    btrcShimWindowDestroy(window);
    puts("PASS Windows menus and two contacts");
    return 0;
}
