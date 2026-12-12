#include "../../Shim/ShimBuiltinNames.h"
#include "Client.h"
#include "ControlText.h"
#include "Select.h"
#include "../../Shim/Menu.h"
#include <ctype.h>
#include <limits.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

enum { BAR_HEIGHT = 28, ROW_HEIGHT = 26, MARGIN = 4 };

typedef struct BtrcWaylandMenuLevel {
    struct BtrcWaylandMenuLevel *parent;
    BtrcShimWindow *window;
    BtrcShimMenu *menu;
    int count, first, visible, selected, pressed;
    int x, y, anchorWidth, anchorHeight, width, height;
    int rows[];
} Level;

static BtrcShimMenu *applicationBar;
static const BtrcWaylandMenuEvents popupEvents;

static bool queue(BtrcShimWindow *w, const BtrcShimMenu *tree, int action) {
    BtrcShimEvent e = {.type = action ? BTRC_SHIM_EVENT_MENU_CHOSEN : BTRC_SHIM_EVENT_MENU_DISMISSED,
                       .window = w->native->id,
                       .data1 = tree->token,
                       .data2 = action};
    return btrcWaylandQueueEvent(w->native->display, e);
}

static void pop(BtrcShimWindow *w) {
    Level *level = w->applicationMenu;
    w->applicationMenu = level->parent;
    btrcWaylandWindowCloseMenuLevel(w->native);
    free(level);
}

bool btrcWaylandDismissMenu(BtrcShimWindow *w, bool notify) {
    if (!w->applicationMenu)
        return true;
    BtrcShimMenu *tree = w->applicationMenu->menu;
    while (w->applicationMenu)
        pop(w);
    if (!tree->bar)
        tree->platform = NULL;
    return tree->bar || !notify || queue(w, tree, 0);
}

static bool dismissed(void *owner) {
    Level *level = owner;
    return btrcWaylandDismissMenu(level->window, true);
}

static bool choose(BtrcShimWindow *w, BtrcShimMenu *tree, int id) {
    return queue(w, tree, id) && btrcWaylandDismissMenu(w, true);
}

static void fill(BtrcWaylandControlCanvas *canvas, int left, int top, int width, int height, unsigned char tone) {
    int scale = (int)canvas->scale;
    int x0 = left * scale, y0 = top * scale;
    int x1 = (left + width) * scale, y1 = (top + height) * scale;
    if (x0 < 0)
        x0 = 0;
    if (y0 < 0)
        y0 = 0;
    if (x1 > canvas->width)
        x1 = canvas->width;
    if (y1 > canvas->height)
        y1 = canvas->height;
    for (int y = y0; y < y1; y++) {
        for (int x = x0; x < x1; x++) {
            unsigned char *p = canvas->rgba + ((size_t)y * canvas->width + x) * 4;
            p[0] = p[1] = p[2] = tone;
            p[3] = 255;
        }
    }
}

static double label(BtrcSystemTextFont *font, BtrcWaylandControlCanvas *canvas, const char *text, double x, double y,
                    double maxWidth, unsigned char ink) {
    if (!text || !*text)
        return 0;
    BtrcSystemTextRun *run =
        btrcSystemTextShapeLine(font, text, maxWidth, maxWidth > 0 ? BTRC_TEXT_ELLIPSIZE_END : BTRC_TEXT_UNBOUNDED);
    if (!run)
        return 0;
    double advance = btrcSystemTextAdvance(run);
    if (canvas) {
        unsigned char color[4] = {ink, ink, ink, 255};
        double baseline = y + (ROW_HEIGHT + btrcSystemTextAscent(run) - btrcSystemTextDescent(run)) / 2.0;
        btrcWaylandPaintTextRun(canvas, run, x, baseline, color);
    }
    btrcSystemTextCloseRun(run);
    return advance;
}

static BtrcWaylandControlCanvas canvasFor(uint32_t *pixels, int width, int height, int scale, bool dark) {
    BtrcWaylandRect frame = {0, 0, (double)width / scale, (double)height / scale};
    return (BtrcWaylandControlCanvas){.rgba = (unsigned char *)pixels,
                                      .width = width,
                                      .height = height,
                                      .frame = frame,
                                      .clip = frame,
                                      .scale = scale,
                                      .dark = dark};
}

static void pack(BtrcWaylandControlCanvas *c) {
    for (size_t i = 0; i < (size_t)c->width * c->height; i++) {
        unsigned char *p = c->rgba + i * 4;
        ((uint32_t *)c->rgba)[i] = 0xff000000u | ((uint32_t)p[0] << 16) | ((uint32_t)p[1] << 8) | p[2];
    }
}

static bool render(Level *level, bool opening) {
    BtrcWaylandWindow *w = level->window->native;
    int scale = w->scale;
    if (level->width > INT_MAX / scale || level->height > INT_MAX / scale)
        return false;
    int width = level->width * scale, height = level->height * scale;
    if (width > INT_MAX / 4 / height)
        return false;
    uint32_t *pixels = malloc((size_t)width * height * 4);
    BtrcSystemTextFont *font = btrcSystemTextOpenDefaultFont(14, scale, false);
    if (!font || !pixels) {
        free(pixels);
        btrcSystemTextCloseFont(font);
        return false;
    }
    BtrcWaylandControlCanvas c = canvasFor(pixels, width, height, scale, btrcWaylandWindowDark(level->window));
    fill(&c, 0, 0, level->width, level->height, c.dark ? 48 : 248);
    for (int i = 0; i < level->visible; i++) {
        int row = level->first + i;
        BtrcShimMenuItem *item = &level->menu->items[level->rows[row]];
        int y = MARGIN + i * ROW_HEIGHT;
        if (item->kind == BTRC_MENU_SEPARATOR) {
            fill(&c, 8, y + ROW_HEIGHT / 2, level->width - 16, 1, c.dark ? 105 : 175);
            continue;
        }
        bool selected = row == level->selected;
        if (selected)
            fill(&c, 2, y, level->width - 4, ROW_HEIGHT, c.dark ? 92 : 205);
        unsigned char ink = item->enabled ? (c.dark ? 250 : 30) : (c.dark ? 145 : 118);
        const char *suffix = item->kind == BTRC_MENU_SUBMENU ? "›" : item->shortcut;
        double end = label(font, NULL, suffix, 0, 0, 0, ink);
        if (end > level->width * 0.45)
            end = level->width * 0.45;
        label(font, &c, suffix, level->width - end - 10, y, end, ink);
        label(font, &c, item->title, 26, y, fmax(1, level->width - end - 48), ink);
        if (item->checked)
            label(font, &c, "✓", 6, y, 18, ink);
    }
    pack(&c);
    size_t count = (size_t)width * height;
    bool ok;
    if (!opening)
        ok = btrcWaylandWindowUpdateMenu(w, pixels, count);
    else if (level->parent)
        ok = btrcWaylandWindowSubmenu(w, level->x, level->y, level->anchorWidth, level->anchorHeight, level->width,
                                      level->height, pixels, count, &popupEvents, level);
    else
        ok = btrcWaylandWindowMenu(w, level->x, level->y, level->anchorWidth, level->anchorHeight, level->width,
                                   level->height, pixels, count, &popupEvents, level);
    free(pixels);
    btrcSystemTextCloseFont(font);
    return ok;
}

static bool openLevel(BtrcShimWindow *w, BtrcShimMenu *tree, int parent, int x, int y, int aw, int ah, bool nested) {
    if (!nested) {
        if (!btrcWaylandDismissMenu(w, true) || !btrcWaylandSelectClose(w->menu, true, false))
            return false;
        w->tooltipTarget = NULL;
        w->tooltipAt = 0;
    }
    int count = 0;
    for (int i = 0; i < tree->count; i++)
        if (tree->items[i].parent == parent)
            count++;
    Level *l = calloc(1, sizeof *l + (size_t)count * sizeof(int));
    BtrcSystemTextFont *font = btrcSystemTextOpenDefaultFont(14, 1, false);
    if (!l || !font) {
        free(l);
        btrcSystemTextCloseFont(font);
        return false;
    }
    l->window = w;
    l->menu = tree;
    l->parent = w->applicationMenu;
    l->selected = l->pressed = -1;
    l->x = x;
    l->y = y;
    l->anchorWidth = aw;
    l->anchorHeight = ah;
    double width = 96;
    for (int i = 0; i < tree->count; i++) {
        BtrcShimMenuItem *item = &tree->items[i];
        if (item->parent != parent)
            continue;
        l->rows[l->count++] = i;
        width = fmax(width,
                     48 + label(font, NULL, item->title, 0, 0, 0, 0) + label(font, NULL, item->shortcut, 0, 0, 0, 0));
    }
    btrcSystemTextCloseFont(font);
    l->width = (int)fmin(fmax(64, w->native->width), ceil(width));
    l->visible = (int)fmin(count, fmax(1, (w->native->height - 2 * MARGIN) / ROW_HEIGHT));
    l->height = 2 * MARGIN + ROW_HEIGHT * l->visible;
    if (!render(l, true)) {
        free(l);
        return false;
    }
    w->applicationMenu = l;
    if (!tree->bar)
        tree->platform = w;
    return true;
}

static bool selectable(const Level *l, int index) {
    if (index < 0 || index >= l->count)
        return false;
    const BtrcShimMenuItem *item = &l->menu->items[l->rows[index]];
    return item->enabled && item->kind != BTRC_MENU_SEPARATOR;
}

static bool selectRow(Level *l, int row) {
    while (l->window->applicationMenu != l)
        pop(l->window);
    if (l->selected == row)
        return true;
    l->selected = row;
    if (row >= 0 && row < l->first)
        l->first = row;
    if (row >= l->first + l->visible)
        l->first = row - l->visible + 1;
    return render(l, false);
}

static bool step(Level *l, int direction) {
    int row = l->selected;
    if (row < 0 && direction < 0)
        row = 0;
    for (int i = 0; i < l->count; i++) {
        row = (row + direction + l->count) % l->count;
        if (selectable(l, row))
            return selectRow(l, row);
    }
    return true;
}

static bool activate(Level *l, int row, bool keyboard) {
    if (!selectable(l, row))
        return true;
    int index = l->rows[row];
    const BtrcShimMenuItem *item = &l->menu->items[index];
    if (item->kind == BTRC_MENU_ACTION)
        return choose(l->window, l->menu, item->id);
    if (item->kind == BTRC_MENU_STANDARD_EDIT)
        return btrcWaylandSceneStandardEdit(l->window, item->id) && btrcWaylandDismissMenu(l->window, true);
    if (!openLevel(l->window, l->menu, index + 1, 0, MARGIN + (row - l->first) * ROW_HEIGHT, l->width, ROW_HEIGHT,
                   true))
        return false;
    return !keyboard || step(l->window->applicationMenu, 1);
}

static bool popupInput(void *owner, const BtrcShimEvent *e) {
    Level *l = owner;
    if (e->type == BTRC_SHIM_EVENT_MOUSE_WHEEL) {
        int first = l->first + (e->wheelY < 0 ? 1 : -1);
        if (first < 0 || first + l->visible > l->count)
            return true;
        while (l->window->applicationMenu != l)
            pop(l->window);
        l->first = first;
        l->pressed = l->selected = -1;
        return render(l, false);
    }
    if (e->x < 0 || e->x >= l->width || e->y < MARGIN || e->y >= l->height - MARGIN)
        return true;
    int row = l->first + (int)(e->y - MARGIN) / ROW_HEIGHT;
    if (e->type == BTRC_SHIM_EVENT_MOUSE_MOTION || e->type == BTRC_SHIM_EVENT_WINDOW_MOUSE_ENTER) {
        if (!selectable(l, row) || l->selected == row)
            return true;
        return selectRow(l, row);
    }
    if (e->button != 1 || !selectable(l, row))
        return true;
    if (e->type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN) {
        l->pressed = row;
        return selectRow(l, row);
    }
    return e->type != BTRC_SHIM_EVENT_MOUSE_BUTTON_UP || l->pressed != row || activate(l, row, false);
}

static const BtrcWaylandMenuEvents popupEvents = {popupInput, dismissed};

static int barLayout(BtrcWaylandWindow *w, BtrcWaylandControlCanvas *canvas, int x, int *left, int *width) {
    if (!applicationBar)
        return -1;
    BtrcSystemTextFont *font = btrcSystemTextOpenDefaultFont(14, w->scale, false);
    if (!font)
        return -1;
    int at = 0, found = -1;
    for (int i = 0; i < applicationBar->count && at < w->width; i++) {
        const BtrcShimMenuItem *item = &applicationBar->items[i];
        if (item->parent)
            continue;
        int size = 20 + (int)fmin(w->width, ceil(label(font, NULL, item->title, 0, 0, 0, 0)));
        if (canvas)
            label(font, canvas, item->title, at + 10, 1, size - 20, canvas->dark ? 246 : 32);
        if (x >= at && x < at + size) {
            if (left)
                *left = at;
            if (width)
                *width = size;
            found = i;
            break;
        }
        at += size;
    }
    btrcSystemTextCloseFont(font);
    return found;
}

static bool paintBar(BtrcWaylandWindow *w, uint32_t *pixels, int width, int height, int scale) {
    bool dark = btrcWaylandSceneDark();
    for (BtrcShimWindow *sw = btrcWaylandPlatformWindows(); sw; sw = sw->next) {
        if (sw->native == w) {
            dark = btrcWaylandWindowDark(sw);
            break;
        }
    }
    BtrcWaylandControlCanvas c = canvasFor(pixels, width, height, scale, dark);
    fill(&c, 0, 0, w->width, BAR_HEIGHT, c.dark ? 53 : 244);
    fill(&c, 0, BAR_HEIGHT - 1, w->width, 1, c.dark ? 75 : 186);
    barLayout(w, &c, -1, NULL, NULL);
    pack(&c);
    return true;
}

bool btrcWaylandAttachMenuBar(BtrcShimWindow *w) {
    return btrcWaylandWindowMenuBar(w->native, applicationBar ? BAR_HEIGHT : 0, applicationBar ? paintBar : NULL);
}

static bool shortcut(const BtrcShimMenu *tree, const BtrcShimMenuItem *item, const BtrcShimEvent *e) {
    if ((item->kind != BTRC_MENU_ACTION && item->kind != BTRC_MENU_STANDARD_EDIT) || !item->enabled || !item->key[0] || item->modifiers != e->modifiers)
        return false;
    for (int p = item->parent; p; p = tree->items[p - 1].parent)
        if (!tree->items[p - 1].enabled)
            return false;
    if (!item->key[1])
        return e->scancode < 128 && toupper((int)e->scancode) == toupper((unsigned char)item->key[0]);
    static const char *const keys[] = {"",     "Escape", "Enter",     "Enter",  "Space", "Left",   "Right",   "Up",
                                       "Down", "Tab",    "Backspace", "Delete", "Home",  "End",    "",        "",
                                       "",     "",       "A",         "C",      "V",     "PageUp", "PageDown"};
    return e->key < sizeof keys / sizeof keys[0] && !strcmp(item->key, keys[e->key]);
}

bool btrcWaylandApplicationMenuInput(BtrcShimWindow *w, const BtrcShimEvent *e, bool *handled) {
    Level *l = w->applicationMenu;
    bool key = e->type == BTRC_SHIM_EVENT_KEY_DOWN || e->type == BTRC_SHIM_EVENT_KEY_UP;
    bool press = e->type == BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN ||
                 (e->type == BTRC_SHIM_EVENT_TOUCH && e->touchPhase == BTRC_SHIM_TOUCH_BEGAN);
    if (e->type == BTRC_SHIM_EVENT_WINDOW_FOCUS_LOST || e->type == BTRC_SHIM_EVENT_WINDOW_HIDDEN)
        return btrcWaylandDismissMenu(w, true);
    if (key && l) {
        *handled = true;
        if (!e->down)
            return true;
        if (e->key == BTRC_SHIM_KEY_ESCAPE)
            return btrcWaylandDismissMenu(w, true);
        if (e->key == BTRC_SHIM_KEY_DOWN || e->key == BTRC_SHIM_KEY_UP)
            return step(l, e->key == BTRC_SHIM_KEY_DOWN ? 1 : -1);
        if (e->key == BTRC_SHIM_KEY_LEFT && l->parent) {
            pop(w);
            return true;
        }
        if (e->key == BTRC_SHIM_KEY_RETURN || e->key == BTRC_SHIM_KEY_KP_ENTER ||
            (e->key == BTRC_SHIM_KEY_RIGHT && selectable(l, l->selected) &&
             l->menu->items[l->rows[l->selected]].kind == BTRC_MENU_SUBMENU))
            return activate(l, l->selected, true);
        return true;
    }
    if (key && applicationBar && e->down && !e->repeat) {
        for (int i = 0; i < applicationBar->count; i++)
            if (shortcut(applicationBar, &applicationBar->items[i], e)) {
                *handled = true;
                if (applicationBar->items[i].kind == BTRC_MENU_STANDARD_EDIT)
                    return btrcWaylandSceneStandardEdit(w, applicationBar->items[i].id);
                return queue(w, applicationBar, applicationBar->items[i].id);
            }
    }
    if (key || e->type == BTRC_SHIM_EVENT_TEXT_INPUT || e->type == BTRC_SHIM_EVENT_TEXT_EDITING) {
        *handled = l != NULL;
        return true;
    }
    if (applicationBar && e->y < 0 && e->y >= -BAR_HEIGHT) {
        *handled = true;
        if (!press)
            return true;
        int x = 0, width = 0, i = barLayout(w->native, NULL, (int)e->x, &x, &width);
        if (i < 0 || !applicationBar->items[i].enabled)
            return btrcWaylandDismissMenu(w, true);
        if (applicationBar->items[i].kind == BTRC_MENU_ACTION)
            return choose(w, applicationBar, applicationBar->items[i].id);
        if (applicationBar->items[i].kind == BTRC_MENU_STANDARD_EDIT)
            return btrcWaylandSceneStandardEdit(w, applicationBar->items[i].id) && btrcWaylandDismissMenu(w, true);
        return openLevel(w, applicationBar, i + 1, x, -BAR_HEIGHT, width, BAR_HEIGHT, false);
    }
    if (l) {
        *handled = true;
        if (press)
            return btrcWaylandDismissMenu(w, true);
    }
    return true;
}

bool btrcShimHasMenuBar(void) { return true; }
bool btrcShimHasContextMenus(void) { return true; }

bool btrcShimMenuPresent(BtrcShimMenu *tree, BtrcShimWindow *w, double x, double y) {
    if (!tree)
        return false;
    if (!tree->bar) {
        if (!w || !isfinite(x) || !isfinite(y))
            return false;
        return openLevel(w, tree, 0, (int)fmax(0, fmin(w->native->width, x)), (int)fmax(0, fmin(w->native->height, y)),
                         1, 1, false);
    }
    if (applicationBar && applicationBar != tree)
        btrcShimMenuDismiss(applicationBar);
    applicationBar = tree;
    for (w = btrcWaylandPlatformWindows(); w; w = w->next)
        if (!btrcWaylandAttachMenuBar(w)) {
            btrcShimMenuDismiss(tree);
            return false;
        }
    return true;
}

void btrcShimMenuDismiss(BtrcShimMenu *tree) {
    if (tree == applicationBar) {
        applicationBar = NULL;
        for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
            if (w->applicationMenu && w->applicationMenu->menu == tree)
                btrcWaylandDismissMenu(w, false);
            btrcWaylandAttachMenuBar(w);
        }
    } else if (tree && tree->platform)
        btrcWaylandDismissMenu(tree->platform, false);
}
