#ifndef BTRC_UI_INTERACTION_MACOS_INTERFACE_H
#define BTRC_UI_INTERACTION_MACOS_INTERFACE_H

#import <AppKit/AppKit.h>
#include <stdbool.h>

/* Reads the interface preferences that drawn views follow. Each call reads
 * the current value; nothing is cached. */
@interface BtrcInterfacePreferences : NSObject
/* Accessibility: Reduce motion. */
+ (BOOL)reducedMotion;
/* The body text style's size over its standard 13 points. */
+ (double)fontScale;
/* The application lays out right to left. */
+ (BOOL)rightToLeft;
@end

#endif
