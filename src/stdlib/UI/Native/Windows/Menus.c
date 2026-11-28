#include "Win32ShimPrivate.h"
#include "../Shim/Menu.h"
#include <limits.h>
#include <wchar.h>

enum { TRACK_POPUP = WM_APP + 0x351 };
typedef struct WindowBar {
    struct WindowBar *next;
    HWND window;
    HMENU menu, original;
} WindowBar;

typedef struct {
    WindowBar *windows;
    HACCEL shortcuts;
    /* Native accelerator commands use 16-bit ids. Each slot maps to a full application id. */
    int *actions;
    unsigned *commandByRow;
    int shortcutCount;
    HMENU popup;
    HWND owner;
    POINT point;
} WinMenu;

static BtrcShimMenu *bar, *popup;

static wchar_t *displayText(const BtrcShimMenuItem *row) {
    wchar_t *title = btrcWinWide(row->title), *shortcut = btrcWinWide(row->shortcut), *result = NULL;
    if (title && shortcut) {
        size_t length = wcslen(title), suffix = wcslen(shortcut), amps = 0;
        for (size_t i = 0; i < length; i++) if (title[i] == L'&') amps++;
        result = calloc(length + amps + suffix + 2, sizeof *result);
        if (result) {
            wchar_t *to = result;
            for (const wchar_t *from = title; *from; from++) {
                if (*from == L'&') *to++ = L'&';
                *to++ = *from;
            }
            if (suffix) { *to++ = L'\t'; wcscpy(to, shortcut); }
        }
    }
    free(title); free(shortcut);
    return result;
}

static HMENU build(BtrcShimMenu *tree, int parent, int *index) {
    HMENU menu = !parent && tree->bar ? CreateMenu() : CreatePopupMenu();
    if (!menu) return NULL;
    if (tree->bar) {
        MENUINFO info = {.cbSize = sizeof info, .fMask = MIM_STYLE | MIM_MENUDATA, .dwStyle = MNS_NOTIFYBYPOS, .dwMenuData = (ULONG_PTR)tree->token};
        if (!SetMenuInfo(menu, &info)) goto failed;
    }
    while (*index < tree->count && tree->items[*index].parent == parent) {
        int rowIndex = (*index)++;
        const BtrcShimMenuItem *row = &tree->items[rowIndex];
        if (row->kind == BTRC_MENU_SEPARATOR) {
            if (!AppendMenuW(menu, MF_SEPARATOR, 0, NULL)) goto failed;
            continue;
        }
        wchar_t *text = displayText(row);
        if (!text) goto failed;
        UINT flags = MF_STRING | (row->enabled ? MF_ENABLED : MF_GRAYED) | (row->checked ? MF_CHECKED : MF_UNCHECKED);
        HMENU submenu = NULL;
        if (row->kind == BTRC_MENU_SUBMENU) {
            int position = *index;
            submenu = build(tree, position, index);
            flags |= MF_POPUP;
        }
        UINT command = tree->bar ? ((WinMenu *)tree->platform)->commandByRow[rowIndex] : (unsigned)row->id;
        BOOL ok = (row->kind != BTRC_MENU_SUBMENU || submenu) &&
            AppendMenuW(menu, flags, submenu ? (UINT_PTR)submenu : command, text);
        free(text);
        if (!ok) { if (submenu) DestroyMenu(submenu); goto failed; }
        if (tree->bar && !submenu) {
            MENUITEMINFOW info = {.cbSize = sizeof info, .fMask = MIIM_DATA, .dwItemData = (ULONG_PTR)row->id};
            if (!SetMenuItemInfoW(menu, (UINT)(GetMenuItemCount(menu)-1), TRUE, &info)) goto failed;
        }
    }
    return menu;
failed:
    DestroyMenu(menu);
    return NULL;
}

static int virtualKey(const char *key) {
    if (!*key) return 0;
    if (!key[1]) {
        SHORT code = VkKeyScanW((wchar_t)(unsigned char)*key);
        return code == -1 ? 0 : LOBYTE(code);
    }
    static const struct { const char *name; int code; } named[] = {
        {"Escape", VK_ESCAPE}, {"Enter", VK_RETURN}, {"Space", VK_SPACE}, {"Tab", VK_TAB}, {"Backspace", VK_BACK},
        {"Delete", VK_DELETE}, {"PageUp", VK_PRIOR}, {"PageDown", VK_NEXT}, {"Home", VK_HOME}, {"End", VK_END},
        {"Left", VK_LEFT}, {"Right", VK_RIGHT}, {"Up", VK_UP}, {"Down", VK_DOWN}
    };
    for (size_t i = 0; i < sizeof named / sizeof named[0]; i++) if (!strcmp(key, named[i].name)) return named[i].code;
    return 0;
}

static bool enabled(BtrcShimMenu *menu, int index) {
    for (int row = index + 1; row; row = menu->items[row-1].parent)
        if (!menu->items[row-1].enabled) return false;
    return true;
}

static bool makeShortcuts(BtrcShimMenu *tree, WinMenu *native) {
    ACCEL *entries = tree->count ? calloc((size_t)tree->count, sizeof *entries) : NULL;
    native->actions = tree->count ? calloc((size_t)tree->count, sizeof *native->actions) : NULL;
    native->commandByRow = tree->count ? calloc((size_t)tree->count, sizeof *native->commandByRow) : NULL;
    if (tree->count && (!entries || !native->actions || !native->commandByRow)) { free(entries); return false; }
    for (int i = 0; i < tree->count; i++) {
        BtrcShimMenuItem *row = &tree->items[i];
        native->commandByRow[i] = 65536u + (unsigned)i;
        int key = virtualKey(row->key);
        if (!key || row->kind != BTRC_MENU_ACTION || (row->modifiers & BTRC_SHIM_MOD_GUI) || !enabled(tree,i)) continue;
        int slot = native->shortcutCount++;
        if (slot >= USHRT_MAX) { free(entries); return false; }
        BYTE flags = FVIRTKEY | ((row->modifiers & BTRC_SHIM_MOD_SHIFT) ? FSHIFT : 0) |
            ((row->modifiers & BTRC_SHIM_MOD_CTRL) ? FCONTROL : 0) | ((row->modifiers & BTRC_SHIM_MOD_ALT) ? FALT : 0);
        entries[slot] = (ACCEL){flags, (WORD)key, (WORD)(slot+1)};
        native->actions[slot] = row->id;
        native->commandByRow[i] = (unsigned)(slot+1);
    }
    if (native->shortcutCount) native->shortcuts = CreateAcceleratorTableW(entries, native->shortcutCount);
    free(entries);
    return !native->shortcutCount || native->shortcuts;
}

static WindowBar *findBar(BtrcShimMenu *tree, HWND window) {
    WinMenu *native = tree ? tree->platform : NULL;
    for (WindowBar *w = native ? native->windows : NULL; w; w = w->next) if (w->window == window) return w;
    return NULL;
}

static WindowBar *prepareBar(BtrcShimMenu *tree, HWND window) {
    WinMenu *native = tree->platform;
    WindowBar *entry = calloc(1, sizeof *entry);
    int index = 0;
    if (!entry) return NULL;
    entry->menu = build(tree, 0, &index);
    if (!entry->menu) { free(entry); return NULL; }
    WindowBar *old = findBar(bar, window);
    entry->original = old ? old->original : GetMenu(window);
    entry->window = window;
    entry->next = native->windows;
    native->windows = entry;
    return entry;
}

static void push(BtrcShimMenu *tree, int action) {
    BtrcShimEvent event = {.type = action ? BTRC_SHIM_EVENT_MENU_CHOSEN : BTRC_SHIM_EVENT_MENU_DISMISSED,
        .data1 = tree->token, .data2 = action};
    btrcWinPush(&event, NULL);
}

bool btrcWinMenuAttach(HWND window) {
    if (!bar) return true;
    WindowBar *entry = prepareBar(bar, window);
    if (!entry) return false;
    if (SetMenu(window, entry->menu)) { DrawMenuBar(window); return true; }
    ((WinMenu *)bar->platform)->windows = entry->next;
    DestroyMenu(entry->menu); free(entry);
    return false;
}

void btrcWinMenuDetach(HWND window) {
    WinMenu *native = bar ? bar->platform : NULL;
    if (!native) return;
    for (WindowBar **at = &native->windows; *at; at = &(*at)->next) {
        WindowBar *w = *at;
        if (w->window != window) continue;
        if (GetMenu(window) == w->menu) SetMenu(window, w->original);
        *at = w->next;
        DestroyMenu(w->menu); free(w);
        return;
    }
}

bool btrcShimHasContextMenus(void) { return true; }
bool btrcShimHasMenuBar(void) { return true; }
bool btrcShimMenuPresent(BtrcShimMenu *tree, BtrcShimWindow *window, double x, double y) {
    if (!tree || (!tree->bar && !window)) return false;
    WinMenu *native = calloc(1, sizeof *native);
    if (!native) return false;
    tree->platform = native;
    if (tree->bar) {
        if (!makeShortcuts(tree, native)) return false;
        for (BtrcShimWindow *w = btrcWinFirstWindow(); w; w = w->next)
            if (!prepareBar(tree, w->handle)) return false;
        for (WindowBar *w = native->windows; w; w = w->next) {
            if (!SetMenu(w->window, w->menu)) {
                for (WindowBar *installed = native->windows; installed != w; installed = installed->next) {
                    WindowBar *previous = findBar(bar, installed->window);
                    SetMenu(installed->window, previous ? previous->menu : installed->original);
                    DrawMenuBar(installed->window);
                }
                return false;
            }
            DrawMenuBar(w->window);
        }
        bar = tree;
        return true;
    }
    int index = 0;
    native->popup = build(tree, 0, &index);
    native->owner = window->handle;
    double scale = btrcWinScale(window->handle);
    native->point = (POINT){(LONG)(x*scale), (LONG)(y*scale)};
    if (!native->popup || !ClientToScreen(window->handle, &native->point) ||
        !PostMessageW(window->handle, TRACK_POPUP, (WPARAM)tree->token, 0)) return false;
    if (popup) push(popup, 0);
    popup = tree;
    return true;
}

void btrcShimMenuDismiss(BtrcShimMenu *tree) {
    WinMenu *native = tree->platform;
    if (!native) return;
    if (popup == tree) popup = NULL;
    if (bar == tree) bar = NULL;
    while (native->windows) {
        WindowBar *w = native->windows;
        native->windows = w->next;
        if (IsWindow(w->window) && GetMenu(w->window) == w->menu) {
            SetMenu(w->window, w->original); DrawMenuBar(w->window);
        }
        DestroyMenu(w->menu); free(w);
    }
    if (native->shortcuts) DestroyAcceleratorTable(native->shortcuts);
    if (native->popup) DestroyMenu(native->popup);
    free(native->actions);
    free(native->commandByRow);
    free(native);
    tree->platform = NULL;
}

bool btrcWinMenuMessage(HWND window, UINT message, WPARAM w, LPARAM l) {
    if (message == TRACK_POPUP) {
        BtrcShimMenu *tree = popup;
        if (tree && (int)w == tree->token) {
            WinMenu *native = tree->platform;
            UINT id = (UINT)TrackPopupMenuEx(native->popup, TPM_RETURNCMD | TPM_NONOTIFY | TPM_RIGHTBUTTON,
                                            native->point.x, native->point.y, window, NULL);
            if (popup == tree) {
                popup = NULL;
                if (id) push(tree, (int)id);
                push(tree, 0);
            }
        }
        return true;
    }
    if (!bar) return false;
    WinMenu *native = bar->platform;
    if (message == WM_MENUCOMMAND) {
        MENUINFO owner = {.cbSize = sizeof owner, .fMask = MIM_MENUDATA};
        MENUITEMINFOW info = {.cbSize = sizeof info, .fMask = MIIM_DATA | MIIM_STATE};
        if (GetMenuInfo((HMENU)l, &owner) && owner.dwMenuData == (ULONG_PTR)bar->token &&
            GetMenuItemInfoW((HMENU)l, (UINT)w, TRUE, &info) && info.dwItemData && !(info.fState & MFS_DISABLED)) {
            push(bar, (int)info.dwItemData); return true;
        }
    } else if (message == WM_COMMAND && HIWORD(w) == 1 && !l) {
        unsigned slot = LOWORD(w);
        if (slot && slot <= (unsigned)native->shortcutCount) { push(bar, native->actions[slot-1]); return true; }
    }
    return false;
}

bool btrcWinMenuShortcut(MSG *message) {
    if (!bar || (message->message != WM_KEYDOWN && message->message != WM_SYSKEYDOWN)) return false;
    HWND window = GetAncestor(message->hwnd, GA_ROOT);
    if (!findBar(bar, window)) return false;
    WinMenu *native = bar->platform;
    unsigned modifiers = btrcShimModState();
    if (!(modifiers & BTRC_SHIM_MOD_GUI)) return native->shortcuts && TranslateAcceleratorW(window, native->shortcuts, message);
    /* ACCEL has no Windows-key bit. Match that modifier explicitly. */
    for (int i = 0; i < bar->count; i++) {
        BtrcShimMenuItem *row = &bar->items[i];
        if (row->kind == BTRC_MENU_ACTION && row->modifiers == modifiers &&
            (WPARAM)virtualKey(row->key) == message->wParam && enabled(bar,i)) { push(bar,row->id); return true; }
    }
    return false;
}
