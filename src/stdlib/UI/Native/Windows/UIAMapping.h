#ifndef BTRC_UIA_MAPPING_H
#define BTRC_UIA_MAPPING_H
/* How a drawn element (ShimAccessibility.h) appears in UI Automation: its
 * control type, the patterns it supports and what each pattern call does.
 * Plain C with UI Automation's numbers spelled out, so a test on any host
 * can check the mapping; Win32Accessibility.c asserts each number against
 * the SDK's own constants. */

#include "../Shim/ShimAccessibility.h"

enum {
	BTRC_UIA_BUTTON = 50000,
	BTRC_UIA_CHECK_BOX = 50002,
	BTRC_UIA_EDIT = 50004,
	BTRC_UIA_HYPERLINK = 50005,
	BTRC_UIA_IMAGE = 50006,
	BTRC_UIA_LIST_ITEM = 50007,
	BTRC_UIA_LIST = 50008,
	BTRC_UIA_MENU_ITEM = 50011,
	BTRC_UIA_PROGRESS_BAR = 50012,
	BTRC_UIA_RADIO_BUTTON = 50013,
	BTRC_UIA_SLIDER = 50015,
	BTRC_UIA_TAB = 50018,
	BTRC_UIA_TAB_ITEM = 50019,
	BTRC_UIA_TEXT = 50020,
	BTRC_UIA_GROUP = 50026,
	BTRC_UIA_WINDOW = 50032,
	BTRC_UIA_PANE = 50033
};

enum {
	BTRC_UIA_INVOKE_PATTERN = 10000,
	BTRC_UIA_VALUE_PATTERN = 10002,
	BTRC_UIA_RANGE_VALUE_PATTERN = 10003,
	BTRC_UIA_TOGGLE_PATTERN = 10015
};

/* ToggleState. */
enum { BTRC_UIA_TOGGLE_OFF = 0, BTRC_UIA_TOGGLE_ON = 1, BTRC_UIA_TOGGLE_INDETERMINATE = 2 };

static inline int btrcUiaControlType(int role) {
	switch (role) {
	case BTRC_SHIM_ACCESSIBLE_BUTTON: return BTRC_UIA_BUTTON;
	case BTRC_SHIM_ACCESSIBLE_CHECKBOX: return BTRC_UIA_CHECK_BOX;
	case BTRC_SHIM_ACCESSIBLE_RADIO: return BTRC_UIA_RADIO_BUTTON;
	case BTRC_SHIM_ACCESSIBLE_SWITCH: return BTRC_UIA_BUTTON;
	case BTRC_SHIM_ACCESSIBLE_SLIDER: return BTRC_UIA_SLIDER;
	case BTRC_SHIM_ACCESSIBLE_TEXT: return BTRC_UIA_TEXT;
	case BTRC_SHIM_ACCESSIBLE_TEXT_FIELD: return BTRC_UIA_EDIT;
	case BTRC_SHIM_ACCESSIBLE_LINK: return BTRC_UIA_HYPERLINK;
	case BTRC_SHIM_ACCESSIBLE_IMAGE: return BTRC_UIA_IMAGE;
	case BTRC_SHIM_ACCESSIBLE_LIST: return BTRC_UIA_LIST;
	case BTRC_SHIM_ACCESSIBLE_LIST_ITEM: return BTRC_UIA_LIST_ITEM;
	case BTRC_SHIM_ACCESSIBLE_HEADING: return BTRC_UIA_TEXT;
	case BTRC_SHIM_ACCESSIBLE_TAB: return BTRC_UIA_TAB_ITEM;
	case BTRC_SHIM_ACCESSIBLE_TAB_LIST: return BTRC_UIA_TAB;
	case BTRC_SHIM_ACCESSIBLE_MENU_ITEM: return BTRC_UIA_MENU_ITEM;
	case BTRC_SHIM_ACCESSIBLE_SCROLL_AREA: return BTRC_UIA_PANE;
	case BTRC_SHIM_ACCESSIBLE_PROGRESS: return BTRC_UIA_PROGRESS_BAR;
	case BTRC_SHIM_ACCESSIBLE_DIALOG: return BTRC_UIA_WINDOW;
	default: return BTRC_UIA_GROUP;
	}
}

/* The programmatic name of a control type, as UI Automation's tools show it. */
static inline const char *btrcUiaControlTypeName(int type) {
	switch (type) {
	case BTRC_UIA_BUTTON: return "Button";
	case BTRC_UIA_CHECK_BOX: return "CheckBox";
	case BTRC_UIA_EDIT: return "Edit";
	case BTRC_UIA_HYPERLINK: return "Hyperlink";
	case BTRC_UIA_IMAGE: return "Image";
	case BTRC_UIA_LIST_ITEM: return "ListItem";
	case BTRC_UIA_LIST: return "List";
	case BTRC_UIA_MENU_ITEM: return "MenuItem";
	case BTRC_UIA_PROGRESS_BAR: return "ProgressBar";
	case BTRC_UIA_RADIO_BUTTON: return "RadioButton";
	case BTRC_UIA_SLIDER: return "Slider";
	case BTRC_UIA_TAB: return "Tab";
	case BTRC_UIA_TAB_ITEM: return "TabItem";
	case BTRC_UIA_TEXT: return "Text";
	case BTRC_UIA_WINDOW: return "Window";
	case BTRC_UIA_PANE: return "Pane";
	default: return "Group";
	}
}

/* A localized control type where the control type alone says too little,
 * or NULL. */
static inline const char *btrcUiaLocalizedType(int role) {
	if (role == BTRC_SHIM_ACCESSIBLE_SWITCH) { return "toggle switch"; }
	if (role == BTRC_SHIM_ACCESSIBLE_HEADING) { return "heading"; }
	if (role == BTRC_SHIM_ACCESSIBLE_DIALOG) { return "dialog"; }
	return NULL;
}

static inline bool btrcUiaSupports(int role, int pattern) {
	switch (pattern) {
	case BTRC_UIA_INVOKE_PATTERN:
		return role == BTRC_SHIM_ACCESSIBLE_BUTTON || role == BTRC_SHIM_ACCESSIBLE_RADIO || role == BTRC_SHIM_ACCESSIBLE_LINK ||
			role == BTRC_SHIM_ACCESSIBLE_LIST_ITEM || role == BTRC_SHIM_ACCESSIBLE_TAB || role == BTRC_SHIM_ACCESSIBLE_MENU_ITEM;
	case BTRC_UIA_TOGGLE_PATTERN: return role == BTRC_SHIM_ACCESSIBLE_CHECKBOX || role == BTRC_SHIM_ACCESSIBLE_SWITCH;
	case BTRC_UIA_RANGE_VALUE_PATTERN: return role == BTRC_SHIM_ACCESSIBLE_SLIDER || role == BTRC_SHIM_ACCESSIBLE_PROGRESS;
	case BTRC_UIA_VALUE_PATTERN: return role == BTRC_SHIM_ACCESSIBLE_TEXT_FIELD;
	default: return false;
	}
}

static inline int btrcUiaToggleState(unsigned int state) {
	if (state & BTRC_SHIM_ACCESSIBLE_MIXED) { return BTRC_UIA_TOGGLE_INDETERMINATE; }
	return (state & BTRC_SHIM_ACCESSIBLE_CHECKED) ? BTRC_UIA_TOGGLE_ON : BTRC_UIA_TOGGLE_OFF;
}

/* The action a pattern call asks of the element, or ACTION_NONE when the
 * element cannot take it (disabled, read only or another role). For
 * RangeValue.SetValue, `requested` is the value asked for: one step up or
 * down toward it, as the element takes steps itself. */
static inline int btrcUiaInvokeAction(const BtrcShimAccessible *node) {
	if (!btrcUiaSupports(node->role, BTRC_UIA_INVOKE_PATTERN) && !btrcUiaSupports(node->role, BTRC_UIA_TOGGLE_PATTERN)) { return BTRC_SHIM_ACCESSIBLE_ACTION_NONE; }
	return btrcShimAccessibleTakes(node, BTRC_SHIM_ACCESSIBLE_ACTION_PRESS) ? BTRC_SHIM_ACCESSIBLE_ACTION_PRESS : BTRC_SHIM_ACCESSIBLE_ACTION_NONE;
}

static inline int btrcUiaRangeAction(const BtrcShimAccessible *node, double requested) {
	if (node->role != BTRC_SHIM_ACCESSIBLE_SLIDER || requested == node->current) { return BTRC_SHIM_ACCESSIBLE_ACTION_NONE; }
	int action = requested > node->current ? BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT : BTRC_SHIM_ACCESSIBLE_ACTION_DECREMENT;
	return btrcShimAccessibleTakes(node, action) ? action : BTRC_SHIM_ACCESSIBLE_ACTION_NONE;
}

static inline bool btrcUiaRangeReadOnly(const BtrcShimAccessible *node) {
	return node->role != BTRC_SHIM_ACCESSIBLE_SLIDER || (node->state & BTRC_SHIM_ACCESSIBLE_DISABLED) != 0;
}

/* The step RangeValue reports: a tenth of the range. */
static inline double btrcUiaRangeStep(const BtrcShimAccessible *node) { return (node->maximum - node->minimum) / 10.0; }

static inline bool btrcUiaFocusable(const BtrcShimAccessible *node) {
	return (node->state & BTRC_SHIM_ACCESSIBLE_DISABLED) == 0 && node->role != BTRC_SHIM_ACCESSIBLE_GROUP && node->role != BTRC_SHIM_ACCESSIBLE_TEXT &&
		node->role != BTRC_SHIM_ACCESSIBLE_IMAGE && node->role != BTRC_SHIM_ACCESSIBLE_HEADING && node->role != BTRC_SHIM_ACCESSIBLE_PROGRESS;
}

#endif
