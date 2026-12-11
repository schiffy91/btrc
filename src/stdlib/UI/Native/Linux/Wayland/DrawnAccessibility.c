/* Drawn views on Wayland: their elements are published over AT-SPI2 by the
 * accessibility service (Accessibility.btrc), which enumerates them with
 * btrcWaylandDrawnChild, and their input-method events are the ones the
 * text-input-v3 client queues (TextInput.c). */
#define _POSIX_C_SOURCE 200809L
#include "../../Shim/ShimBuiltinNames.h"
#include "Accessibility.h"
#include "Client.h"
#include "Platform.h"
#include "../../Shim/ShimAccessibility.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* AT-SPI2 role numbers (AtspiRole) for AccessibleRole. */
static const unsigned atspiRoles[] = {
    39, /* group: panel */
    43, /* button: push button */
    7,  /* check box */
    44, /* radio button */
    130, /* switch */
    51, /* slider */
    29, /* text: label */
    79, /* text field: entry */
    88, /* link */
    27, /* image */
    31, /* list */
    32, /* list item */
    83, /* heading */
    37, /* tab: page tab */
    38, /* tab list: page tab list */
    35, /* menu item */
    49, /* scroll area: scroll pane */
    42, /* progress bar */
    16  /* dialog */
};

static const char *const atspiRoleNames[] = {
    "panel", "push button", "check box", "radio button", "switch", "slider", "label", "entry", "link", "image",
    "list", "list item", "heading", "page tab", "page tab list", "menu item", "scroll pane", "progress bar", "dialog"
};

#define ROLE_COUNT ((int)(sizeof atspiRoles / sizeof atspiRoles[0]))

const char *btrcWaylandAccessibleRoleName(unsigned role) {
    for (int i = 0; i < ROLE_COUNT; i++) { if (atspiRoles[i] == role) { return atspiRoleNames[i]; } }
    return "label";
}

static bool interactive(int role) {
    return role == BTRC_SHIM_ACCESSIBLE_BUTTON || role == BTRC_SHIM_ACCESSIBLE_CHECKBOX || role == BTRC_SHIM_ACCESSIBLE_RADIO ||
        role == BTRC_SHIM_ACCESSIBLE_SWITCH || role == BTRC_SHIM_ACCESSIBLE_SLIDER || role == BTRC_SHIM_ACCESSIBLE_TEXT_FIELD ||
        role == BTRC_SHIM_ACCESSIBLE_LINK || role == BTRC_SHIM_ACCESSIBLE_LIST_ITEM || role == BTRC_SHIM_ACCESSIBLE_TAB ||
        role == BTRC_SHIM_ACCESSIBLE_MENU_ITEM;
}

/* AtspiStateType bits, low word and high word. */
static void atspiStates(const BtrcShimAccessible *node, unsigned *low, unsigned *high) {
    bool enabled = !(node->state & BTRC_SHIM_ACCESSIBLE_DISABLED);
    unsigned state = (1u << 25) | (1u << 30); /* showing, visible */
    unsigned upper = 0;
    if (enabled) { state |= (1u << 8) | (1u << 24); } /* enabled, sensitive */
    if (enabled && interactive(node->role)) { state |= 1u << 11; } /* focusable */
    if (node->state & BTRC_SHIM_ACCESSIBLE_FOCUSED) { state |= 1u << 12; }
    if (node->state & BTRC_SHIM_ACCESSIBLE_SELECTED) { state |= (1u << 23) | (1u << 22); }
    if (node->state & BTRC_SHIM_ACCESSIBLE_CHECKED) { state |= node->role == BTRC_SHIM_ACCESSIBLE_BUTTON || node->role == BTRC_SHIM_ACCESSIBLE_SWITCH ? (1u << 20) | (1u << 4) : 1u << 4; }
    if (node->state & BTRC_SHIM_ACCESSIBLE_MIXED) { upper |= 1u; } /* indeterminate */
    if (node->state & BTRC_SHIM_ACCESSIBLE_EXPANDED) { state |= (1u << 10) | (1u << 9); }
    if (node->state & BTRC_SHIM_ACCESSIBLE_COLLAPSED) { state |= (1u << 5) | (1u << 9); }
    if (node->role == BTRC_SHIM_ACCESSIBLE_CHECKBOX || node->role == BTRC_SHIM_ACCESSIBLE_RADIO || node->role == BTRC_SHIM_ACCESSIBLE_SWITCH) { upper |= 1u << (41 - 32); } /* checkable */
    if (node->role == BTRC_SHIM_ACCESSIBLE_SLIDER || node->role == BTRC_SHIM_ACCESSIBLE_PROGRESS) { state |= 1u << 14; } /* horizontal */
    if (node->role == BTRC_SHIM_ACCESSIBLE_PROGRESS) { upper |= 1u << (43 - 32); } /* read only */
    if (node->role == BTRC_SHIM_ACCESSIBLE_TEXT_FIELD) { state |= 1u << 26; if (enabled) { state |= 1u << 7; } } /* single line, editable */
    if (node->role == BTRC_SHIM_ACCESSIBLE_DIALOG) { state |= 1u << 16; } /* modal */
    *low = state;
    *high = upper;
}

static int actionsOf(const BtrcShimAccessible *node) {
    int bits = 0;
    for (int action = BTRC_SHIM_ACCESSIBLE_ACTION_PRESS; action <= BTRC_SHIM_ACCESSIBLE_ACTION_CANCEL; action++) {
        if (action != BTRC_SHIM_ACCESSIBLE_ACTION_FOCUS && btrcShimAccessibleTakes(node, action)) { bits |= 1 << action; }
    }
    return bits;
}

static BtrcShimWindow *windowWithId(unsigned window) {
    for (BtrcShimWindow *w = btrcWaylandPlatformWindows(); w; w = w->next) {
        if (btrcShimWindowId(w) == window && w->native->visible) { return w; }
    }
    return NULL;
}

bool btrcWaylandDrawnChild(unsigned window, int index, BtrcWaylandDrawn *out) {
    BtrcShimWindow *w = windowWithId(window);
    if (!w || index < 0 || !out) { return false; }
    for (BtrcShimAccessibleView *view = btrcShimAccessibleViews(w); view; view = view->next) {
        if (view->window != w) { continue; }
        if (index >= view->count) { index -= view->count; continue; }
        const BtrcShimAccessible *node = &view->nodes[index];
        unsigned low, high;
        atspiStates(node, &low, &high);
        bool plain = node->role == BTRC_SHIM_ACCESSIBLE_TEXT || node->role == BTRC_SHIM_ACCESSIBLE_HEADING || node->role == BTRC_SHIM_ACCESSIBLE_LINK;
        *out = (BtrcWaylandDrawn){
            .window = window, .view = view->view, .key = node->key, .parent = node->parent,
            .role = node->role >= 0 && node->role < ROLE_COUNT ? atspiRoles[node->role] : 29u, .kind = node->role,
            .state = low, .stateHigh = high, .minimum = node->minimum, .maximum = node->maximum, .current = node->current,
            .name = node->label, .description = node->hint, .value = node->value,
            .text = node->role == BTRC_SHIM_ACCESSIBLE_TEXT_FIELD ? node->value : plain ? (*node->value ? node->value : node->label) : NULL,
            .x = (int)node->x, .y = (int)node->y, .width = (int)node->width, .height = (int)node->height,
            .actions = actionsOf(node)};
        return true;
    }
    return false;
}

bool btrcWaylandDrawnAction(unsigned window, unsigned view, long long key, int action) {
    BtrcShimWindow *w = windowWithId(window);
    return w && btrcShimAccessibilityRequest(w, view, key, action);
}

/* Announcements wait here for the accessibility service to send them. */
#define ANNOUNCEMENT_LIMIT 16
typedef struct { char *text; bool assertive; unsigned window; } Announcement;
static Announcement announcements[ANNOUNCEMENT_LIMIT];
static int announcementCount = 0;
static char *announced = NULL;

bool btrcWaylandDrawnAnnouncement(BtrcWaylandAnnouncement *out) {
    free(announced);
    announced = NULL;
    if (!announcementCount || !out) { return false; }
    announced = announcements[0].text;
    *out = (BtrcWaylandAnnouncement){.window = announcements[0].window, .text = announced, .assertive = announcements[0].assertive};
    memmove(&announcements[0], &announcements[1], (size_t)(announcementCount - 1) * sizeof announcements[0]);
    announcementCount--;
    return true;
}

void btrcShimAccessibilityPublished(BtrcShimWindow *window, BtrcShimAccessibleView *view, bool removed) {
    (void)window; (void)view; (void)removed;
    btrcWaylandAccessibilityChanged();
}

void btrcShimAccessibilitySpeak(BtrcShimWindow *window, const char *text, bool assertive) {
    if (announcementCount == ANNOUNCEMENT_LIMIT) {
        free(announcements[0].text);
        memmove(&announcements[0], &announcements[1], (size_t)(ANNOUNCEMENT_LIMIT - 1) * sizeof announcements[0]);
        announcementCount--;
    }
    char *copy = strdup(text);
    if (!copy) { return; }
    announcements[announcementCount++] = (Announcement){.text = copy, .assertive = assertive, .window = btrcShimWindowId(window)};
    btrcWaylandAccessibilityChanged();
}

bool btrcShimAccessibilityPushAction(BtrcShimWindow *window, unsigned int view, long long key, int action) {
    unsigned long long bits = (unsigned long long)key;
    return btrcWaylandQueueEvent(window->native->display, (BtrcShimEvent){
        .type = BTRC_SHIM_EVENT_ACCESSIBILITY_ACTION, .window = btrcShimWindowId(window), .control = view,
        .data1 = (int)(unsigned)(bits & 0xffffffffu), .data2 = (int)(unsigned)(bits >> 32), .button = (unsigned)action});
}

const char *btrcShimAccessibilityPlatformName(void) { return "AT-SPI2"; }

int btrcShimAccessibilityPlatformCount(BtrcShimWindow *window, BtrcShimAccessibleView *view) {
    (void)window;
    return view->count;
}

/* What the accessibility service publishes for the element: the AT-SPI role
 * name, the name, the Value or Text, the states and the Component extents. */
bool btrcShimAccessibilityPlatformRead(BtrcShimWindow *window, BtrcShimAccessibleView *view, int index, BtrcShimExposed *out) {
    if (index >= view->count) { return false; }
    BtrcWaylandDrawn drawn;
    int offset = 0;
    for (BtrcShimAccessibleView *other = btrcShimAccessibleViews(window); other && other != view; other = other->next) {
        if (other->window == window) { offset += other->count; }
    }
    if (!btrcWaylandDrawnChild(btrcShimWindowId(window), offset + index, &drawn)) { return false; }
    btrcShimAccessibleCopy(out->role, sizeof out->role, btrcWaylandAccessibleRoleName(drawn.role));
    btrcShimAccessibleCopy(out->label, sizeof out->label, drawn.name);
    if (drawn.kind == BTRC_SHIM_ACCESSIBLE_SLIDER || drawn.kind == BTRC_SHIM_ACCESSIBLE_PROGRESS) {
        snprintf(out->value, sizeof out->value, "%g", drawn.current);
    } else if (!*drawn.value && (drawn.stateHigh & (1u << (41 - 32)))) {
        btrcShimAccessibleCopy(out->value, sizeof out->value, drawn.state & (1u << 4) ? "1" : "0");
    } else {
        btrcShimAccessibleCopy(out->value, sizeof out->value, drawn.value);
    }
    out->depth = view->nodes[index].depth;
    out->enabled = (drawn.state & (1u << 8)) != 0;
    out->focused = (drawn.state & (1u << 12)) != 0;
    out->x = drawn.x;
    out->y = drawn.y;
    out->width = drawn.width;
    out->height = drawn.height;
    return true;
}

bool btrcShimAccessibilityPlatformPerform(BtrcShimWindow *window, BtrcShimAccessibleView *view, int index, int action) {
    if (index >= view->count) { return false; }
    return btrcWaylandDrawnAction(btrcShimWindowId(window), view->view, view->nodes[index].key, action);
}

long long btrcShimAccessibilityPlatformKeyAt(BtrcShimWindow *window, BtrcShimAccessibleView *view, double x, double y) {
    (void)window;
    BtrcShimAccessible *hit = btrcShimAccessibleHit(view, x, y);
    return hit ? hit->key : -1;
}

/* Text input. The deliver calls queue what the text-input-v3 client queues
 * for a done event (TextInput.c) or what the seat's keymap gives a key. */
const char *btrcShimTextInputPlatformName(void) { return "text-input-v3"; }

static bool queueText(BtrcShimWindow *window, BtrcShimEvent event) {
    if (!window || !window->native->textInput) { return false; }
    event.window = btrcShimWindowId(window);
    return btrcWaylandQueueEvent(window->native->display, event);
}

bool btrcShimWindowDeliverText(BtrcShimWindow *window, const char *text) {
    return queueText(window, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_TEXT_INPUT, .text = text});
}

bool btrcShimWindowDeliverComposition(BtrcShimWindow *window, const char *text, int start, int length) {
    return queueText(window, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_TEXT_EDITING, .text = text, .data1 = start, .data2 = length});
}

bool btrcShimWindowDeliverCommand(BtrcShimWindow *window, const char *name) {
    return queueText(window, (BtrcShimEvent){.type = BTRC_SHIM_EVENT_TEXT_COMMAND, .text = name});
}

bool btrcShimWindowDeliverKey(BtrcShimWindow *window, const char *characters, int keyCode) {
    (void)characters;
    return window && keyCode >= 0 && btrcWaylandDeliverKey(window->native, (uint32_t)keyCode);
}

double btrcShimWindowTextInputCaret(BtrcShimWindow *window, int component) {
    BtrcWaylandWindow *n = window->native;
    switch (component) {
    case 0: return n->textX;
    case 1: return n->textY + n->barHeight;
    case 2: return n->textWidth;
    default: return n->textHeight;
    }
}
