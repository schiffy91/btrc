#include "../../Shim/ShimBuiltinNames.h"
#include "Platform.h"
#include "Client.h"
#include "Label.h"
#include "TextField.h"
#include <linux/input-event-codes.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

enum { ALERT_BACKGROUND = 1, ALERT_TITLE, ALERT_DETAIL, ALERT_INPUT, ALERT_BUTTON_BASE = 100 };
enum { ALERT_MAX_BUTTONS = 8 };

typedef struct {
    BtrcShimWindow *window, *parent;
    BtrcShimControl *background, *title, *detail, *input;
    BtrcShimControl *buttons[ALERT_MAX_BUTTONS];
    int buttonCount;
    int chosen;
    double scroll, limit, page, horizontal, horizontalLimit;
    bool done, relayout, hasTitle, hasMessage;
} Alert;

static bool layout(Alert *a, bool fit) {
    int width = btrcWaylandWindowWidth(a->window->native);
    int height = btrcWaylandWindowHeight(a->window->native);
    int textWidth = (int)fmax(1, width - 40);
    int title = btrcShimControlNaturalHeightFor(a->title, textWidth);
    int body = btrcShimControlNaturalHeightFor(a->detail, textWidth);
    if ((a->hasTitle && !title) || (a->hasMessage && !body)) {
        return false;
    }
    double inputReserve = a->input ? 44.0 : 0.0;
    double content = (double)title + 8 + body;
    if (fit) {
        /* An alert stops growing at 460; a prompt gets room for its field. */
        height = (int)fmin(a->input ? 500 : 460, fmax(138 + inputReserve, content + 88 + inputReserve));
        if (!btrcWaylandWindowResize(a->window->native, width, height)) {
            return false;
        }
    }
    a->page = fmax(1, height - 84 - inputReserve);
    a->limit = fmax(0, content - a->page);
    a->scroll = fmax(0, fmin(a->limit, a->scroll));
    int titleWidth = btrcWaylandLabelMeasure(btrcWaylandLabelState(a->title), true, textWidth);
    int bodyWidth = btrcWaylandLabelMeasure(btrcWaylandLabelState(a->detail), true, textWidth);
    a->horizontalLimit = fmax(0, fmax(titleWidth, bodyWidth) - textWidth);
    a->horizontal = fmax(0, fmin(a->horizontalLimit, a->horizontal));
    double left = 20 - a->horizontal, top = 18 - a->scroll;
    btrcShimWindowBeginPlacement(a->window);
    btrcShimWindowPlace(a->window, a->background, 0, 0, width, height, 0, 0, width, height);
    btrcShimWindowPlace(a->window, a->title, left, top, textWidth, title, 20, 18, textWidth, a->page);
    btrcShimWindowPlace(a->window, a->detail, left, top + title + 8, textWidth, body, 20, 18, textWidth, a->page);
    if (a->input) {
        btrcShimWindowPlace(a->window, a->input, 20, height - 92, textWidth, 32, 0, 0, width, height);
    }
    double cursorX = (double)(width - 20);
    for (int i = a->buttonCount - 1; i >= 0; i--) {
        double bw = fmax(84.0, btrcShimControlNaturalWidth(a->buttons[i]) + 24.0);
        cursorX -= bw;
        btrcShimWindowPlace(a->window, a->buttons[i], cursorX, height - 48, bw, 32, 0, 0, width, height);
        cursorX -= 10.0;
    }
    btrcShimWindowEndPlacement(a->window);
    return !a->window->placementFailed;
}

static bool filter(void *context, const BtrcShimEvent *e, bool *consumed) {
    Alert *a = context;
    if (e->window != btrcShimWindowId(a->window)) {
        *consumed = e->type == BTRC_SHIM_EVENT_WINDOW_MOUSE_ENTER ||
                    (e->type >= BTRC_SHIM_EVENT_KEY_DOWN && e->type <= BTRC_SHIM_EVENT_MOUSE_WHEEL);
        if (e->window == btrcShimWindowId(a->parent) && e->type == BTRC_SHIM_EVENT_WINDOW_CLOSE_REQUESTED) {
            a->chosen = -1;
            a->done = true;
        }
        return true;
    }
    *consumed = true;
    if (e->type == BTRC_SHIM_EVENT_WINDOW_CLOSE_REQUESTED) {
        a->chosen = -1;
        a->done = true;
        return true;
    }
    if (e->type == BTRC_SHIM_EVENT_CONTROL_TEXT_ACTIVATED && a->input && e->control == ALERT_INPUT) {
        a->chosen = 0;
        a->done = true;
        return true;
    }
    if (e->type == BTRC_SHIM_EVENT_CONTROL_TEXT_ESCAPED && a->input && e->control == ALERT_INPUT) {
        a->chosen = -1;
        a->done = true;
        return true;
    }
    if (e->type == BTRC_SHIM_EVENT_CONTROL_ACTIVATED &&
        e->control >= ALERT_BUTTON_BASE &&
        e->control < (unsigned int)(ALERT_BUTTON_BASE + a->buttonCount)) {
        a->chosen = (int)(e->control - ALERT_BUTTON_BASE);
        a->done = true;
        return true;
    }
    if (e->type == BTRC_SHIM_EVENT_WINDOW_RESIZED || e->type == BTRC_SHIM_EVENT_WINDOW_DISPLAY_SCALE_CHANGED) {
        a->relayout = true;
        return true;
    }
    if (e->type == BTRC_SHIM_EVENT_MOUSE_WHEEL) {
        double factor = e->data1 ? 1 : 32;
        a->scroll -= e->wheelY * factor;
        a->horizontal += e->wheelX * factor;
        a->relayout = true;
        return true;
    }
    if (e->type == BTRC_SHIM_EVENT_KEY_DOWN) {
        if (a->input && e->key != BTRC_SHIM_KEY_RETURN && e->key != BTRC_SHIM_KEY_KP_ENTER && e->key != BTRC_SHIM_KEY_ESCAPE) {
            goto route;
        }
        switch (e->key) {
        case BTRC_SHIM_KEY_RETURN:
        case BTRC_SHIM_KEY_KP_ENTER:
            if (!e->repeat) {
                a->chosen = a->buttonCount > 0 ? 0 : -1;
                a->done = true;
            }
            return true;
        case BTRC_SHIM_KEY_ESCAPE:
            if (!e->repeat) {
                a->chosen = -1;
                a->done = true;
            }
            return true;
        case BTRC_SHIM_KEY_HOME:
            a->scroll = 0;
            break;
        case BTRC_SHIM_KEY_END:
            a->scroll = a->limit;
            break;
        case BTRC_SHIM_KEY_LEFT:
            a->horizontal -= 32;
            break;
        case BTRC_SHIM_KEY_RIGHT:
            a->horizontal += 32;
            break;
        case BTRC_SHIM_KEY_UP:
            a->scroll -= 32;
            break;
        case BTRC_SHIM_KEY_DOWN:
            a->scroll += 32;
            break;
        default:
            if (e->data1 == KEY_PAGEUP) {
                a->scroll -= a->page;
            } else if (e->data1 == KEY_PAGEDOWN) {
                a->scroll += a->page;
            } else {
                goto route;
            }
        }
        a->relayout = true;
        return true;
    }
route:
    if (e->type < BTRC_SHIM_EVENT_CONTROL_ACTIVATED) {
        bool handled = false;
        return btrcWaylandSceneInput(a->window->native->display, e, &handled);
    }
    return true;
}

int btrcWaylandShowConfirm(BtrcShimWindow *parent, const char *title, const char *message, const char *packedButtons, int count) {
    if (!parent || !title || !message) {
        return -1;
    }
    BtrcWaylandDisplay *display = parent->native->display;
    if (display->modalFilter) {
        return -1;
    }
    Alert a = {
        .parent = parent,
        .chosen = -1,
        .hasTitle = *title != '\0',
        .hasMessage = *message != '\0',
    };
    a.background = btrcShimFillCreate(ALERT_BACKGROUND);
    a.title = btrcShimLabelCreate(ALERT_TITLE, title);
    a.detail = btrcShimLabelCreate(ALERT_DETAIL, message);
    if (!a.background || !a.title || !a.detail) {
        goto finish;
    }
    int limit = count <= 0 ? 1 : (count > ALERT_MAX_BUTTONS ? ALERT_MAX_BUTTONS : count);
    if (count <= 0 || !packedButtons) {
        a.buttons[0] = btrcShimButtonCreate(ALERT_BUTTON_BASE, "Close");
        if (!a.buttons[0]) { goto finish; }
        a.buttonCount = 1;
    } else {
        const char *p = packedButtons;
        for (int i = 0; i < limit; i++) {
            const char *sep = strchr(p, 0x1f);
            size_t len = sep ? (size_t)(sep - p) : strlen(p);
            char *label = malloc(len + 1u);
            if (!label) { goto finish; }
            memcpy(label, p, len);
            label[len] = '\0';
            a.buttons[i] = btrcShimButtonCreate((unsigned int)(ALERT_BUTTON_BASE + i), label);
            free(label);
            if (!a.buttons[i]) { goto finish; }
            a.buttonCount = i + 1;
            if (!sep) { break; }
            p = sep + 1;
        }
    }
    int shade = btrcWaylandSceneDark() ? 43 : 248;
    btrcShimFillSet(a.background, shade, shade, shade, 255, 0);
    btrcShimControlSetFont(a.title, 16, true);
    btrcShimLabelSetWrapping(a.title, true);
    btrcShimLabelSetWrapping(a.detail, true);
    double buttonsTotal = 40.0;
    for (int i = 0; i < a.buttonCount; i++) {
        buttonsTotal += fmax(84.0, btrcShimControlNaturalWidth(a.buttons[i]) + 24.0) + 10.0;
    }
    int natural = (int)fmax(fmax(btrcShimControlNaturalWidth(a.title), btrcShimControlNaturalWidth(a.detail)), buttonsTotal);
    int width = (int)fmax(300, fmin(600, (double)natural + 40));
    a.window = btrcShimWindowCreate(title, width, 150);
    if (!a.window || !btrcWaylandWindowMakeDialog(a.window->native, parent->native)) {
        goto finish;
    }
    display->modal = &a;
    display->modalWindow = a.window->native;
    display->modalFilter = filter;
    if (!btrcWaylandWindowMinimum(a.window->native, 220, 100) || !layout(&a, true)) {
        goto finish;
    }
    a.window->focused = a.buttons[0];
    if (!btrcShimWindowShow(a.window)) {
        goto finish;
    }
    while (!a.done) {
        if (a.relayout) {
            a.relayout = false;
            if (!layout(&a, false)) {
                a.chosen = -1;
                goto finish;
            }
        }
        if (btrcWaylandDisplayPoll(display, btrcWaylandSceneAdvance(-1)) < 0) {
            a.chosen = -1;
            goto finish;
        }
    }
finish:
    if (a.window) {
        btrcShimWindowDestroy(a.window);
    }
    display->modalWindow = NULL;
    display->modalFilter = NULL;
    display->modal = NULL;
    if (a.background) { btrcShimControlDestroy(a.background); }
    if (a.title) { btrcShimControlDestroy(a.title); }
    if (a.detail) { btrcShimControlDestroy(a.detail); }
    for (int i = 0; i < a.buttonCount; i++) {
        if (a.buttons[i]) { btrcShimControlDestroy(a.buttons[i]); }
    }
    return a.chosen;
}

int btrcWaylandShowAlert(BtrcShimWindow *parent, const char *title, const char *message) {
    (void)btrcWaylandShowConfirm(parent, title, message, "Close", 1);
    return 1;
}

char *btrcWaylandShowPrompt(BtrcShimWindow *parent, const char *title, const char *message, const char *defaultValue, const char *placeholder, const char *confirmLabel, const char *cancelLabel) {
    if (!parent || !title || !message) {
        return NULL;
    }
    BtrcWaylandDisplay *display = parent->native->display;
    if (display->modalFilter) {
        return NULL;
    }
    Alert a = {
        .parent = parent,
        .chosen = -1,
        .hasTitle = *title != '\0',
        .hasMessage = *message != '\0',
    };
    char *result = NULL;
    a.background = btrcShimFillCreate(ALERT_BACKGROUND);
    a.title = btrcShimLabelCreate(ALERT_TITLE, title);
    a.detail = btrcShimLabelCreate(ALERT_DETAIL, message);
    a.input = btrcShimTextCreate(ALERT_INPUT, defaultValue ? defaultValue : "", placeholder ? placeholder : "");
    a.buttons[0] = btrcShimButtonCreate(ALERT_BUTTON_BASE, (confirmLabel && *confirmLabel) ? confirmLabel : "OK");
    a.buttons[1] = btrcShimButtonCreate(ALERT_BUTTON_BASE + 1u, (cancelLabel && *cancelLabel) ? cancelLabel : "Cancel");
    a.buttonCount = 2;
    if (!a.background || !a.title || !a.detail || !a.input || !a.buttons[0] || !a.buttons[1]) {
        goto finish;
    }
    int shade = btrcWaylandSceneDark() ? 43 : 248;
    btrcShimFillSet(a.background, shade, shade, shade, 255, 0);
    btrcShimControlSetFont(a.title, 16, true);
    btrcShimLabelSetWrapping(a.title, true);
    btrcShimLabelSetWrapping(a.detail, true);
    double buttonsTotal = 40.0;
    for (int i = 0; i < a.buttonCount; i++) {
        buttonsTotal += fmax(84.0, btrcShimControlNaturalWidth(a.buttons[i]) + 24.0) + 10.0;
    }
    int natural = (int)fmax(fmax(btrcShimControlNaturalWidth(a.title), btrcShimControlNaturalWidth(a.detail)), buttonsTotal);
    int width = (int)fmax(340, fmin(600, (double)natural + 40));
    a.window = btrcShimWindowCreate(title, width, 190);
    if (!a.window || !btrcWaylandWindowMakeDialog(a.window->native, parent->native)) {
        goto finish;
    }
    display->modal = &a;
    display->modalWindow = a.window->native;
    display->modalFilter = filter;
    if (!btrcWaylandWindowMinimum(a.window->native, 260, 140) || !layout(&a, true)) {
        goto finish;
    }
    a.window->focused = a.input;
    if (!btrcShimWindowShow(a.window)) {
        goto finish;
    }
    while (!a.done) {
        if (a.relayout) {
            a.relayout = false;
            if (!layout(&a, false)) {
                a.chosen = -1;
                goto finish;
            }
        }
        if (btrcWaylandDisplayPoll(display, btrcWaylandSceneAdvance(-1)) < 0) {
            a.chosen = -1;
            goto finish;
        }
    }
    if (a.chosen == 0) {
        const BtrcEditBuffer *buf = btrcWaylandFieldBuffer(btrcWaylandFieldState(a.input));
        const char *text = (buf && buf->text) ? buf->text : "";
        size_t len = strlen(text);
        result = malloc(len + 1u);
        if (result) { memcpy(result, text, len + 1u); }
    }
finish:
    if (a.window) {
        btrcShimWindowDestroy(a.window);
    }
    display->modalWindow = NULL;
    display->modalFilter = NULL;
    display->modal = NULL;
    if (a.background) { btrcShimControlDestroy(a.background); }
    if (a.title) { btrcShimControlDestroy(a.title); }
    if (a.detail) { btrcShimControlDestroy(a.detail); }
    if (a.input) { btrcShimControlDestroy(a.input); }
    for (int i = 0; i < a.buttonCount; i++) {
        if (a.buttons[i]) { btrcShimControlDestroy(a.buttons[i]); }
    }
    return result;
}
