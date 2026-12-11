#ifndef BTRC_UI_THEME_MACOS_APPEARANCE_H
#define BTRC_UI_THEME_MACOS_APPEARANCE_H

#import <AppKit/AppKit.h>
#include <stdbool.h>
#include <stdint.h>

/* One observer of every notification after which the appearance may have
 * changed: the light or dark switch and the accent colour (distributed
 * notifications from the system), the system colours, and the accessibility
 * display options. Blocks run on the main queue. Removing an observer stops
 * every later delivery, including ones the main queue already holds. */
@interface BtrcAppearanceCenter : NSObject
+ (BtrcAppearanceCenter * _Nonnull)shared;
- (id _Nonnull)addObserverUsingBlock:(void (^ _Nonnull)(void))block;
- (void)removeObserver:(id _Nonnull)observer;
/* The application's effective appearance is dark. */
- (BOOL)isDark;
/* The control accent colour in sRGB as 0xRRGGBBAA; 0 when unavailable. */
- (uint32_t)accentRGBA;
/* Accessibility: Increase contrast. */
- (BOOL)highContrast;
/* Accessibility: Reduce transparency. */
- (BOOL)reducedTransparency;
@end

#endif
