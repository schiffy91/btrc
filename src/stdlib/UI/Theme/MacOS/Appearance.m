#import "Appearance.h"

/* Compiled without ARC, like the other first-party Objective-C sources. */

@interface BtrcAppearanceRegistration : NSObject {
@public
	BOOL active;
	void (^block)(void);
	NSMutableArray *tokens;
}
@end

@implementation BtrcAppearanceRegistration
- (void)dealloc {
	[block release];
	[tokens release];
	[super dealloc];
}
@end

static NSArray *btrcAppearanceCenters(void) {
	return [NSArray arrayWithObjects:
		[NSDistributedNotificationCenter defaultCenter],
		[NSDistributedNotificationCenter defaultCenter],
		[NSNotificationCenter defaultCenter],
		[[NSWorkspace sharedWorkspace] notificationCenter],
		nil];
}

static NSArray *btrcAppearanceNames(void) {
	return [NSArray arrayWithObjects:
		@"AppleInterfaceThemeChangedNotification",
		@"AppleColorPreferencesChangedNotification",
		NSSystemColorsDidChangeNotification,
		NSWorkspaceAccessibilityDisplayOptionsDidChangeNotification,
		nil];
}

static uint32_t btrcAppearanceByte(CGFloat component) {
	if (!(component > 0.0)) return 0u;
	if (component >= 1.0) return 255u;
	return (uint32_t)(component * 255.0 + 0.5);
}

@implementation BtrcAppearanceCenter
+ (BtrcAppearanceCenter *)shared {
	static BtrcAppearanceCenter *shared = nil;
	if (shared == nil) shared = [[BtrcAppearanceCenter alloc] init];
	return shared;
}

- (id)addObserverUsingBlock:(void (^)(void))block {
	BtrcAppearanceRegistration *registration = [[[BtrcAppearanceRegistration alloc] init] autorelease];
	registration->active = YES;
	registration->block = [block copy];
	registration->tokens = [[NSMutableArray alloc] init];
	NSArray *centers = btrcAppearanceCenters();
	NSArray *names = btrcAppearanceNames();
	NSOperationQueue *queue = [NSOperationQueue mainQueue];
	for (NSUInteger index = 0; index < [names count]; index++) {
		NSNotificationCenter *center = [centers objectAtIndex:index];
		id token = [center addObserverForName:[names objectAtIndex:index] object:nil queue:queue usingBlock:^(NSNotification *notification) {
			(void)notification;
			if (registration->active) registration->block();
		}];
		[registration->tokens addObject:token];
	}
	return registration;
}

- (void)removeObserver:(id)observer {
	BtrcAppearanceRegistration *registration = (BtrcAppearanceRegistration *)observer;
	if (!registration->active) return;
	registration->active = NO;
	NSArray *centers = btrcAppearanceCenters();
	for (NSUInteger index = 0; index < [registration->tokens count]; index++) {
		[(NSNotificationCenter *)[centers objectAtIndex:index] removeObserver:[registration->tokens objectAtIndex:index]];
	}
	[registration->tokens removeAllObjects];
	[registration->block release];
	registration->block = nil;
}
- (BOOL)isDark {
	@autoreleasepool {
		NSAppearance *appearance = [[NSApplication sharedApplication] effectiveAppearance];
		NSAppearanceName match = [appearance bestMatchFromAppearancesWithNames:[NSArray arrayWithObjects:NSAppearanceNameAqua, NSAppearanceNameDarkAqua, nil]];
		return match != nil && [match isEqualToString:NSAppearanceNameDarkAqua];
	}
}

- (uint32_t)accentRGBA {
	@autoreleasepool {
		__block uint32_t packed = 0u;
		NSAppearance *appearance = [[NSApplication sharedApplication] effectiveAppearance];
		[appearance performAsCurrentDrawingAppearance:^{
			NSColor *accent = [[NSColor controlAccentColor] colorUsingColorSpace:[NSColorSpace sRGBColorSpace]];
			if (accent == nil) return;
			packed = (btrcAppearanceByte([accent redComponent]) << 24) | (btrcAppearanceByte([accent greenComponent]) << 16) | (btrcAppearanceByte([accent blueComponent]) << 8) | 255u;
		}];
		return packed;
	}
}

- (BOOL)highContrast {
	@autoreleasepool {
		return [[NSWorkspace sharedWorkspace] accessibilityDisplayShouldIncreaseContrast];
	}
}

- (BOOL)reducedTransparency {
	@autoreleasepool {
		return [[NSWorkspace sharedWorkspace] accessibilityDisplayShouldReduceTransparency];
	}
}
@end
