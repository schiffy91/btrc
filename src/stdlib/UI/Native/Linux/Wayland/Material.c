/* The material control of the Wayland provider (../../Shim/Material.h). The
 * window has no system view to put beneath its content: the compositor
 * blurs what is behind the window in the material's rectangle
 * (btrcWaylandWindowSetBlur), and the window presents its frame with
 * premultiplied alpha so the blur shows where the frame is transparent.
 * Nothing tints itself, so the caller draws the tint. */
#include "../../Shim/ShimBuiltinNames.h"
#include "Client.h"
#include "Platform.h"
#include "../../Shim/Material.h"

BtrcShimControl *btrcWaylandMaterialCreate(unsigned id);
void btrcWaylandMaterialSetRadius(BtrcShimControl *material, double radius);

const char *btrcShimMaterialLimitation(void) {
    BtrcWaylandDisplay *display = btrcWaylandPlatformDisplay();
    if (!display) { return "no Wayland connection is open"; }
    if (!btrcWaylandDisplayBlur(display)) {
        return "the compositor offers neither ext_background_effect_manager_v1 with blur nor org_kde_kwin_blur_manager";
    }
    return NULL;
}

BtrcShimControl *btrcShimMaterialCreate(unsigned int id, int kind) {
    if (kind < 0 || kind > 4) { return NULL; }
    return btrcWaylandMaterialCreate(id);
}

bool btrcShimMaterialIsGlass(BtrcShimControl *material) {
    (void)material;
    return false;
}

bool btrcShimMaterialSetTint(BtrcShimControl *material, double red, double green, double blue, double alpha) {
    (void)material;
    (void)red;
    (void)green;
    (void)blue;
    (void)alpha;
    return false;
}

void btrcShimMaterialSetCornerRadius(BtrcShimControl *material, double radius) { btrcWaylandMaterialSetRadius(material, radius); }
