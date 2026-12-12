/* The Win32 common-controls toolkit as a shim provider table
 * (Shim/ShimToolkit.h): the toolkit linked into every Windows program. */
#include "../Shim/ShimBuiltinNames.h"
#include "../Shim/ShimToolkit.h"

extern const BtrcShimToolkit btrcShimBuiltinToolkit;

#define BTRC_SHIM_ENTRY(type, function, member, parameters, arguments) .member = function,
#define BTRC_SHIM_ENTRY_VOID(function, member, parameters, arguments) .member = function,

static const BtrcShimCoreFamily core = {.size = sizeof(BtrcShimCoreFamily), BTRC_SHIM_CORE(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimControlsFamily controls = {.size = sizeof(BtrcShimControlsFamily), BTRC_SHIM_CONTROLS(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimSurfaceFamily surface = {.size = sizeof(BtrcShimSurfaceFamily), BTRC_SHIM_SURFACE(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimCanvasFamily canvas = {.size = sizeof(BtrcShimCanvasFamily), BTRC_SHIM_CANVAS(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimSharedFrameFamily sharedFrame = {.size = sizeof(BtrcShimSharedFrameFamily), BTRC_SHIM_SHARED_FRAME(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimAccessibilityFamily accessibility = {.size = sizeof(BtrcShimAccessibilityFamily), BTRC_SHIM_ACCESSIBILITY(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimAccessibilityHooksFamily accessibilityHooks = {.size = sizeof(BtrcShimAccessibilityHooksFamily), BTRC_SHIM_ACCESSIBILITY_HOOKS(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};

/* Win32 is part of every Windows installation. */
static bool probe(char* reason, unsigned int reasonSize) {
	(void)reason;
	(void)reasonSize;
	return true;
}

const BtrcShimToolkit btrcShimBuiltinToolkit = {
	.size = sizeof(BtrcShimToolkit),
	.abiVersion = BTRC_SHIM_TOOLKIT_ABI,
	.name = "win32",
	.probe = probe,
	.core = &core,
	.controls = &controls,
	.surface = &surface,
	.canvas = &canvas,
	.material = NULL,
	.sharedFrame = &sharedFrame,
	.accessibility = &accessibility,
	.accessibilityHooks = &accessibilityHooks,
};
