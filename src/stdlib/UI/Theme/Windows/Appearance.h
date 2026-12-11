#ifndef BTRC_UI_THEME_WINDOWS_APPEARANCE_H
#define BTRC_UI_THEME_WINDOWS_APPEARANCE_H

#include <stdbool.h>
#include <stdint.h>

/* The Windows appearance settings, read where the Settings app writes them
 * and where Windows.UI.ViewManagement.UISettings reads them: the
 * personalization key (apps light or dark, transparency effects), the DWM
 * accent colour and the high-contrast system parameter. */

/* Apps use the dark theme (Personalize\AppsUseLightTheme is 0). */
bool btrcWindowsAppearanceDark(void);
/* The accent colour as 0xRRGGBBAA, or 0 when Windows reports none. */
uint32_t btrcWindowsAppearanceAccent(void);
/* A high-contrast theme is on. */
bool btrcWindowsAppearanceHighContrast(void);
/* Transparency effects are off (Personalize\EnableTransparency is 0). */
bool btrcWindowsAppearanceReducedTransparency(void);

/* A watch over the three registry keys those settings live in. */
typedef struct BtrcWindowsAppearanceWatchStorage *BtrcWindowsAppearanceWatch;

/* Opens the watch; NULL when none of the keys can be watched. */
BtrcWindowsAppearanceWatch btrcWindowsAppearanceWatchOpen(void);
/* Whether any watched key changed since the last call. Never waits. */
bool btrcWindowsAppearanceWatchChanged(BtrcWindowsAppearanceWatch watch);
/* Closes the keys and events. */
void btrcWindowsAppearanceWatchClose(BtrcWindowsAppearanceWatch watch);

#endif
