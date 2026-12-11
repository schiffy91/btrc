#import "Interface.h"

/* Compiled without ARC, like the other first-party Objective-C sources. */

@implementation BtrcInterfacePreferences
+ (BOOL)reducedMotion {
	@autoreleasepool {
		return [[NSWorkspace sharedWorkspace] accessibilityDisplayShouldReduceMotion];
	}
}

+ (double)fontScale {
	@autoreleasepool {
		NSFont *body = [NSFont preferredFontForTextStyle:NSFontTextStyleBody options:[NSDictionary dictionary]];
		if (body == nil || !([body pointSize] > 0.0)) return 1.0;
		return (double)[body pointSize] / 13.0;
	}
}

+ (BOOL)rightToLeft {
	@autoreleasepool {
		return [[NSApplication sharedApplication] userInterfaceLayoutDirection] == NSUserInterfaceLayoutDirectionRightToLeft;
	}
}
@end
