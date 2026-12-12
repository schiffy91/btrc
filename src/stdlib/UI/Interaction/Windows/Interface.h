#ifndef BTRC_UI_INTERACTION_WINDOWS_INTERFACE_H
#define BTRC_UI_INTERACTION_WINDOWS_INTERFACE_H

#include <stdbool.h>

/* Settings: Animation effects off (SPI_GETCLIENTAREAANIMATION is false). */
bool btrcWindowsInterfaceReducedMotion(void);
/* Settings: Text size, as a scale (HKCU Accessibility TextScaleFactor / 100). */
double btrcWindowsInterfaceFontScale(void);
/* The user's display language reads right to left (LOCALE_IREADINGLAYOUT 1). */
bool btrcWindowsInterfaceRightToLeft(void);

#endif
