/* The Qt toolkit module (libbtrc-toolkit-qt.so): Qt 6 Widgets as a shim
 * provider table (Shim/ShimToolkit.h). It has every required family, the
 * canvas, shared frame, external control and portal families, and no
 * material family: Qt Widgets cannot blur what lies behind a widget. */
#include "Qt.h"
#include <stdio.h>
#include <unistd.h>

namespace {

#define ENTRY(type, function, member, parameters, arguments) .member = function,
#define ENTRY_VOID(function, member, parameters, arguments) .member = function,

const BtrcShimCoreFamily core = {.size = sizeof(BtrcShimCoreFamily), BTRC_SHIM_CORE(ENTRY, ENTRY_VOID)};
const BtrcShimControlsFamily controls = {.size = sizeof(BtrcShimControlsFamily), BTRC_SHIM_CONTROLS(ENTRY, ENTRY_VOID)};
const BtrcShimSurfaceFamily surface = {.size = sizeof(BtrcShimSurfaceFamily), BTRC_SHIM_SURFACE(ENTRY, ENTRY_VOID)};

/* Qt starts where a Wayland compositor's socket or an X display is named;
 * it ends the process when it cannot open the display it chose. */
bool probe(char* reason, unsigned int reasonSize) {
	const char* wayland = getenv("WAYLAND_DISPLAY");
	const char* x11 = getenv("DISPLAY");
	if (x11 != nullptr && x11[0] != '\0') { return true; }
	if (wayland == nullptr || wayland[0] == '\0') {
		snprintf(reason, reasonSize, "neither WAYLAND_DISPLAY nor DISPLAY names a display for Qt");
		return false;
	}
	if (wayland[0] == '/' && access(wayland, F_OK) == 0) { return true; }
	const char* directory = getenv("XDG_RUNTIME_DIR");
	char path[4096];
	snprintf(path, sizeof path, "%s/%s", directory == nullptr ? "" : directory, wayland);
	if (directory == nullptr || access(path, F_OK) != 0) {
		snprintf(reason, reasonSize, "no Wayland compositor socket at %s", path);
		return false;
	}
	return true;
}

const BtrcShimToolkit toolkit = {
	.size = sizeof(BtrcShimToolkit),
	.abiVersion = BTRC_SHIM_TOOLKIT_ABI,
	.name = "qt",
	.probe = probe,
	.core = &core,
	.controls = &controls,
	.surface = &surface,
	.canvas = &btrcQtCanvasFamily,
	.material = nullptr,
	.sharedFrame = &btrcQtSharedFrameFamily,
	.accessibility = nullptr,
	.external = &btrcQtExternalFamily,
	.portal = &btrcQtPortalFamily,
	.host = nullptr,
	.toolbar = nullptr,
	.split = nullptr,
	.table = nullptr,
	.popover = nullptr,
	.dialog = nullptr,
	.tabs = nullptr,
	.backdrop = nullptr,
	.accessibilityHooks = nullptr,
	.connect = nullptr,
};

} // namespace

extern "C" BTRC_SHIM_TOOLKIT_EXPORT const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion);

extern "C" BTRC_SHIM_TOOLKIT_EXPORT const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion) { return abiVersion == BTRC_SHIM_TOOLKIT_ABI ? &toolkit : nullptr; }
