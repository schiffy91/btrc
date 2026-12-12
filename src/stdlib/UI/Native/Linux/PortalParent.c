/* The desktop portal's parent window, from whichever toolkit runs
 * (Shim/ShimPortal.h). NULL when that toolkit cannot name its windows. */
#include "PortalParent.h"
#include "../Shim/ShimPortal.h"
#include <stddef.h>

BtrcDialogParent *btrcDialogParentOpen(BtrcShimWindow *parent) {
    return parent ? (BtrcDialogParent *)btrcShimPortalExport(parent) : NULL;
}

const char *btrcDialogParentIdentifier(BtrcDialogParent *parent) {
    return btrcShimPortalIdentifier((BtrcShimWindowExport *)parent);
}

void btrcDialogParentRelease(BtrcDialogParent *parent) {
    if (parent) { btrcShimPortalRelease((BtrcShimWindowExport *)parent); }
}
