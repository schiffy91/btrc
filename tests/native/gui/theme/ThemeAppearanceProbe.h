#import <AppKit/AppKit.h>
/* Drives the appearance observer without touching any system setting: the
 * appearance is this process's own NSApp.appearance, and the notification is
 * posted on this process's default center only. */
@interface ThemeProbe : NSObject
+ (void)useAppearance:(int)dark;
+ (void)postSystemColorsChanged;
+ (void)spin:(double)seconds;
@end
