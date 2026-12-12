#ifndef BTRC_SHIM_PORTAL_H
#define BTRC_SHIM_PORTAL_H
/* A window named to another process, so that the desktop portal shows its
 * file and folder choosers over it (the portal's parent_window). Linux only;
 * other toolkits leave the family out.
 *
 * Every function belongs to the thread that called btrcShimInit. */
#include "Shim.h"

typedef struct BtrcShimWindowExport BtrcShimWindowExport;
/* Starts naming a shown window, or NULL when the toolkit cannot. The
 * desktop can find the window by its name until the export is released. */
BtrcShimWindowExport* btrcShimPortalExport(BtrcShimWindow* window);
/* The window's name as the portal takes it ("wayland:<handle>" or
 * "x11:<window in hex>"), or NULL while the display server has not answered. */
const char* btrcShimPortalIdentifier(BtrcShimWindowExport* exported);
void btrcShimPortalRelease(BtrcShimWindowExport* exported);
#endif
