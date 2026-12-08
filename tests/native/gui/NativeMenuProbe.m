#import "NativeMenuProbe.h"

static long btrcProbeChoice = -1;
static long btrcProbeTracked = 0;
static id btrcProbeObserver = nil;

static NSMenu *btrcProbeMenu(NSString *title) {
	for (NSMenuItem *item in NSApplication.sharedApplication.mainMenu.itemArray) {
		if ([item.title isEqualToString:title]) { return item.submenu; }
	}
	return nil;
}

@implementation NativeMenuProbe
+ (long)menuCount { return (long)NSApplication.sharedApplication.mainMenu.numberOfItems; }

+ (NSString *)menuTitleAt:(long)index {
	NSMenu *main = NSApplication.sharedApplication.mainMenu;
	if (index < 0 || index >= main.numberOfItems) { return @""; }
	NSMenuItem *item = [main itemAtIndex:index];
	return item.submenu.title.length > 0 ? item.submenu.title : item.title;
}

+ (NSString *)keyOfMenu:(NSString *)menu item:(NSString *)item {
	NSMenuItem *found = [btrcProbeMenu(menu) itemWithTitle:item];
	if (found == nil) { return @""; }
	return [NSString stringWithFormat:@"%@:%lu", found.keyEquivalent, (unsigned long)found.keyEquivalentModifierMask];
}

+ (NSString *)responderActionOfMenu:(NSString *)menu item:(NSString *)item {
	NSMenuItem *found = [btrcProbeMenu(menu) itemWithTitle:item];
	if (found == nil || found.action == NULL) { return @""; }
	if (found.target != nil) { return @"has-target"; }
	return NSStringFromSelector(found.action);
}

+ (BOOL)performMenu:(NSString *)menu item:(NSString *)item {
	NSMenu *owner = btrcProbeMenu(menu);
	NSInteger index = [owner indexOfItemWithTitle:item];
	if (owner == nil || index < 0 || ![owner itemAtIndex:index].enabled) { return NO; }
	[owner performActionForItemAtIndex:index];
	return YES;
}

+ (void)chooseInNextTrackedMenu:(long)index {
	btrcProbeChoice = index;
	if (btrcProbeObserver != nil) { return; }
	btrcProbeObserver = [[NSNotificationCenter defaultCenter] addObserverForName:NSMenuDidBeginTrackingNotification object:nil queue:nil usingBlock:^(NSNotification *note) {
		NSMenu *menu = note.object;
		long choice = btrcProbeChoice;
		btrcProbeTracked++;
		if (choice < 0 || menu == nil) { return; }
		btrcProbeChoice = -1;
		[[NSRunLoop mainRunLoop] performInModes:@[NSEventTrackingRunLoopMode, NSDefaultRunLoopMode] block:^{
			[menu cancelTracking];
			[menu performActionForItemAtIndex:choice];
		}];
	}];
#if !__has_feature(objc_arc)
	[btrcProbeObserver retain];
#endif
}

+ (long)trackedMenus { return btrcProbeTracked; }
@end
