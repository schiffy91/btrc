/* The WinUI 3 toolkit module, btrc-toolkit-winui.dll (../../Shim/ShimToolkit.h).
 *
 * Its window system is Win32's, compiled into the module: windows, events,
 * menus, dialogs, clipboard, the GPU surface (for now: surfaceSource),
 * the canvas and the shared frame are the Win32 toolkit's. Its controls are WinUI 3 elements, each in
 * a XAML island of its own (WinUIControls.c). The probe starts the Windows
 * Runtime, checks the metadata reader on Windows.Foundation, bootstraps the
 * Windows App Runtime and resolves every interface the toolkit calls; any
 * failure names its cause, and automatic selection goes on to win32. */
#include "../../Shim/ShimBuiltinNames.h"
#include "../../Shim/ShimToolkit.h"
#include "WinUIPrivate.h"
#include "WinUIControls.h"
#include <stdio.h>

static char failure[512];

static bool probe(char* reason, unsigned int reasonSize) {
	if (!btrcRtStart(reason, reasonSize) || !btrcRtSelfTest(reason, reasonSize) || !btrcXamlBootstrap(reason, reasonSize)) { return false; }
	if (!btrcRtResolve("", reason, reasonSize)) {
		btrcXamlBootstrapShutdown();
		return false;
	}
	return true;
}

/* Win32's start, then XAML's on the same thread. */
static bool start(void) {
	if (!btrcShimInit()) { return false; }
	if (!btrcXamlStart(failure, sizeof failure)) {
		btrcWinFail(failure);
		return false;
	}
	return true;
}

#define BTRC_SHIM_ENTRY(type, function, member, parameters, arguments) .member = function,
#define BTRC_SHIM_ENTRY_VOID(function, member, parameters, arguments) .member = function,

/* The GPU view's surface: the hook for SwapChainPanel (native-and-themed-ui.md,
 * 8.5). Today it is Win32's, the content window's HWND, because Vulkan, the
 * only Windows GPU backend, cannot present to a composition swap chain. Once
 * the Direct3D 12 backend lands with a surface kind for a SwapChainPanel,
 * this function creates the panel in a XAML island over the content window,
 * returns that kind with the panel's ISwapChainPanelNative, and leaves
 * SetSwapChain, resizing and CompositionScale to the backend. A backend that
 * cannot take the panel still gets the HWND from here. */
static bool surfaceSource(BtrcShimWindow* window, BtrcGpuSurfaceSource* source) { return btrcShimWindowSurfaceSource(window, source); }

static BtrcShimCoreFamily core = {.size = sizeof(BtrcShimCoreFamily), BTRC_SHIM_CORE(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimSurfaceFamily surface = {.size = sizeof(BtrcShimSurfaceFamily), .windowSurfaceSource = surfaceSource};
static const BtrcShimCanvasFamily canvas = {.size = sizeof(BtrcShimCanvasFamily), BTRC_SHIM_CANVAS(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimSharedFrameFamily sharedFrame = {.size = sizeof(BtrcShimSharedFrameFamily), BTRC_SHIM_SHARED_FRAME(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};

static const BtrcShimControlsFamily controls = {
	.size = sizeof(BtrcShimControlsFamily),
	.controlDestroy = btrcShimControlDestroy,
	.controlSetEnabled = btrcXamlControlSetEnabled,
	.controlSetToolTip = btrcXamlControlSetToolTip,
	.controlSetAccessibilityLabel = btrcXamlControlSetAccessibilityLabel,
	.controlFocus = btrcXamlControlFocus,
	.controlSetFont = btrcXamlControlSetFont,
	.controlNaturalWidth = btrcXamlControlNaturalWidth,
	.controlNaturalHeight = btrcXamlControlNaturalHeight,
	.controlNaturalHeightFor = btrcXamlControlNaturalHeightFor,
	.windowBeginPlacement = btrcShimWindowBeginPlacement,
	.windowPlace = btrcShimWindowPlace,
	.windowPlaceHole = btrcShimWindowPlaceHole,
	.windowEndPlacement = btrcShimWindowEndPlacement,
	.windowDrawControls = btrcShimWindowDrawControls,
	.buttonCreate = btrcXamlButtonCreate,
	.buttonSetTitle = btrcXamlButtonSetTitle,
	.buttonSetCentered = btrcXamlButtonSetCentered,
	.buttonBeginSymbol = btrcXamlButtonBeginSymbol,
	.buttonSymbolLine = btrcXamlButtonSymbolLine,
	.buttonSymbolTriangle = btrcXamlButtonSymbolTriangle,
	.buttonSymbolRectangle = btrcXamlButtonSymbolRectangle,
	.buttonSymbolCircle = btrcXamlButtonSymbolCircle,
	.buttonSetBordered = btrcXamlButtonSetBordered,
	.buttonSetSelected = btrcXamlButtonSetSelected,
	.buttonSetTransparent = btrcXamlButtonSetTransparent,
	.buttonSetRole = btrcXamlButtonSetRole,
	.labelCreate = btrcXamlLabelCreate,
	.labelSetText = btrcXamlLabelSetText,
	.labelSetSecondary = btrcXamlLabelSetSecondary,
	.labelSetCentered = btrcXamlLabelSetCentered,
	.labelSetWrapping = btrcXamlLabelSetWrapping,
	.labelSetMonospacedDigits = btrcXamlLabelSetMonospacedDigits,
	.labelSetColor = btrcXamlLabelSetColor,
	.labelSetAlignment = btrcXamlLabelSetAlignment,
	.spinnerCreate = btrcXamlSpinnerCreate,
	.spinnerSetRunning = btrcXamlSpinnerSetRunning,
	.spinnerSetColor = btrcXamlSpinnerSetColor,
	.levelCreate = btrcXamlLevelCreate,
	.levelSetValue = btrcXamlLevelSetValue,
	.sliderCreate = btrcXamlSliderCreate,
	.sliderSet = btrcXamlSliderSet,
	.sliderSetAccentColor = btrcXamlSliderSetAccentColor,
	.sliderSetTrackColor = btrcXamlSliderSetTrackColor,
	.selectCreate = btrcXamlSelectCreate,
	.selectClear = btrcXamlSelectClear,
	.selectAppend = btrcXamlSelectAppend,
	.selectShow = btrcXamlSelectShow,
	.selectDismiss = btrcXamlSelectDismiss,
	.selectNaturalWidth = btrcXamlSelectNaturalWidth,
	.textCreate = btrcXamlTextCreate,
	.textSet = btrcXamlTextSet,
	.textSetPlaceholder = btrcXamlTextSetPlaceholder,
	.textSetAlignment = btrcXamlTextSetAlignment,
	.textSetBorderless = btrcXamlTextSetBorderless,
	.pictureCreate = btrcXamlPictureCreate,
	.pictureSet = btrcXamlPictureSet,
	.fillCreate = btrcXamlFillCreate,
	.fillSet = btrcXamlFillSet,
	.fillSetBorder = btrcXamlFillSetBorder,
	.scrollbarCreate = btrcXamlScrollbarCreate,
	.scrollbarSet = btrcXamlScrollbarSet,
};

static const BtrcShimAccessibilityHooksFamily accessibilityHooks = {.size = sizeof(BtrcShimAccessibilityHooksFamily), BTRC_SHIM_ACCESSIBILITY_HOOKS(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};

static void connect(const BtrcShimHostServices* services);

static BtrcShimToolkit toolkit = {
	.size = sizeof(BtrcShimToolkit),
	.abiVersion = BTRC_SHIM_TOOLKIT_ABI,
	.name = "winui",
	.probe = probe,
	.core = &core,
	.controls = &controls,
	.surface = &surface,
	.canvas = &canvas,
	/* A material sits beneath the drawn content, which on Windows is a
	 * Vulkan swap chain in a child window that cannot show it through. */
	.material = NULL,
	.sharedFrame = &sharedFrame,
	/* Set by connect when the program has an element store. */
	.accessibility = NULL,
	.accessibilityHooks = &accessibilityHooks,
	.connect = connect,
};

/* Drawn accessibility answers from the module's windows over the program's
 * element store (WinUIAccessibility.c). */
static void connect(const BtrcShimHostServices* services) { toolkit.accessibility = btrcWinUIConnect(services); }

BTRC_SHIM_TOOLKIT_EXPORT const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion);

const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion) {
	if (abiVersion != BTRC_SHIM_TOOLKIT_ABI) { return NULL; }
	core.init = start;
	return &toolkit;
}
