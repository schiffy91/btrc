#ifndef BTRC_WEB_DOM_MATERIAL_H
#define BTRC_WEB_DOM_MATERIAL_H
/* The material view on the web: a <div> whose CSS backdrop-filter blurs
 * whatever the page paints behind it. Its siblings after it, a WebGPU
 * canvas among them, paint over it, so the canvas must present with
 * premultiplied alpha and leave the material's pixels transparent.
 *
 * Built for a host there is no page: the element's style is kept and the
 * Test functions read it back. */

#include <stdbool.h>

enum { BTRC_WEB_DOM_MATERIAL_VIEW_LIMIT = 64 };

/* Why the page cannot show materials, or NULL. The text is static. */
const char* btrcWebDomMaterialLimitation(void);

/* A new material <div> for MaterialViewKind `kind` (0 to 4), or 0 when the
 * kind is unknown, the page already has BTRC_WEB_DOM_MATERIAL_VIEW_LIMIT
 * of them, or the element cannot be made. It takes no pointer input. */
int btrcWebDomMaterialCreate(int kind);

/* Forget the view. Call it before the element is destroyed. */
void btrcWebDomMaterialRelease(int elementId);

/* Lay a straight-alpha sRGB tint over the blur, channels 0 to 255; alpha 0
 * removes it. */
void btrcWebDomMaterialSetTint(int elementId, int red, int green, int blue, int alpha);

/* Round the material's corners, in CSS pixels. */
void btrcWebDomMaterialSetCornerRadius(int elementId, double radius);

/* Host builds only. The blur radius in CSS pixels the view's kind gives,
 * its tint's alpha and its corner radius; -1 for an unknown element. */
double btrcWebDomMaterialTestBlur(int elementId);
int btrcWebDomMaterialTestTintAlpha(int elementId);
double btrcWebDomMaterialTestCornerRadius(int elementId);

#endif
