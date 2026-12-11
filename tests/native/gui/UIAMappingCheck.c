/* Checks how drawn elements map onto UI Automation (Windows/UIAMapping.h)
 * and the shared element store behind every shim backend
 * (Shim/ShimAccessibility.c), on any host. The backend hooks here record
 * what the store asks of a backend. */
#include "../../../src/stdlib/UI/Native/Windows/UIAMapping.h"

#include <stdio.h>
#include <string.h>

static int failures = 0;

#define CHECK(condition) \
	do { \
		if (!(condition)) { \
			fprintf(stderr, "FAIL %s:%d: %s\n", __FILE__, __LINE__, #condition); \
			failures++; \
		} \
	} while (0)

static int published = 0, removed = 0, pushedAction = 0;
static long long pushedKey = 0;

void btrcShimAccessibilityPublished(BtrcShimWindow *window, BtrcShimAccessibleView *view, bool gone) {
	(void)window;
	(void)view;
	if (gone) { removed++; } else { published++; }
}

void btrcShimAccessibilitySpeak(BtrcShimWindow *window, const char *text, bool assertive) {
	(void)window;
	(void)text;
	(void)assertive;
}

bool btrcShimAccessibilityPushAction(BtrcShimWindow *window, unsigned int view, long long key, int action) {
	(void)window;
	(void)view;
	pushedKey = key;
	pushedAction = action;
	return true;
}

const char *btrcShimAccessibilityPlatformName(void) { return "check"; }

int btrcShimAccessibilityPlatformCount(BtrcShimWindow *window, BtrcShimAccessibleView *view) {
	(void)window;
	return view->count;
}

bool btrcShimAccessibilityPlatformRead(BtrcShimWindow *window, BtrcShimAccessibleView *view, int index, BtrcShimExposed *out) {
	(void)window;
	const BtrcShimAccessible *node = &view->nodes[index];
	btrcShimAccessibleCopy(out->role, sizeof out->role, btrcUiaControlTypeName(btrcUiaControlType(node->role)));
	btrcShimAccessibleCopy(out->label, sizeof out->label, node->label);
	out->depth = node->depth;
	out->x = node->x;
	out->y = node->y;
	return true;
}

bool btrcShimAccessibilityPlatformPerform(BtrcShimWindow *window, BtrcShimAccessibleView *view, int index, int action) {
	return btrcShimAccessibilityRequest(window, view->view, view->nodes[index].key, action);
}

long long btrcShimAccessibilityPlatformKeyAt(BtrcShimWindow *window, BtrcShimAccessibleView *view, double x, double y) {
	(void)window;
	BtrcShimAccessible *hit = btrcShimAccessibleHit(view, x, y);
	return hit ? hit->key : -1;
}

bool btrcShimWindowDeliverText(BtrcShimWindow *window, const char *text) { return window && text; }
bool btrcShimWindowDeliverComposition(BtrcShimWindow *window, const char *text, int start, int length) { return window && text && start >= 0 && length >= 0; }
bool btrcShimWindowDeliverCommand(BtrcShimWindow *window, const char *name) { return window && name; }
bool btrcShimWindowDeliverKey(BtrcShimWindow *window, const char *characters, int keyCode) { return window && characters && keyCode >= 0; }
double btrcShimWindowTextInputCaret(BtrcShimWindow *window, int component) { return window ? component : 0; }
const char *btrcShimTextInputPlatformName(void) { return "check"; }

static BtrcShimAccessible element(int role, unsigned int state) {
	BtrcShimAccessible node;
	memset(&node, 0, sizeof node);
	node.role = role;
	node.state = state;
	node.minimum = 0.0;
	node.maximum = 10.0;
	node.current = 5.0;
	return node;
}

int main(void) {
	/* Control types and patterns. */
	CHECK(btrcUiaControlType(BTRC_SHIM_ACCESSIBLE_BUTTON) == BTRC_UIA_BUTTON);
	CHECK(btrcUiaControlType(BTRC_SHIM_ACCESSIBLE_SWITCH) == BTRC_UIA_BUTTON);
	CHECK(strcmp(btrcUiaLocalizedType(BTRC_SHIM_ACCESSIBLE_SWITCH), "toggle switch") == 0);
	CHECK(btrcUiaControlType(BTRC_SHIM_ACCESSIBLE_SLIDER) == BTRC_UIA_SLIDER);
	CHECK(btrcUiaControlType(BTRC_SHIM_ACCESSIBLE_TEXT_FIELD) == BTRC_UIA_EDIT);
	CHECK(btrcUiaControlType(BTRC_SHIM_ACCESSIBLE_HEADING) == BTRC_UIA_TEXT);
	CHECK(strcmp(btrcUiaLocalizedType(BTRC_SHIM_ACCESSIBLE_HEADING), "heading") == 0);
	CHECK(btrcUiaControlType(BTRC_SHIM_ACCESSIBLE_DIALOG) == BTRC_UIA_WINDOW);
	CHECK(btrcUiaControlType(BTRC_SHIM_ACCESSIBLE_GROUP) == BTRC_UIA_GROUP);
	CHECK(btrcUiaControlType(BTRC_SHIM_ACCESSIBLE_TAB) == BTRC_UIA_TAB_ITEM);
	CHECK(btrcUiaControlType(BTRC_SHIM_ACCESSIBLE_TAB_LIST) == BTRC_UIA_TAB);
	CHECK(btrcUiaLocalizedType(BTRC_SHIM_ACCESSIBLE_BUTTON) == NULL);
	for (int role = BTRC_SHIM_ACCESSIBLE_GROUP; role <= BTRC_SHIM_ACCESSIBLE_DIALOG; role++) {
		CHECK(strlen(btrcUiaControlTypeName(btrcUiaControlType(role))) > 0);
		int patterns = btrcUiaSupports(role, BTRC_UIA_INVOKE_PATTERN) + btrcUiaSupports(role, BTRC_UIA_TOGGLE_PATTERN) +
			btrcUiaSupports(role, BTRC_UIA_RANGE_VALUE_PATTERN) + btrcUiaSupports(role, BTRC_UIA_VALUE_PATTERN);
		CHECK(patterns <= 1);
	}
	CHECK(btrcUiaSupports(BTRC_SHIM_ACCESSIBLE_BUTTON, BTRC_UIA_INVOKE_PATTERN));
	CHECK(btrcUiaSupports(BTRC_SHIM_ACCESSIBLE_CHECKBOX, BTRC_UIA_TOGGLE_PATTERN));
	CHECK(!btrcUiaSupports(BTRC_SHIM_ACCESSIBLE_CHECKBOX, BTRC_UIA_INVOKE_PATTERN));
	CHECK(btrcUiaSupports(BTRC_SHIM_ACCESSIBLE_SLIDER, BTRC_UIA_RANGE_VALUE_PATTERN));
	CHECK(btrcUiaSupports(BTRC_SHIM_ACCESSIBLE_PROGRESS, BTRC_UIA_RANGE_VALUE_PATTERN));
	CHECK(btrcUiaSupports(BTRC_SHIM_ACCESSIBLE_TEXT_FIELD, BTRC_UIA_VALUE_PATTERN));
	CHECK(!btrcUiaSupports(BTRC_SHIM_ACCESSIBLE_TEXT, BTRC_UIA_VALUE_PATTERN));

	/* Toggle state and the actions pattern calls ask for. */
	CHECK(btrcUiaToggleState(0) == BTRC_UIA_TOGGLE_OFF);
	CHECK(btrcUiaToggleState(BTRC_SHIM_ACCESSIBLE_CHECKED) == BTRC_UIA_TOGGLE_ON);
	CHECK(btrcUiaToggleState(BTRC_SHIM_ACCESSIBLE_MIXED | BTRC_SHIM_ACCESSIBLE_CHECKED) == BTRC_UIA_TOGGLE_INDETERMINATE);
	BtrcShimAccessible button = element(BTRC_SHIM_ACCESSIBLE_BUTTON, 0);
	BtrcShimAccessible disabled = element(BTRC_SHIM_ACCESSIBLE_BUTTON, BTRC_SHIM_ACCESSIBLE_DISABLED);
	BtrcShimAccessible box = element(BTRC_SHIM_ACCESSIBLE_CHECKBOX, BTRC_SHIM_ACCESSIBLE_CHECKED);
	BtrcShimAccessible slider = element(BTRC_SHIM_ACCESSIBLE_SLIDER, 0);
	BtrcShimAccessible progress = element(BTRC_SHIM_ACCESSIBLE_PROGRESS, 0);
	BtrcShimAccessible text = element(BTRC_SHIM_ACCESSIBLE_TEXT, 0);
	CHECK(btrcUiaInvokeAction(&button) == BTRC_SHIM_ACCESSIBLE_ACTION_PRESS);
	CHECK(btrcUiaInvokeAction(&disabled) == BTRC_SHIM_ACCESSIBLE_ACTION_NONE);
	CHECK(btrcUiaInvokeAction(&box) == BTRC_SHIM_ACCESSIBLE_ACTION_PRESS);
	CHECK(btrcUiaInvokeAction(&text) == BTRC_SHIM_ACCESSIBLE_ACTION_NONE);
	CHECK(btrcUiaRangeAction(&slider, 6.0) == BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT);
	CHECK(btrcUiaRangeAction(&slider, 1.0) == BTRC_SHIM_ACCESSIBLE_ACTION_DECREMENT);
	CHECK(btrcUiaRangeAction(&slider, 5.0) == BTRC_SHIM_ACCESSIBLE_ACTION_NONE);
	CHECK(btrcUiaRangeAction(&progress, 6.0) == BTRC_SHIM_ACCESSIBLE_ACTION_NONE);
	CHECK(!btrcUiaRangeReadOnly(&slider) && btrcUiaRangeReadOnly(&progress));
	CHECK(btrcUiaRangeStep(&slider) == 1.0);
	CHECK(btrcUiaFocusable(&button) && !btrcUiaFocusable(&disabled) && !btrcUiaFocusable(&text));

	/* The shared store: depth, frames in window points, hit testing, actions. */
	BtrcShimWindow *window = (BtrcShimWindow *)(void *)&failures;
	btrcShimAccessibilityBegin(window, 7u, 10.0f, 20.0f, 300.0f, 200.0f);
	btrcShimAccessibilityAdd(window, 7u, 1, -1, BTRC_SHIM_ACCESSIBLE_GROUP, "Player", "", "", 0, 0, 300, 200, 0, 0, 0, 0);
	btrcShimAccessibilityAdd(window, 7u, 2, 1, BTRC_SHIM_ACCESSIBLE_BUTTON, "Play", "", "Starts playback", 20, 20, 100, 32, 0, 0, 0, 0);
	btrcShimAccessibilityAdd(window, 7u, 3, 1, BTRC_SHIM_ACCESSIBLE_SLIDER, "Volume", "", "", 20, 62, 200, 24, 0, 0, 10, 5);
	btrcShimAccessibilityAdd(window, 7u, 4, 1, BTRC_SHIM_ACCESSIBLE_CHECKBOX, "Mute", "", "", 20, 96, 24, 24, BTRC_SHIM_ACCESSIBLE_DISABLED, 0, 0, 0);
	CHECK(btrcShimAccessibilityCommit(window, 7u));
	CHECK(published == 1);
	CHECK(btrcShimAccessibilityExposedCount(window, 7u) == 4);
	CHECK(btrcShimAccessibilityRead(window, 7u, 1));
	CHECK(strcmp(btrcShimAccessibilityReadRole(), "Button") == 0 && strcmp(btrcShimAccessibilityReadLabel(), "Play") == 0);
	CHECK(btrcShimAccessibilityReadDepth() == 1 && btrcShimAccessibilityReadX() == 20.0 && btrcShimAccessibilityReadY() == 20.0);
	BtrcShimAccessibleView *view = btrcShimAccessibleViewOf(window, 7u);
	CHECK(view != NULL && view->nodes[1].x == 30.0f && view->nodes[1].y == 40.0f);
	CHECK(btrcShimAccessibilityKeyAt(window, 7u, 30.0, 30.0) == 2);
	CHECK(btrcShimAccessibilityKeyAt(window, 7u, 40.0, 70.0) == 3);
	CHECK(btrcShimAccessibilityKeyAt(window, 7u, 250.0, 150.0) == 1);
	CHECK(btrcShimAccessibilityPerform(window, 7u, 2, BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT) && pushedKey == 3 && pushedAction == BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT);
	CHECK(!btrcShimAccessibilityPerform(window, 7u, 1, BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT));
	CHECK(!btrcShimAccessibilityPerform(window, 7u, 3, BTRC_SHIM_ACCESSIBLE_ACTION_PRESS));
	CHECK(btrcShimAccessibilityPerform(window, 7u, 0, BTRC_SHIM_ACCESSIBLE_ACTION_CANCEL) && pushedKey == 1);
	btrcShimAccessibilityRemove(window, 7u);
	CHECK(removed == 1 && btrcShimAccessibilityExposedCount(window, 7u) == 0);
	if (failures == 0) { printf("PASS: UI Automation mapping and the shared element store\n"); }
	return failures == 0 ? 0 : 1;
}
