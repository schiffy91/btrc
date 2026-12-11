#ifndef BTRC_UI_ICONS_WINDOWS_FLUENT_SYMBOLS_H
#define BTRC_UI_ICONS_WINDOWS_FLUENT_SYMBOLS_H
/* Draws one glyph of the system icon font, Segoe Fluent Icons (Windows 11)
 * or else Segoe MDL2 Assets (Windows 10), centred in a `pixels` by `pixels`
 * RGBA buffer the caller owns: every pixel white, its alpha the glyph's
 * grey-scale anti-aliased coverage. Returns false, leaving the buffer as it
 * was, when neither font is installed or neither has the glyph. */
#include <stdbool.h>

bool btrcIconsRenderFluentGlyph(int codepoint, int pixels, unsigned char *rgba);

#endif
