#ifndef BTRC_SHIM_ACCESSIBILITY_H
#define BTRC_SHIM_ACCESSIBILITY_H
/* Accessibility and text input for views that draw their own elements
 * (AccessibilityBridge and TextInputBridge on the shim platforms).
 *
 * A drawn view hands its elements over as a whole: begin, one add per
 * element, commit. The shared part (ShimAccessibility.c) keeps the committed
 * elements per window and view, in window points; each backend publishes
 * them to its platform API when they change and reads them back through that
 * API for the exposed* calls. An assistive action comes back as a
 * BTRC_SHIM_EVENT_ACCESSIBILITY_ACTION event naming the window, the view
 * (`control`), the element's key (data1 low and data2 high 32 bits) and the
 * action (`button`).
 *
 * Every call is made on the thread that runs the shim's event loop. */
#include <stdbool.h>
#include <stddef.h>
#include "Shim.h"

/* The values of AccessibleRole, AccessibleAction and the state bits of
 * AccessibleNode.stateBits in AccessibilityTree.btrc. */
enum BtrcShimAccessibleRole {
	BTRC_SHIM_ACCESSIBLE_GROUP = 0,
	BTRC_SHIM_ACCESSIBLE_BUTTON,
	BTRC_SHIM_ACCESSIBLE_CHECKBOX,
	BTRC_SHIM_ACCESSIBLE_RADIO,
	BTRC_SHIM_ACCESSIBLE_SWITCH,
	BTRC_SHIM_ACCESSIBLE_SLIDER,
	BTRC_SHIM_ACCESSIBLE_TEXT,
	BTRC_SHIM_ACCESSIBLE_TEXT_FIELD,
	BTRC_SHIM_ACCESSIBLE_LINK,
	BTRC_SHIM_ACCESSIBLE_IMAGE,
	BTRC_SHIM_ACCESSIBLE_LIST,
	BTRC_SHIM_ACCESSIBLE_LIST_ITEM,
	BTRC_SHIM_ACCESSIBLE_HEADING,
	BTRC_SHIM_ACCESSIBLE_TAB,
	BTRC_SHIM_ACCESSIBLE_TAB_LIST,
	BTRC_SHIM_ACCESSIBLE_MENU_ITEM,
	BTRC_SHIM_ACCESSIBLE_SCROLL_AREA,
	BTRC_SHIM_ACCESSIBLE_PROGRESS,
	BTRC_SHIM_ACCESSIBLE_DIALOG
};

enum BtrcShimAccessibleAction {
	BTRC_SHIM_ACCESSIBLE_ACTION_NONE = 0,
	BTRC_SHIM_ACCESSIBLE_ACTION_PRESS,
	BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT,
	BTRC_SHIM_ACCESSIBLE_ACTION_DECREMENT,
	BTRC_SHIM_ACCESSIBLE_ACTION_FOCUS,
	BTRC_SHIM_ACCESSIBLE_ACTION_CANCEL
};

enum BtrcShimAccessibleState {
	BTRC_SHIM_ACCESSIBLE_DISABLED = 1,
	BTRC_SHIM_ACCESSIBLE_FOCUSED = 2,
	BTRC_SHIM_ACCESSIBLE_SELECTED = 4,
	BTRC_SHIM_ACCESSIBLE_CHECKED = 8,
	BTRC_SHIM_ACCESSIBLE_MIXED = 16,
	BTRC_SHIM_ACCESSIBLE_EXPANDED = 32,
	BTRC_SHIM_ACCESSIBLE_COLLAPSED = 64,
	BTRC_SHIM_ACCESSIBLE_NUMERIC = 128
};

/* One committed element. Strings are owned; the frame is in window points. */
typedef struct BtrcShimAccessible {
	long long key;
	long long parent;
	int role;
	unsigned int state;
	char* label;
	char* value;
	char* hint;
	float x;
	float y;
	float width;
	float height;
	double minimum;
	double maximum;
	double current;
	/* How many ancestors among the view's elements: 0 for a root. */
	int depth;
} BtrcShimAccessible;

/* The elements one view committed, in the order they were added (parents
 * before children). */
typedef struct BtrcShimAccessibleView {
	BtrcShimWindow* window;
	unsigned int view;
	float x;
	float y;
	float width;
	float height;
	BtrcShimAccessible* nodes;
	int count;
	int capacity;
	BtrcShimAccessible* pending;
	int pendingCount;
	int pendingCapacity;
	unsigned long long revision;
	struct BtrcShimAccessibleView* next;
} BtrcShimAccessibleView;

/* What the platform API reports for one exposed element (exposed*). */
typedef struct BtrcShimExposed {
	char role[64];
	char subrole[64];
	char label[256];
	char value[256];
	int depth;
	bool enabled;
	bool focused;
	double x;
	double y;
	double width;
	double height;
} BtrcShimExposed;

/* Called from BTRC. The frame of `view` and each element's frame are in
 * points: the view's in the window, the elements' in the view. */
void btrcShimAccessibilityBegin(BtrcShimWindow* window, unsigned int view, float x, float y, float width, float height);
void btrcShimAccessibilityAdd(BtrcShimWindow* window, unsigned int view, long long key, long long parent, int role, const char* label, const char* value, const char* hint, float x, float y, float width, float height, unsigned int state, double minimum, double maximum, double current);
bool btrcShimAccessibilityCommit(BtrcShimWindow* window, unsigned int view);
void btrcShimAccessibilityAnnounce(BtrcShimWindow* window, const char* text, bool assertive);
void btrcShimAccessibilityRemove(BtrcShimWindow* window, unsigned int view);
/* The platform API's name, as "AT-SPI2". */
const char* btrcShimAccessibilityPlatformName(void);
int btrcShimAccessibilityExposedCount(BtrcShimWindow* window, unsigned int view);
/* Reads exposed element `index` into the reading the getters return. */
bool btrcShimAccessibilityRead(BtrcShimWindow* window, unsigned int view, int index);
const char* btrcShimAccessibilityReadRole(void);
const char* btrcShimAccessibilityReadSubrole(void);
const char* btrcShimAccessibilityReadLabel(void);
const char* btrcShimAccessibilityReadValue(void);
int btrcShimAccessibilityReadDepth(void);
bool btrcShimAccessibilityReadEnabled(void);
bool btrcShimAccessibilityReadFocused(void);
double btrcShimAccessibilityReadX(void);
double btrcShimAccessibilityReadY(void);
double btrcShimAccessibilityReadWidth(void);
double btrcShimAccessibilityReadHeight(void);
bool btrcShimAccessibilityPerform(BtrcShimWindow* window, unsigned int view, int index, int action);
/* x and y in view points. */
long long btrcShimAccessibilityKeyAt(BtrcShimWindow* window, unsigned int view, double x, double y);

/* Text input test drivers: each runs the backend's own input-method path,
 * as the platform's input method would, inside the process. */
bool btrcShimWindowDeliverText(BtrcShimWindow* window, const char* text);
bool btrcShimWindowDeliverComposition(BtrcShimWindow* window, const char* text, int start, int length);
bool btrcShimWindowDeliverCommand(BtrcShimWindow* window, const char* name);
bool btrcShimWindowDeliverKey(BtrcShimWindow* window, const char* characters, int keyCode);
/* The caret rectangle the backend gave the input method, in the platform's
 * own coordinates: component 0 x, 1 y, 2 width, 3 height. */
double btrcShimWindowTextInputCaret(BtrcShimWindow* window, int component);
/* The platform text input protocol's name, as "text-input-v3". */
const char* btrcShimTextInputPlatformName(void);

/* Shared helpers for the backends. */
BtrcShimAccessibleView* btrcShimAccessibleViews(BtrcShimWindow* window);
BtrcShimAccessibleView* btrcShimAccessibleViewOf(BtrcShimWindow* window, unsigned int view);
/* The committed element with `key` in the view, or NULL. */
BtrcShimAccessible* btrcShimAccessibleNode(BtrcShimAccessibleView* view, long long key);
/* The innermost element whose frame holds the window point, or NULL. */
BtrcShimAccessible* btrcShimAccessibleHit(BtrcShimAccessibleView* view, double x, double y);
/* Pushes the action event through the backend's queue. */
bool btrcShimAccessibilityRequest(BtrcShimWindow* window, unsigned int view, long long key, int action);
/* Drops every view of a window that is being destroyed. */
void btrcShimAccessibilityForget(BtrcShimWindow* window);
/* Copies at most `size - 1` bytes of `text`, cut at a character boundary. */
void btrcShimAccessibleCopy(char* target, size_t size, const char* text);
/* The shim's TEXT_EDITING offsets count characters (code points); the
 * client is given UTF-8 bytes. These convert an offset into `text`, stopping
 * at its end. */
int btrcShimTextBytes(const char* text, int characters);
int btrcShimTextCharacters(const char* text, int bytes);
/* Whether the element takes the action: press for the pressable roles,
 * increment and decrement for sliders, focus for all, cancel for dialogs
 * and groups. */
bool btrcShimAccessibleTakes(const BtrcShimAccessible* node, int action);

/* Implemented by each backend. */
void btrcShimAccessibilityPublished(BtrcShimWindow* window, BtrcShimAccessibleView* view, bool removed);
void btrcShimAccessibilitySpeak(BtrcShimWindow* window, const char* text, bool assertive);
bool btrcShimAccessibilityPushAction(BtrcShimWindow* window, unsigned int view, long long key, int action);
int btrcShimAccessibilityPlatformCount(BtrcShimWindow* window, BtrcShimAccessibleView* view);
bool btrcShimAccessibilityPlatformRead(BtrcShimWindow* window, BtrcShimAccessibleView* view, int index, BtrcShimExposed* out);
bool btrcShimAccessibilityPlatformPerform(BtrcShimWindow* window, BtrcShimAccessibleView* view, int index, int action);
/* x and y in window points. */
long long btrcShimAccessibilityPlatformKeyAt(BtrcShimWindow* window, BtrcShimAccessibleView* view, double x, double y);
#endif
