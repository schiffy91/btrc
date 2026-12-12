/* A toolkit table whose every function only counts its calls, for testing
 * the dispatcher (src/stdlib/UI/Native/Shim/ShimDispatch.c) without a window
 * system. Each file that includes it gets its own counter and records. */
#ifndef BTRC_FAKE_TOOLKIT_H
#define BTRC_FAKE_TOOLKIT_H
#include "Shim/ShimToolkit.h"

static int fakeCalls = 0;

#define FAKE_FUNCTION(type, function, member, parameters, arguments) \
	static type fake_##member parameters { fakeCalls++; return (type)0; }
#define FAKE_VOID_FUNCTION(function, member, parameters, arguments) \
	static void fake_##member parameters { fakeCalls++; }
BTRC_SHIM_CORE(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_CONTROLS(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_SURFACE(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_CANVAS(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_MATERIAL(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_SHARED_FRAME(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_ACCESSIBILITY(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_EXTERNAL(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_PORTAL(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_HOST(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_TOOLBAR(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_SPLIT(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_TABLE(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_POPOVER(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_DIALOG(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_TABS(FAKE_FUNCTION, FAKE_VOID_FUNCTION)
BTRC_SHIM_BACKDROP(FAKE_FUNCTION, FAKE_VOID_FUNCTION)

#define FAKE_ENTRY(type, function, member, parameters, arguments) .member = fake_##member,
#define FAKE_VOID_ENTRY(function, member, parameters, arguments) .member = fake_##member,
static BtrcShimCoreFamily fakeCore = {.size = sizeof(BtrcShimCoreFamily), BTRC_SHIM_CORE(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimControlsFamily fakeControls = {.size = sizeof(BtrcShimControlsFamily), BTRC_SHIM_CONTROLS(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimSurfaceFamily fakeSurface = {.size = sizeof(BtrcShimSurfaceFamily), BTRC_SHIM_SURFACE(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimCanvasFamily fakeCanvas = {.size = sizeof(BtrcShimCanvasFamily), BTRC_SHIM_CANVAS(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimMaterialFamily fakeMaterial = {.size = sizeof(BtrcShimMaterialFamily), BTRC_SHIM_MATERIAL(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimSharedFrameFamily fakeSharedFrame = {.size = sizeof(BtrcShimSharedFrameFamily), BTRC_SHIM_SHARED_FRAME(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimAccessibilityFamily fakeAccessibility = {.size = sizeof(BtrcShimAccessibilityFamily), BTRC_SHIM_ACCESSIBILITY(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimExternalFamily fakeExternal = {.size = sizeof(BtrcShimExternalFamily), BTRC_SHIM_EXTERNAL(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimPortalFamily fakePortal = {.size = sizeof(BtrcShimPortalFamily), BTRC_SHIM_PORTAL(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimHostFamily fakeHost = {.size = sizeof(BtrcShimHostFamily), BTRC_SHIM_HOST(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimToolbarFamily fakeToolbar = {.size = sizeof(BtrcShimToolbarFamily), BTRC_SHIM_TOOLBAR(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimSplitFamily fakeSplit = {.size = sizeof(BtrcShimSplitFamily), BTRC_SHIM_SPLIT(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimTableFamily fakeTable = {.size = sizeof(BtrcShimTableFamily), BTRC_SHIM_TABLE(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimPopoverFamily fakePopover = {.size = sizeof(BtrcShimPopoverFamily), BTRC_SHIM_POPOVER(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimDialogFamily fakeDialog = {.size = sizeof(BtrcShimDialogFamily), BTRC_SHIM_DIALOG(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimTabsFamily fakeTabs = {.size = sizeof(BtrcShimTabsFamily), BTRC_SHIM_TABS(FAKE_ENTRY, FAKE_VOID_ENTRY)};
static BtrcShimBackdropFamily fakeBackdrop = {.size = sizeof(BtrcShimBackdropFamily), BTRC_SHIM_BACKDROP(FAKE_ENTRY, FAKE_VOID_ENTRY)};
#endif
