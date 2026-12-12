/* The part of drawn accessibility every shim backend shares: the committed
 * elements per window and view, the reading the exposed getters return, and
 * hit testing (ShimAccessibility.h).
 *
 * Where a platform has several toolkits (Linux and Windows), this builds into
 * the linked-in one, so its definitions take the btrcShimBuiltin names the
 * dispatcher forwards to. It calls the publishing hooks by their own names,
 * which the dispatcher forwards to the chosen toolkit: the linked-in one, or
 * a module that publishes through this store (BtrcShimHostServices). */
#if !defined(BTRC_SHIM_DISPATCHED) && (defined(_WIN32) || (defined(__linux__) && !defined(__ANDROID__)))
#define BTRC_SHIM_DISPATCHED 1
#endif
#if BTRC_SHIM_DISPATCHED
#include "ShimBuiltinNames.h"
#undef btrcShimAccessibilityPublished
#undef btrcShimAccessibilitySpeak
#undef btrcShimAccessibilityPushAction
#undef btrcShimAccessibilityPlatformCount
#undef btrcShimAccessibilityPlatformRead
#undef btrcShimAccessibilityPlatformPerform
#undef btrcShimAccessibilityPlatformKeyAt
#include "ShimToolkit.h"
#endif
#include "ShimAccessibility.h"
#include <stdlib.h>
#include <string.h>

static BtrcShimAccessibleView* views = NULL;
static BtrcShimExposed reading;

static char* copyText(const char* text) {
	size_t length = text ? strlen(text) : 0;
	char* copy = malloc(length + 1);
	if (!copy) { return NULL; }
	if (length) { memcpy(copy, text, length); }
	copy[length] = 0;
	return copy;
}

static void release(BtrcShimAccessible* nodes, int count) {
	for (int i = 0; i < count; i++) {
		free(nodes[i].label);
		free(nodes[i].value);
		free(nodes[i].hint);
	}
}

BtrcShimAccessibleView* btrcShimAccessibleViews(BtrcShimWindow* window) {
	for (BtrcShimAccessibleView* entry = views; entry; entry = entry->next) {
		if (entry->window == window) { return entry; }
	}
	return NULL;
}

BtrcShimAccessibleView* btrcShimAccessibleViewOf(BtrcShimWindow* window, unsigned int view) {
	for (BtrcShimAccessibleView* entry = views; entry; entry = entry->next) {
		if (entry->window == window && entry->view == view) { return entry; }
	}
	return NULL;
}

void btrcShimAccessibilityBegin(BtrcShimWindow* window, unsigned int view, float x, float y, float width, float height) {
	BtrcShimAccessibleView* entry = btrcShimAccessibleViewOf(window, view);
	if (!entry) {
		entry = calloc(1, sizeof *entry);
		if (!entry) { return; }
		entry->window = window;
		entry->view = view;
		entry->next = views;
		views = entry;
	}
	release(entry->pending, entry->pendingCount);
	entry->pendingCount = 0;
	entry->x = x;
	entry->y = y;
	entry->width = width;
	entry->height = height;
}

void btrcShimAccessibilityAdd(BtrcShimWindow* window, unsigned int view, long long key, long long parent, int role, const char* label, const char* value, const char* hint, float x, float y, float width, float height, unsigned int state, double minimum, double maximum, double current) {
	BtrcShimAccessibleView* entry = btrcShimAccessibleViewOf(window, view);
	if (!entry) { return; }
	if (entry->pendingCount == entry->pendingCapacity) {
		int capacity = entry->pendingCapacity ? entry->pendingCapacity * 2 : 16;
		BtrcShimAccessible* grown = realloc(entry->pending, (size_t)capacity * sizeof *grown);
		if (!grown) { return; }
		entry->pending = grown;
		entry->pendingCapacity = capacity;
	}
	int depth = 0;
	for (int i = entry->pendingCount - 1; i >= 0 && parent >= 0; i--) {
		if (entry->pending[i].key == parent) { depth = entry->pending[i].depth + 1; break; }
	}
	BtrcShimAccessible node = {
		.key = key, .parent = depth == 0 ? -1 : parent, .role = role, .state = state,
		.label = copyText(label), .value = copyText(value), .hint = copyText(hint),
		.x = entry->x + x, .y = entry->y + y, .width = width, .height = height,
		.minimum = minimum, .maximum = maximum, .current = current, .depth = depth};
	if (!node.label || !node.value || !node.hint) {
		release(&node, 1);
		return;
	}
	entry->pending[entry->pendingCount++] = node;
}

bool btrcShimAccessibilityCommit(BtrcShimWindow* window, unsigned int view) {
	BtrcShimAccessibleView* entry = btrcShimAccessibleViewOf(window, view);
	if (!entry) { return false; }
	release(entry->nodes, entry->count);
	BtrcShimAccessible* nodes = entry->nodes;
	int capacity = entry->capacity;
	entry->nodes = entry->pending;
	entry->count = entry->pendingCount;
	entry->capacity = entry->pendingCapacity;
	entry->pending = nodes;
	entry->pendingCount = 0;
	entry->pendingCapacity = capacity;
	entry->revision++;
	btrcShimAccessibilityPublished(window, entry, false);
	return true;
}

void btrcShimAccessibilityAnnounce(BtrcShimWindow* window, const char* text, bool assertive) {
	if (text && *text) { btrcShimAccessibilitySpeak(window, text, assertive); }
}

static void forgetView(BtrcShimAccessibleView* gone) {
	for (BtrcShimAccessibleView** link = &views; *link; link = &(*link)->next) {
		if (*link == gone) { *link = gone->next; break; }
	}
	release(gone->nodes, gone->count);
	release(gone->pending, gone->pendingCount);
	free(gone->nodes);
	free(gone->pending);
	free(gone);
}

void btrcShimAccessibilityRemove(BtrcShimWindow* window, unsigned int view) {
	BtrcShimAccessibleView* entry = btrcShimAccessibleViewOf(window, view);
	if (!entry) { return; }
	release(entry->nodes, entry->count);
	entry->count = 0;
	btrcShimAccessibilityPublished(window, entry, true);
	forgetView(entry);
}

void btrcShimAccessibilityForget(BtrcShimWindow* window) {
	BtrcShimAccessibleView* entry;
	while ((entry = btrcShimAccessibleViews(window)) != NULL) { forgetView(entry); }
}

BtrcShimAccessible* btrcShimAccessibleNode(BtrcShimAccessibleView* view, long long key) {
	if (!view) { return NULL; }
	for (int i = 0; i < view->count; i++) {
		if (view->nodes[i].key == key) { return &view->nodes[i]; }
	}
	return NULL;
}

BtrcShimAccessible* btrcShimAccessibleHit(BtrcShimAccessibleView* view, double x, double y) {
	if (!view) { return NULL; }
	BtrcShimAccessible* found = NULL;
	for (int i = 0; i < view->count; i++) {
		BtrcShimAccessible* node = &view->nodes[i];
		if (x < node->x || y < node->y || x >= node->x + node->width || y >= node->y + node->height) { continue; }
		if (!found || node->depth >= found->depth) { found = node; }
	}
	return found;
}

bool btrcShimAccessibleTakes(const BtrcShimAccessible* node, int action) {
	if (!node || (node->state & BTRC_SHIM_ACCESSIBLE_DISABLED)) { return false; }
	switch (action) {
	case BTRC_SHIM_ACCESSIBLE_ACTION_PRESS:
		return node->role == BTRC_SHIM_ACCESSIBLE_BUTTON || node->role == BTRC_SHIM_ACCESSIBLE_CHECKBOX || node->role == BTRC_SHIM_ACCESSIBLE_RADIO ||
			node->role == BTRC_SHIM_ACCESSIBLE_SWITCH || node->role == BTRC_SHIM_ACCESSIBLE_LINK || node->role == BTRC_SHIM_ACCESSIBLE_LIST_ITEM ||
			node->role == BTRC_SHIM_ACCESSIBLE_TAB || node->role == BTRC_SHIM_ACCESSIBLE_MENU_ITEM;
	case BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT:
	case BTRC_SHIM_ACCESSIBLE_ACTION_DECREMENT:
		return node->role == BTRC_SHIM_ACCESSIBLE_SLIDER;
	case BTRC_SHIM_ACCESSIBLE_ACTION_FOCUS:
		return true;
	case BTRC_SHIM_ACCESSIBLE_ACTION_CANCEL:
		return node->role == BTRC_SHIM_ACCESSIBLE_DIALOG || node->role == BTRC_SHIM_ACCESSIBLE_GROUP;
	default:
		return false;
	}
}

bool btrcShimAccessibilityRequest(BtrcShimWindow* window, unsigned int view, long long key, int action) {
	BtrcShimAccessible* node = btrcShimAccessibleNode(btrcShimAccessibleViewOf(window, view), key);
	if (!btrcShimAccessibleTakes(node, action)) { return false; }
	return btrcShimAccessibilityPushAction(window, view, key, action);
}

int btrcShimTextBytes(const char* text, int characters) {
	int at = 0;
	for (int counted = 0; text && text[at] && counted < characters; counted++) {
		at++;
		while (((unsigned char)text[at] & 0xc0) == 0x80) { at++; }
	}
	return at;
}

int btrcShimTextCharacters(const char* text, int bytes) {
	int counted = 0;
	for (int at = 0; text && text[at] && at < bytes; at++) {
		if (((unsigned char)text[at] & 0xc0) != 0x80) { counted++; }
	}
	return counted;
}

void btrcShimAccessibleCopy(char* target, size_t size, const char* text) {
	if (!size) { return; }
	size_t length = text ? strlen(text) : 0;
	if (length >= size) {
		length = size - 1;
		while (length > 0 && ((unsigned char)text[length] & 0xc0) == 0x80) { length--; }
	}
	if (length) { memcpy(target, text, length); }
	target[length] = 0;
}

int btrcShimAccessibilityExposedCount(BtrcShimWindow* window, unsigned int view) {
	BtrcShimAccessibleView* entry = btrcShimAccessibleViewOf(window, view);
	return entry ? btrcShimAccessibilityPlatformCount(window, entry) : 0;
}

bool btrcShimAccessibilityRead(BtrcShimWindow* window, unsigned int view, int index) {
	memset(&reading, 0, sizeof reading);
	BtrcShimAccessibleView* entry = btrcShimAccessibleViewOf(window, view);
	if (!entry || index < 0) { return false; }
	if (!btrcShimAccessibilityPlatformRead(window, entry, index, &reading)) { return false; }
	reading.x -= entry->x;
	reading.y -= entry->y;
	return true;
}

const char* btrcShimAccessibilityReadRole(void) { return reading.role; }
const char* btrcShimAccessibilityReadSubrole(void) { return reading.subrole; }
const char* btrcShimAccessibilityReadLabel(void) { return reading.label; }
const char* btrcShimAccessibilityReadValue(void) { return reading.value; }
int btrcShimAccessibilityReadDepth(void) { return reading.depth; }
bool btrcShimAccessibilityReadEnabled(void) { return reading.enabled; }
bool btrcShimAccessibilityReadFocused(void) { return reading.focused; }
double btrcShimAccessibilityReadX(void) { return reading.x; }
double btrcShimAccessibilityReadY(void) { return reading.y; }
double btrcShimAccessibilityReadWidth(void) { return reading.width; }
double btrcShimAccessibilityReadHeight(void) { return reading.height; }

bool btrcShimAccessibilityPerform(BtrcShimWindow* window, unsigned int view, int index, int action) {
	BtrcShimAccessibleView* entry = btrcShimAccessibleViewOf(window, view);
	return entry && index >= 0 && btrcShimAccessibilityPlatformPerform(window, entry, index, action);
}

long long btrcShimAccessibilityKeyAt(BtrcShimWindow* window, unsigned int view, double x, double y) {
	BtrcShimAccessibleView* entry = btrcShimAccessibleViewOf(window, view);
	if (!entry) { return -1; }
	return btrcShimAccessibilityPlatformKeyAt(window, entry, entry->x + x, entry->y + y);
}

#if BTRC_SHIM_DISPATCHED
/* The store as the host services offer it to toolkit modules: its own
 * members, and a platform name and text input that a module replaces. */
static const char* storePlatformName(void) { return "none"; }
static bool storeDeliverText(BtrcShimWindow* window, const char* text) {
	(void)window;
	(void)text;
	return false;
}
static bool storeDeliverComposition(BtrcShimWindow* window, const char* text, int start, int length) {
	(void)window;
	(void)text;
	(void)start;
	(void)length;
	return false;
}
static bool storeDeliverCommand(BtrcShimWindow* window, const char* name) {
	(void)window;
	(void)name;
	return false;
}
static bool storeDeliverKey(BtrcShimWindow* window, const char* characters, int keyCode) {
	(void)window;
	(void)characters;
	(void)keyCode;
	return false;
}
static double storeTextInputCaret(BtrcShimWindow* window, int component) {
	(void)window;
	(void)component;
	return 0.0;
}

static const BtrcShimAccessibilityFamily store = {
	.size = sizeof(BtrcShimAccessibilityFamily),
	.accessibilityBegin = btrcShimAccessibilityBegin,
	.accessibilityAdd = btrcShimAccessibilityAdd,
	.accessibilityCommit = btrcShimAccessibilityCommit,
	.accessibilityAnnounce = btrcShimAccessibilityAnnounce,
	.accessibilityRemove = btrcShimAccessibilityRemove,
	.accessibilityPlatformName = storePlatformName,
	.accessibilityExposedCount = btrcShimAccessibilityExposedCount,
	.accessibilityRead = btrcShimAccessibilityRead,
	.accessibilityReadRole = btrcShimAccessibilityReadRole,
	.accessibilityReadSubrole = btrcShimAccessibilityReadSubrole,
	.accessibilityReadLabel = btrcShimAccessibilityReadLabel,
	.accessibilityReadValue = btrcShimAccessibilityReadValue,
	.accessibilityReadDepth = btrcShimAccessibilityReadDepth,
	.accessibilityReadEnabled = btrcShimAccessibilityReadEnabled,
	.accessibilityReadFocused = btrcShimAccessibilityReadFocused,
	.accessibilityReadX = btrcShimAccessibilityReadX,
	.accessibilityReadY = btrcShimAccessibilityReadY,
	.accessibilityReadWidth = btrcShimAccessibilityReadWidth,
	.accessibilityReadHeight = btrcShimAccessibilityReadHeight,
	.accessibilityPerform = btrcShimAccessibilityPerform,
	.accessibilityKeyAt = btrcShimAccessibilityKeyAt,
	.windowDeliverText = storeDeliverText,
	.windowDeliverComposition = storeDeliverComposition,
	.windowDeliverCommand = storeDeliverCommand,
	.windowDeliverKey = storeDeliverKey,
	.windowTextInputCaret = storeTextInputCaret,
	.textInputPlatformName = storePlatformName,
};

const BtrcShimHostServices btrcShimHostServices = {
	.size = sizeof(BtrcShimHostServices),
	.store = &store,
	.accessibleViews = btrcShimAccessibleViews,
	.accessibleViewOf = btrcShimAccessibleViewOf,
	.accessibleNode = btrcShimAccessibleNode,
	.accessibleHit = btrcShimAccessibleHit,
	.accessibleTakes = btrcShimAccessibleTakes,
	.accessibilityForget = btrcShimAccessibilityForget,
	.textBytes = btrcShimTextBytes,
	.textCharacters = btrcShimTextCharacters,
};
#endif
