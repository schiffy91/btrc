#import <AppKit/AppKit.h>
#import "TrayItemProbe.h"

static NSArray<NSWindow *> *btrcTrayItemProbeWindows(void) {
	NSMutableArray<NSWindow *> *found = [NSMutableArray array];
	for (NSWindow *window in NSApplication.sharedApplication.windows) {
		if ([window.className isEqualToString:@"NSStatusBarWindow"] && window.isVisible) { [found addObject:window]; }
	}
	return found;
}

static NSStatusBarButton *btrcTrayItemProbeButton(NSWindow *window) {
	NSMutableArray<NSView *> *pending = [NSMutableArray array];
	if (window.contentView != nil) { [pending addObject:window.contentView]; }
	while (pending.count > 0) {
		NSView *view = pending.lastObject;
		[pending removeLastObject];
		if ([view isKindOfClass:[NSStatusBarButton class]]) { return (NSStatusBarButton *)view; }
		[pending addObjectsFromArray:view.subviews];
	}
	return nil;
}

long btrcTrayItemProbeCount(void) {
	long count = 0;
	for (NSWindow *window in btrcTrayItemProbeWindows()) {
		if (btrcTrayItemProbeButton(window) != nil) { count++; }
	}
	return count;
}

long btrcTrayItemProbeVisibleCount(void) {
	long count = 0;
	for (NSWindow *window in btrcTrayItemProbeWindows()) {
		if (btrcTrayItemProbeButton(window) == nil) { continue; }
		id item = nil;
		/* The window's status item is not public API, so a release without it answers "cannot tell". */
		@try { item = [window valueForKey:@"statusItem"]; } @catch (NSException *exception) { (void)exception; return -1; }
		if (![item isKindOfClass:[NSStatusItem class]]) { return -1; }
		if (((NSStatusItem *)item).isVisible) { count++; }
	}
	return count;
}

bool btrcTrayItemProbeMatches(long index, const char* expected) {
	NSMutableArray<NSStatusBarButton *> *buttons = [NSMutableArray array];
	for (NSWindow *window in btrcTrayItemProbeWindows()) {
		NSStatusBarButton *button = btrcTrayItemProbeButton(window);
		if (button != nil) { [buttons addObject:button]; }
	}
	if (index < 0 || index >= (long)buttons.count) {
		fprintf(stderr, "tray item probe: no status item at %ld of %ld\n", index, (long)buttons.count);
		return false;
	}
	NSStatusBarButton *button = buttons[(NSUInteger)index];
	NSImage *image = button.image;
	NSString *kind = image == nil ? @"none" : (image.isTemplate ? @"template" : @"plain");
	NSString *toolTip = button.toolTip != nil ? button.toolTip : @"";
	NSString *actual = [NSString stringWithFormat:@"%@|%@|%dx%d|%@", button.title, toolTip, (int)image.size.width, (int)image.size.height, kind];
	if ([actual isEqualToString:[NSString stringWithUTF8String:expected]]) { return true; }
	fprintf(stderr, "tray item probe: status item %ld is \"%s\", expected \"%s\"\n", index, actual.UTF8String, expected);
	return false;
}
