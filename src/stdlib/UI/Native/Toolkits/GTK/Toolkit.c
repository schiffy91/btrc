/* The GTK toolkit module (libbtrc-toolkit-gtk.so): GTK 4 and libadwaita as
 * a shim provider table (Shim/ShimToolkit.h). It has every required family,
 * the canvas, shared frame, external control and portal families, and no
 * material family: GTK cannot blur what lies behind a widget. */
#include "Gtk.h"
#include <stdio.h>
#include <unistd.h>

#define ENTRY(type, function, member, parameters, arguments) .member = function,
#define ENTRY_VOID(function, member, parameters, arguments) .member = function,

static const BtrcShimCoreFamily core = {.size = sizeof(BtrcShimCoreFamily), BTRC_SHIM_CORE(ENTRY, ENTRY_VOID)};
static const BtrcShimControlsFamily controls = {.size = sizeof(BtrcShimControlsFamily), BTRC_SHIM_CONTROLS(ENTRY, ENTRY_VOID)};
static const BtrcShimSurfaceFamily surface = {.size = sizeof(BtrcShimSurfaceFamily), BTRC_SHIM_SURFACE(ENTRY, ENTRY_VOID)};

/* GTK starts where a Wayland compositor's socket or an X display is named:
 * opening the display is left to btrcShimInit. */
static bool probe(char* reason, unsigned int reasonSize) {
	const char* wayland = getenv("WAYLAND_DISPLAY");
	const char* x11 = getenv("DISPLAY");
	if (getenv("WAYLAND_SOCKET") != NULL || (x11 != NULL && x11[0] != '\0')) { return true; }
	if (wayland == NULL || wayland[0] == '\0') {
		snprintf(reason, reasonSize, "neither WAYLAND_DISPLAY nor DISPLAY names a display for GTK");
		return false;
	}
	if (wayland[0] == '/' && access(wayland, F_OK) == 0) { return true; }
	const char* directory = getenv("XDG_RUNTIME_DIR");
	char path[4096];
	snprintf(path, sizeof path, "%s/%s", directory == NULL ? "" : directory, wayland);
	if (directory == NULL || access(path, F_OK) != 0) {
		snprintf(reason, reasonSize, "no Wayland compositor socket at %s", path);
		return false;
	}
	return true;
}

static const BtrcShimToolkit toolkit = {
	.size = sizeof(BtrcShimToolkit),
	.abiVersion = BTRC_SHIM_TOOLKIT_ABI,
	.name = "gtk",
	.probe = probe,
	.core = &core,
	.controls = &controls,
	.surface = &surface,
	.canvas = &btrcGtkCanvasFamily,
	.material = NULL,
	.sharedFrame = &btrcGtkSharedFrameFamily,
	.external = &btrcGtkExternalFamily,
	.portal = &btrcGtkPortalFamily,
};

BTRC_SHIM_TOOLKIT_EXPORT const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion);

BTRC_SHIM_TOOLKIT_EXPORT const BtrcShimToolkit* btrcShimToolkitEntry(unsigned int abiVersion) { return abiVersion == BTRC_SHIM_TOOLKIT_ABI ? &toolkit : NULL; }
