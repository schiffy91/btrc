#include "Menu.h"
#include <limits.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static char *copyText(const char *text) {
    if (!text) text = "";
    size_t length = strlen(text) + 1;
    char *copy = malloc(length);
    if (copy) memcpy(copy, text, length);
    return copy;
}

BtrcShimMenu *btrcShimMenuCreate(int token, bool bar) {
    BtrcShimMenu *menu = calloc(1, sizeof *menu);
    if (menu) { menu->token = token; menu->bar = bar; }
    return menu;
}

int btrcShimMenuAdd(BtrcShimMenu *menu, int parent, int kind, int id, const char *title, bool enabled,
                    bool checked, const char *key, unsigned modifiers, const char *shortcut) {
    if (!menu || parent < 0 || parent > menu->count || kind < BTRC_MENU_ACTION || kind > BTRC_MENU_STANDARD_EDIT ||
        (parent && menu->items[parent-1].kind != BTRC_MENU_SUBMENU)) return 0;
    if (menu->count == menu->capacity) {
        if (menu->capacity > INT_MAX / 2) return 0;
        int capacity = menu->capacity ? 2 * menu->capacity : 8;
        if ((size_t)capacity > SIZE_MAX / sizeof *menu->items) return 0;
        BtrcShimMenuItem *items = realloc(menu->items, (size_t)capacity * sizeof *items);
        if (!items) return 0;
        menu->items = items;
        menu->capacity = capacity;
    }
    BtrcShimMenuItem row = {parent, kind, id, enabled, checked, copyText(title), copyText(key), copyText(shortcut), modifiers};
    if (!row.title || !row.key || !row.shortcut) { free(row.title); free(row.key); free(row.shortcut); return 0; }
    menu->items[menu->count++] = row;
    return menu->count;
}

void btrcShimMenuDestroy(BtrcShimMenu *menu) {
    if (!menu) return;
    btrcShimMenuDismiss(menu);
    for (int i = 0; i < menu->count; i++) {
        free(menu->items[i].title);
        free(menu->items[i].key);
        free(menu->items[i].shortcut);
    }
    free(menu->items);
    free(menu);
}
