/* Toolkit selection (ShimSelection.h) where the shim has exactly one
 * toolkit, linked in: UIKit on iOS and iPadOS, the framework's views on
 * Android. Choosing it by name succeeds; any other name is unavailable. */
#include "ShimSelection.h"
#include <stdio.h>
#include <string.h>

#if defined(__ANDROID__)
#define BTRC_SHIM_ONLY_TOOLKIT "android"
#else
#define BTRC_SHIM_ONLY_TOOLKIT "uikit"
#endif

static bool chosen = false;
static char lastError[256];

bool btrcShimToolkitUse(const char* name) {
	lastError[0] = '\0';
	if (name != NULL && strcmp(name, BTRC_SHIM_ONLY_TOOLKIT) == 0) {
		chosen = true;
		return true;
	}
	snprintf(lastError, sizeof lastError, "only the %s toolkit exists on this platform", BTRC_SHIM_ONLY_TOOLKIT);
	return false;
}

const char* btrcShimToolkitName(void) { return chosen ? BTRC_SHIM_ONLY_TOOLKIT : ""; }

const char* btrcShimToolkitBuiltin(void) { return BTRC_SHIM_ONLY_TOOLKIT; }

const char* btrcShimToolkitError(void) { return lastError; }

bool btrcShimToolkitHas(const char* family) {
	if (!chosen || family == NULL) { return false; }
	return strcmp(family, "canvas") == 0 || strcmp(family, "material") == 0 || strcmp(family, "sharedFrame") == 0 || strcmp(family, "accessibility") == 0;
}
