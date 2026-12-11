/* The material control of the shim provider: a system material the platform
 * puts beneath a window's drawn content instead of over it. While a window
 * has one placed, it presents its frame with premultiplied alpha where the
 * GPU surface can, and clears the material's rectangle, so the material
 * shows wherever the GPU views painted after it leave their pixels
 * transparent. UI thread only.
 *
 * UIKit puts a UIVisualEffectView there (Liquid Glass through UIGlassEffect
 * on iOS 26 and later, a system blur before). Wayland asks the compositor
 * to blur what is behind the window in the material's rectangle
 * (ext_background_effect_manager_v1 or org_kde_kwin_blur_manager). Android
 * blurs the window's background behind the content surface (RenderEffect,
 * API 31 and later).
 *
 * `kind` is a MaterialViewKind: 0 window, 1 sidebar, 2 bar, 3 popover,
 * 4 sheet. */
#pragma once

#include "ShimControls.h"
#include <stdbool.h>

/* NULL where windows can show materials now, else why they cannot, as a
 * static string. Asked after btrcShimInit: on Wayland the answer is the
 * compositor's. */
const char *btrcShimMaterialLimitation(void);

/* A material control, placed, clipped and destroyed like any other
 * (btrcShimControlDestroy). NULL when it cannot be made. */
BtrcShimControl *btrcShimMaterialCreate(unsigned int id, int kind);

/* Whether it is Liquid Glass rather than an older blur. */
bool btrcShimMaterialIsGlass(BtrcShimControl *material);

/* Tints the material and returns true where the system tints it itself;
 * false otherwise, and the caller draws the tint. Straight-alpha sRGB, each
 * from 0 to 1; an alpha of 0 removes the tint. */
bool btrcShimMaterialSetTint(BtrcShimControl *material, double red, double green, double blue, double alpha);

/* Rounds the material's corners, in points. */
void btrcShimMaterialSetCornerRadius(BtrcShimControl *material, double radius);
