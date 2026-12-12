#ifndef BTRC_SHIM_SELECTION_H
#define BTRC_SHIM_SELECTION_H
/* Choosing the process's shim toolkit (ShimToolkit.h). The GUI provider
 * decides the order to try (the selection rule in
 * docs/design/native-and-themed-ui.md, section 8.2) and asks for each
 * toolkit here before btrcShimInit. All on the thread that will call
 * btrcShimInit. */
#include <stdbool.h>

/* Makes `name` the process's toolkit when it is linked in or a module of
 * that name loads from the search path ($BTRC_UI_TOOLKIT_PATH, the
 * executable's directory, then <executable>/../lib/btrc), its table is
 * valid for this ABI and its probe succeeds. False otherwise, with the
 * reason in btrcShimToolkitError, and also once a toolkit is chosen: the
 * choice is made once per process. */
bool btrcShimToolkitUse(const char* name);

/* The chosen toolkit's name; "" before one is chosen. btrcShimInit chooses
 * the linked-in toolkit when nothing was chosen before it. */
const char* btrcShimToolkitName(void);

/* The linked-in toolkit's name: "wayland" on Linux, "win32" on Windows,
 * "uikit" on iOS, "android" on Android. */
const char* btrcShimToolkitBuiltin(void);

/* Why the last btrcShimToolkitUse failed; "" when it did not. */
const char* btrcShimToolkitError(void);

/* Whether the chosen toolkit provides an optional family: "canvas",
 * "material" or "sharedFrame". False before a toolkit is chosen. */
bool btrcShimToolkitHas(const char* family);

#endif
