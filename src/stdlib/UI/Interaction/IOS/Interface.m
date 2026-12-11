#import "Interface.h"

/* Compiled without ARC, like the other first-party Objective-C sources. */

@implementation BtrcIOSInterfacePreferences
+ (BOOL)reducedMotion {
	return UIAccessibilityIsReduceMotionEnabled();
}

+ (double)fontScale {
	@autoreleasepool {
		/* The body style's size in each category, over Large's 17 points. */
		UIContentSizeCategory category = [[UIApplication sharedApplication] preferredContentSizeCategory];
		UITraitCollection *traits = [UITraitCollection traitCollectionWithPreferredContentSizeCategory:category];
		UIFontDescriptor *body = [UIFontDescriptor preferredFontDescriptorWithTextStyle:UIFontTextStyleBody compatibleWithTraitCollection:traits];
		if (body == nil || !([body pointSize] > 0.0)) return 1.0;
		return (double)[body pointSize] / 17.0;
	}
}

+ (BOOL)rightToLeft {
	return [[UIApplication sharedApplication] userInterfaceLayoutDirection] == UIUserInterfaceLayoutDirectionRightToLeft;
}
@end
