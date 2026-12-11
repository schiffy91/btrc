#ifndef BTRC_UI_THEME_WEB_APPEARANCE_H
#define BTRC_UI_THEME_WEB_APPEARANCE_H

#include <stdbool.h>
#include <stdint.h>

/* The browser's appearance settings, read from the page's media features
 * and its CSS system colours. Outside a page (a worker, Node) every reading
 * is the default: light, no accent, no high contrast, transparency on. */

/* `(prefers-color-scheme: dark)` matches. */
bool btrcWebAppearanceDark(void);
/* The CSS `AccentColor` system colour as 0xRRGGBBAA, or 0 when the browser
 * does not support the keyword. */
uint32_t btrcWebAppearanceAccent(void);
/* `(prefers-contrast: more)` or `(forced-colors: active)` matches. */
bool btrcWebAppearanceHighContrast(void);
/* `(prefers-reduced-transparency: reduce)` matches. */
bool btrcWebAppearanceReducedTransparency(void);

/* Adds one watcher: while any is added, a `change` event of the four media
 * queries above counts one change. */
void btrcWebAppearanceWatch(void);
/* Removes one watcher; the listeners go with the last. */
void btrcWebAppearanceUnwatch(void);
/* The number of change events counted since the page loaded. */
uint32_t btrcWebAppearanceChanges(void);

#endif
