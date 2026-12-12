/* The first-party Wayland toolkit as a shim provider table
 * (Shim/ShimToolkit.h): the toolkit linked into every Linux program. */
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif
#include "../../Shim/ShimBuiltinNames.h"
#include "../../Shim/ShimToolkit.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

extern const BtrcShimToolkit btrcShimBuiltinToolkit;

#define BTRC_SHIM_ENTRY(type, function, member, parameters, arguments) .member = function,
#define BTRC_SHIM_ENTRY_VOID(function, member, parameters, arguments) .member = function,

static const BtrcShimCoreFamily core = {.size = sizeof(BtrcShimCoreFamily), BTRC_SHIM_CORE(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimControlsFamily controls = {.size = sizeof(BtrcShimControlsFamily), BTRC_SHIM_CONTROLS(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimSurfaceFamily surface = {.size = sizeof(BtrcShimSurfaceFamily), BTRC_SHIM_SURFACE(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimCanvasFamily canvas = {.size = sizeof(BtrcShimCanvasFamily), BTRC_SHIM_CANVAS(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimMaterialFamily material = {.size = sizeof(BtrcShimMaterialFamily), BTRC_SHIM_MATERIAL(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimAccessibilityFamily accessibility = {.size = sizeof(BtrcShimAccessibilityFamily), BTRC_SHIM_ACCESSIBILITY(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimExternalFamily external = {.size = sizeof(BtrcShimExternalFamily), BTRC_SHIM_EXTERNAL(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimPortalFamily portal = {.size = sizeof(BtrcShimPortalFamily), BTRC_SHIM_PORTAL(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};
static const BtrcShimAccessibilityHooksFamily accessibilityHooks = {.size = sizeof(BtrcShimAccessibilityHooksFamily), BTRC_SHIM_ACCESSIBILITY_HOOKS(BTRC_SHIM_ENTRY, BTRC_SHIM_ENTRY_VOID)};

/* A compositor is reachable when the socket Wire.c would connect to exists,
 * or the session handed over a connected one. */
static bool probe(char* reason, unsigned int reasonSize) {
	if (getenv("WAYLAND_SOCKET") != NULL) { return true; }
	const char* name = getenv("WAYLAND_DISPLAY");
	if (name == NULL || name[0] == '\0') { name = "wayland-0"; }
	char path[4096];
	if (name[0] == '/') {
		snprintf(path, sizeof path, "%s", name);
	} else {
		const char* directory = getenv("XDG_RUNTIME_DIR");
		if (directory == NULL || directory[0] != '/') {
			snprintf(reason, reasonSize, "XDG_RUNTIME_DIR is not set, so no Wayland socket can be found");
			return false;
		}
		snprintf(path, sizeof path, "%s/%s", directory, name);
	}
	if (access(path, F_OK) != 0) {
		snprintf(reason, reasonSize, "no Wayland compositor socket at %s", path);
		return false;
	}
	return true;
}

const BtrcShimToolkit btrcShimBuiltinToolkit = {
	.size = sizeof(BtrcShimToolkit),
	.abiVersion = BTRC_SHIM_TOOLKIT_ABI,
	.name = "wayland",
	.probe = probe,
	.core = &core,
	.controls = &controls,
	.surface = &surface,
	.canvas = &canvas,
	.material = &material,
	.sharedFrame = NULL,
	.accessibility = &accessibility,
	.external = &external,
	.portal = &portal,
	.accessibilityHooks = &accessibilityHooks,
};
