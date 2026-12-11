#import "Appearance.h"

@implementation BtrcIOSAppearance
+ (UITraitCollection *)traits {
	UITraitCollection *found = nil;
	for (UIScene *scene in [[UIApplication sharedApplication] connectedScenes]) {
		if (![scene isKindOfClass:[UIWindowScene class]]) continue;
		UITraitCollection *traits = [(UIWindowScene *)scene traitCollection];
		if (found == nil || [scene activationState] == UISceneActivationStateForegroundActive) found = traits;
	}
	return found != nil ? found : [UITraitCollection currentTraitCollection];
}

+ (BOOL)isDark {
	@autoreleasepool {
		return [[self traits] userInterfaceStyle] == UIUserInterfaceStyleDark;
	}
}

+ (BOOL)highContrast {
	return UIAccessibilityDarkerSystemColorsEnabled();
}

+ (BOOL)reducedTransparency {
	return UIAccessibilityIsReduceTransparencyEnabled();
}
@end
