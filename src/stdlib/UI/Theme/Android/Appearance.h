#ifndef BTRC_UI_THEME_ANDROID_APPEARANCE_H
#define BTRC_UI_THEME_ANDROID_APPEARANCE_H

#include <stdbool.h>
#include <stdint.h>

/* The Android appearance settings, read through dev.btrc.theme.Appearance
 * (Appearance.java), which the host activity installs and passes every
 * configuration change. Until it is installed every reading is the default:
 * light, no accent, no high contrast. */

/* Night mode is on: Configuration.uiMode's night bits are UI_MODE_NIGHT_YES. */
bool btrcAndroidAppearanceDark(void);
/* The Material You accent (system_accent1_500) as 0xRRGGBBAA, or 0 before
 * Android 12. */
uint32_t btrcAndroidAppearanceAccent(void);
/* High-contrast text is on. */
bool btrcAndroidAppearanceHighContrast(void);
/* The number of configuration changes and high-contrast text notices the
 * activity has passed on. */
uint32_t btrcAndroidAppearanceChanges(void);

#endif
