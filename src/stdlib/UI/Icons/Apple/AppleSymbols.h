#ifndef BTRC_UI_ICONS_APPLE_SYMBOLS_H
#define BTRC_UI_ICONS_APPLE_SYMBOLS_H
/* Draws one SF Symbol, fitted and centred, into a `pixels` by `pixels`
 * RGBA buffer the caller owns: every pixel white, its alpha the symbol's
 * coverage. AppKit draws it on macOS, UIKit on iOS. Returns false, leaving
 * the buffer as it was, when the system has no symbol by that name. */
#include <stdbool.h>

bool btrcIconsRenderAppleSymbol(const char *name, int pixels, unsigned char *rgba);

#endif
