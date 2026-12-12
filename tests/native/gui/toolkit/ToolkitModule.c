/* A toolkit module for the dispatcher test, built once per variant:
 * -DMODULE_NAME="\"name\"" and -DMODULE_VARIANT=<one of the values below>. */
#include <stdio.h>
#include "FakeToolkit.h"

enum { MODULE_GOOD, MODULE_UNSET_MEMBER, MODULE_OLD_ABI, MODULE_REFUSES, MODULE_NO_TABLE, MODULE_SHORT_FAMILY, MODULE_FIRST_TABLE, MODULE_VIEWS, MODULE_NO_HOST, MODULE_ACCESSIBLE_TABLE, MODULE_STORE };

static unsigned int moduleWindowId(BtrcShimWindow* window) {
	(void)window;
	return 42u;
}

static int externalMark;

static void* moduleExternalState(BtrcShimControl* control) {
	(void)control;
	return &externalMark;
}

static bool probe(char* reason, unsigned int reasonSize) {
	if (MODULE_VARIANT == MODULE_REFUSES) {
		snprintf(reason, reasonSize, "no display here");
		return false;
	}
	return true;
}

/* The composite views forward: the toolbar a module makes is its own. */
static int toolbarMade;

static BtrcShimControl* moduleToolbarCreate(BtrcShimWindow* window, unsigned int id) {
	(void)window;
	(void)id;
	return (BtrcShimControl*)&toolbarMade;
}

static const char* moduleBackdropLimitation(void) { return "module backdrop"; }

/* Publishing through the program's element store: the module takes the
 * store from the host services and answers the hooks the store calls. */
static const BtrcShimHostServices* services;
static BtrcShimAccessibilityFamily storeAccessibility;
static bool publishedFromStore = false;

static const char* modulePlatformName(void) { return "module platform"; }

static void modulePublished(BtrcShimWindow* window, BtrcShimAccessibleView* view, bool removed) {
	publishedFromStore = !removed && services->accessibleViewOf(window, view->view) == view && services->accessibleNode(view, 2) != NULL;
}

static void moduleSpeak(BtrcShimWindow* window, const char* text, bool assertive) {
	(void)window;
	(void)text;
	(void)assertive;
}

static bool modulePushAction(BtrcShimWindow* window, unsigned int view, long long key, int action) {
	(void)window;
	(void)action;
	return view == 7u && key == 2;
}

/* Ten per element the store kept, once it published them. */
static int modulePlatformCount(BtrcShimWindow* window, BtrcShimAccessibleView* view) {
	(void)window;
	return publishedFromStore ? view->count * 10 : -1;
}

static bool modulePlatformRead(BtrcShimWindow* window, BtrcShimAccessibleView* view, int index, BtrcShimExposed* out) {
	(void)window;
	(void)view;
	(void)index;
	(void)out;
	return false;
}

static bool modulePlatformPerform(BtrcShimWindow* window, BtrcShimAccessibleView* view, int index, int action) {
	(void)window;
	(void)view;
	(void)index;
	(void)action;
	return false;
}

/* x and y in window points, as the store keeps the elements. */
static long long modulePlatformKeyAt(BtrcShimWindow* window, BtrcShimAccessibleView* view, double x, double y) {
	(void)window;
	BtrcShimAccessible* node = services->accessibleHit(view, x, y);
	return node == NULL ? -1 : node->key;
}

static const BtrcShimAccessibilityHooksFamily moduleHooks = {
	.size = sizeof(BtrcShimAccessibilityHooksFamily),
	.accessibilityPublished = modulePublished,
	.accessibilitySpeak = moduleSpeak,
	.accessibilityPushAction = modulePushAction,
	.accessibilityPlatformCount = modulePlatformCount,
	.accessibilityPlatformRead = modulePlatformRead,
	.accessibilityPlatformPerform = modulePlatformPerform,
	.accessibilityPlatformKeyAt = modulePlatformKeyAt,
};

static BtrcShimToolkit table;

static void moduleConnect(const BtrcShimHostServices* given) {
	services = given;
	if (MODULE_VARIANT != MODULE_STORE || given->store == NULL) { return; }
	storeAccessibility = *given->store;
	storeAccessibility.accessibilityPlatformName = modulePlatformName;
	table.accessibility = &storeAccessibility;
	table.accessibilityHooks = &moduleHooks;
}

static BtrcShimToolkit table = {
	.size = sizeof(BtrcShimToolkit),
	.abiVersion = BTRC_SHIM_TOOLKIT_ABI,
	.name = MODULE_NAME,
	.probe = probe,
	.core = &fakeCore,
	.controls = &fakeControls,
	.surface = &fakeSurface,
	.canvas = NULL,
	.material = &fakeMaterial,
	.sharedFrame = NULL,
	.accessibility = &fakeAccessibility,
	.external = &fakeExternal,
	.portal = NULL,
	.connect = moduleConnect,
};

BTRC_SHIM_TOOLKIT_EXPORT const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion);

BTRC_SHIM_TOOLKIT_EXPORT const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion) {
	if (abiVersion != BTRC_SHIM_TOOLKIT_ABI || MODULE_VARIANT == MODULE_NO_TABLE) { return NULL; }
	fakeCore.windowId = moduleWindowId;
	fakeExternal.externalState = moduleExternalState;
	if (MODULE_VARIANT == MODULE_UNSET_MEMBER) { fakeControls.buttonSetTitle = NULL; }
	if (MODULE_VARIANT == MODULE_OLD_ABI) { table.abiVersion = BTRC_SHIM_TOOLKIT_ABI + 1u; }
	if (MODULE_VARIANT == MODULE_SHORT_FAMILY) { fakeMaterial.size = sizeof(unsigned int); }
	/* A provider built before accessibility was appended: its table ends
	 * there, and what lies past its end (accessibility, external, portal)
	 * is not its own. */
	if (MODULE_VARIANT == MODULE_FIRST_TABLE) { table.size = (unsigned int)BTRC_SHIM_TOOLKIT_FIRST_SIZE; }
	(void)fakePortal;
	if (MODULE_VARIANT == MODULE_VIEWS || MODULE_VARIANT == MODULE_NO_HOST || MODULE_VARIANT == MODULE_ACCESSIBLE_TABLE) {
		fakeToolbar.toolbarCreate = moduleToolbarCreate;
		fakeBackdrop.backdropLimitation = moduleBackdropLimitation;
		table.host = MODULE_VARIANT == MODULE_NO_HOST ? NULL : &fakeHost;
		table.toolbar = &fakeToolbar;
		table.split = &fakeSplit;
		table.table = &fakeTable;
		table.popover = &fakePopover;
		table.dialog = &fakeDialog;
		table.tabs = &fakeTabs;
		table.backdrop = &fakeBackdrop;
	}
	/* A provider built before the composite views were appended: its table
	 * ends at portal. */
	if (MODULE_VARIANT == MODULE_ACCESSIBLE_TABLE) { table.size = (unsigned int)offsetof(BtrcShimToolkit, host); }
	if (MODULE_VARIANT == MODULE_STORE) { table.accessibility = NULL; }
	return &table;
}
