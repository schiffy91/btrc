#import "ThemeAppearanceProbe.h"
@implementation ThemeProbe
+ (void)useAppearance:(int)dark {
	[[NSApplication sharedApplication] setAppearance:[NSAppearance appearanceNamed:dark ? NSAppearanceNameDarkAqua : NSAppearanceNameAqua]];
}
+ (void)postSystemColorsChanged {
	[[NSNotificationCenter defaultCenter] postNotificationName:NSSystemColorsDidChangeNotification object:nil];
}
+ (void)spin:(double)seconds {
	@autoreleasepool { [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]]; }
}
@end
