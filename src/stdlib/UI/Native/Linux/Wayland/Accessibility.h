#ifndef BTRC_WAYLAND_ACCESSIBILITY_H
#define BTRC_WAYLAND_ACCESSIBILITY_H
#include <stdbool.h>
#include <stdint.h>

typedef struct BtrcWaylandAccessible {
    unsigned window, control, role;
    unsigned state, stateHigh;
    double minimum, maximum, increment, value;
    const char *name, *description, *text;
    int anchor, caret;
    int x, y, width, height;
} BtrcWaylandAccessible;

/* One element a drawn view committed (ShimAccessibility.h), as AT-SPI2
 * publishes it: role and states are AtspiRole and AtspiStateType values;
 * kind is the AccessibleRole; parent is -1 for an element of the window;
 * text is what the Text interface reads, or NULL; actions has bit
 * (1 << AccessibleAction) for each action the Action interface offers. */
typedef struct BtrcWaylandDrawn {
    unsigned window, view;
    long long key, parent;
    unsigned role, state, stateHigh;
    int kind;
    double minimum, maximum, current;
    const char *name, *description, *value, *text;
    int x, y, width, height;
    int actions;
} BtrcWaylandDrawn;

/* A drawn view's announcement waiting to be sent. */
typedef struct BtrcWaylandAnnouncement {
    unsigned window;
    const char *text;
    bool assertive;
} BtrcWaylandAnnouncement;

/* UI thread only. Strings stay valid until the next call. */
bool btrcWaylandDrawnChild(unsigned window, int index, BtrcWaylandDrawn *out);
bool btrcWaylandDrawnAction(unsigned window, unsigned view, long long key, int action);
bool btrcWaylandDrawnAnnouncement(BtrcWaylandAnnouncement *out);
const char *btrcWaylandAccessibleRoleName(unsigned role);

/* UI thread only. References remain valid until the next application event. */
bool btrcWaylandAccessibleChild(unsigned window, int index, BtrcWaylandAccessible *out);
bool btrcWaylandAccessibleAction(unsigned window, unsigned control, bool focusOnly);
bool btrcWaylandAccessibleSetValue(unsigned window, unsigned control, bool vertical, double value);
bool btrcWaylandAccessibleValuePending(void);
bool btrcWaylandAccessibleSelect(unsigned window, unsigned id, int anchor, int caret);
bool btrcWaylandAccessibleReplace(unsigned window, unsigned id, int start, int end, const char *value);
void btrcWaylandAccessibilityChanged(void);
unsigned long long btrcWaylandAccessibilityRevision(void);
void btrcWaylandAccessibilityInstall(int (*service)(int *, int *));
#endif
