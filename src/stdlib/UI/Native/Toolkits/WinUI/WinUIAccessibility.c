/* Drawn accessibility and drawn text input in the WinUI module
 * (native-and-themed-ui.md, 8.7). The element store stays in the program;
 * Win32Accessibility.c, compiled into the module, answers UI Automation and
 * the input method from the module's window procedure and reads the store
 * through the helpers below, which forward to the host services the
 * dispatcher hands the module in connect. */
#include "../../Shim/ShimBuiltinNames.h"
#include "../../Shim/ShimAccessibility.h"
#include "../../Shim/ShimToolkit.h"
#include "WinUIPrivate.h"
#include <stddef.h>
#include <string.h>

static const BtrcShimHostServices* services;

/* Whether the program's services were built with `member`. */
#define BTRC_WINUI_SERVICE(member) (services != NULL && services->size >= offsetof(BtrcShimHostServices, member) + sizeof services->member && services->member != NULL)

static BtrcShimAccessibilityFamily accessibility;

const BtrcShimAccessibilityFamily* btrcWinUIConnect(const BtrcShimHostServices* given) {
	services = given;
	if (!BTRC_WINUI_SERVICE(store)) { return NULL; }
	size_t size = given->store->size < sizeof accessibility ? given->store->size : sizeof accessibility;
	memcpy(&accessibility, given->store, size);
	accessibility.size = (unsigned int)size;
	/* The store's members are the program's; the platform's name and text
	 * input are Win32Accessibility.c's, here in the module. */
	accessibility.accessibilityPlatformName = btrcShimAccessibilityPlatformName;
	accessibility.windowDeliverText = btrcShimWindowDeliverText;
	accessibility.windowDeliverComposition = btrcShimWindowDeliverComposition;
	accessibility.windowDeliverCommand = btrcShimWindowDeliverCommand;
	accessibility.windowDeliverKey = btrcShimWindowDeliverKey;
	accessibility.windowTextInputCaret = btrcShimWindowTextInputCaret;
	accessibility.textInputPlatformName = btrcShimTextInputPlatformName;
	return &accessibility;
}

BtrcShimAccessibleView* btrcShimAccessibleViews(BtrcShimWindow* window) { return BTRC_WINUI_SERVICE(accessibleViews) ? services->accessibleViews(window) : NULL; }

BtrcShimAccessibleView* btrcShimAccessibleViewOf(BtrcShimWindow* window, unsigned int view) { return BTRC_WINUI_SERVICE(accessibleViewOf) ? services->accessibleViewOf(window, view) : NULL; }

BtrcShimAccessible* btrcShimAccessibleNode(BtrcShimAccessibleView* view, long long key) { return BTRC_WINUI_SERVICE(accessibleNode) ? services->accessibleNode(view, key) : NULL; }

BtrcShimAccessible* btrcShimAccessibleHit(BtrcShimAccessibleView* view, double x, double y) { return BTRC_WINUI_SERVICE(accessibleHit) ? services->accessibleHit(view, x, y) : NULL; }

bool btrcShimAccessibleTakes(const BtrcShimAccessible* node, int action) { return BTRC_WINUI_SERVICE(accessibleTakes) && services->accessibleTakes(node, action); }

void btrcShimAccessibilityForget(BtrcShimWindow* window) {
	if (BTRC_WINUI_SERVICE(accessibilityForget)) { services->accessibilityForget(window); }
}

/* An assistive action on an element, as the store asks it: when the
 * element takes it, pushed through the module's queue. */
bool btrcShimAccessibilityRequest(BtrcShimWindow* window, unsigned int view, long long key, int action) {
	BtrcShimAccessible* node = btrcShimAccessibleNode(btrcShimAccessibleViewOf(window, view), key);
	if (!btrcShimAccessibleTakes(node, action)) { return false; }
	return btrcShimAccessibilityPushAction(window, view, key, action);
}

int btrcShimTextBytes(const char* text, int characters) { return BTRC_WINUI_SERVICE(textBytes) ? services->textBytes(text, characters) : 0; }

int btrcShimTextCharacters(const char* text, int bytes) { return BTRC_WINUI_SERVICE(textCharacters) ? services->textCharacters(text, bytes) : 0; }

/* The store's UTF-8 safe copy, which the services do not carry: the same
 * truncation at a character boundary. */
void btrcShimAccessibleCopy(char* target, size_t size, const char* text) {
	if (size == 0u) { return; }
	size_t length = text != NULL ? strlen(text) : 0u;
	if (length >= size) {
		length = size - 1u;
		while (length > 0u && ((unsigned char)text[length] & 0xc0) == 0x80) { length--; }
	}
	if (length > 0u) { memcpy(target, text, length); }
	target[length] = '\0';
}
