#ifndef BTRC_UI_INTERACTION_IOS_INTERFACE_H
#define BTRC_UI_INTERACTION_IOS_INTERFACE_H

#import <UIKit/UIKit.h>
#include <stdbool.h>

/* Reads the interface preferences that drawn views follow. Each call reads
 * the current value; nothing is cached. */
@interface BtrcIOSInterfacePreferences : NSObject
/* UIAccessibility: Reduce Motion. */
+ (BOOL)reducedMotion;
/* The preferred content size category as a scale of the Large default. */
+ (double)fontScale;
/* The application lays out right to left. */
+ (BOOL)rightToLeft;
@end

#endif
