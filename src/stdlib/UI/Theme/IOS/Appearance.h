#ifndef BTRC_UI_THEME_IOS_APPEARANCE_H
#define BTRC_UI_THEME_IOS_APPEARANCE_H

#import <UIKit/UIKit.h>

/* The iOS and iPadOS appearance settings, read on the main thread. */
@interface BtrcIOSAppearance : NSObject
/* The foreground window scene's trait collection is dark. */
+ (BOOL)isDark;
/* Accessibility: Increase Contrast (darker system colours). */
+ (BOOL)highContrast;
/* Accessibility: Reduce Transparency. */
+ (BOOL)reducedTransparency;
@end

#endif
