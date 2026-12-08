#pragma once
#import <AppKit/AppKit.h>

/* Test-only menu driving. Items still reach the program through AppKit's
 * own target-action dispatch and the compiler-generated callback boundary. */
@interface NativeMenuProbe : NSObject
+ (long)menuCount;
+ (NSString * _Nonnull)menuTitleAt:(long)index;
/* The key equivalent and modifier mask of the item titled `item` in the
 * menu bar's menu titled `menu`, as "<key>:<mask>", or "" when absent. */
+ (NSString * _Nonnull)keyOfMenu:(NSString * _Nonnull)menu item:(NSString * _Nonnull)item;
/* The First Responder selector of the item when target == nil, or "" / "has-target". */
+ (NSString * _Nonnull)responderActionOfMenu:(NSString * _Nonnull)menu item:(NSString * _Nonnull)item;
/* Perform the item as a click would; NO when it is absent or disabled. */
+ (BOOL)performMenu:(NSString * _Nonnull)menu item:(NSString * _Nonnull)item;
/* The next menu to begin tracking performs its item at `index` and closes. */
+ (void)chooseInNextTrackedMenu:(long)index;
+ (long)trackedMenus;
@end
