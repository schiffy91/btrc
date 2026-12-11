#ifndef BTRC_APPKIT_ACCESSIBILITY_H
#define BTRC_APPKIT_ACCESSIBILITY_H
/* Exposes drawn elements to NSAccessibility. A host holds one
 * NSAccessibilityElement per drawn element, keyed by the element's number,
 * and sets the roots as the view's accessibility children; elements are
 * reused across updates, so assistive technology keeps its place. Frames
 * are kept in view points and converted to the screen when asked, so they
 * follow the window.
 *
 * An assistive action (press, increment, decrement, focus, cancel) waits
 * here until the program takes it. Each one sends `action` to `target` on
 * the main thread, as a control does; with no target it is not kept.
 *
 * The exposed... methods read the view's tree back through the same
 * NSAccessibility protocol the system's accessibility server uses. */
#import <AppKit/AppKit.h>
#include <stdint.h>

NS_ASSUME_NONNULL_BEGIN

/* Roles, matching AccessibleRole. */
typedef NS_ENUM(NSInteger, BtrcAccessibleRole) {
	BtrcAccessibleGroup = 0,
	BtrcAccessibleButton = 1,
	BtrcAccessibleCheckBox = 2,
	BtrcAccessibleRadio = 3,
	BtrcAccessibleSwitch = 4,
	BtrcAccessibleSlider = 5,
	BtrcAccessibleText = 6,
	BtrcAccessibleTextField = 7,
	BtrcAccessibleLink = 8,
	BtrcAccessibleImage = 9,
	BtrcAccessibleList = 10,
	BtrcAccessibleListItem = 11,
	BtrcAccessibleHeading = 12,
	BtrcAccessibleTab = 13,
	BtrcAccessibleTabList = 14,
	BtrcAccessibleMenuItem = 15,
	BtrcAccessibleScrollArea = 16,
	BtrcAccessibleProgress = 17,
	BtrcAccessibleDialog = 18
};

/* State bits, matching AccessibleNode. */
typedef NS_OPTIONS(NSInteger, BtrcAccessibleState) {
	BtrcAccessibleDisabled = 1,
	BtrcAccessibleFocused = 2,
	BtrcAccessibleSelected = 4,
	BtrcAccessibleChecked = 8,
	BtrcAccessibleMixed = 16,
	BtrcAccessibleExpanded = 32,
	BtrcAccessibleCollapsed = 64,
	BtrcAccessibleNumeric = 128
};

/* Actions, matching AccessibleAction. */
typedef NS_ENUM(NSInteger, BtrcAccessibleActionKind) {
	BtrcAccessibleActionNone = 0,
	BtrcAccessibleActionPress = 1,
	BtrcAccessibleActionIncrement = 2,
	BtrcAccessibleActionDecrement = 3,
	BtrcAccessibleActionFocus = 4,
	BtrcAccessibleActionCancel = 5
};

@interface BtrcAccessibilityHost : NSObject
@property(nonatomic, assign, nullable) id target;
@property(nonatomic, assign, nullable) SEL action;
/* Starts exposing elements as the view's accessibility children. */
- (void)attachToView:(NSView *)view;
/* Starts a new description; elements not added again before commit go. */
- (void)begin;
/* One element, after its parent; parent -1 is the view. Frames in view
 * points from the top left. */
- (void)addKey:(int64_t)key parent:(int64_t)parent role:(NSInteger)role label:(NSString *)label value:(NSString *)value hint:(NSString *)hint x:(double)x y:(double)y width:(double)width height:(double)height state:(NSInteger)state minimum:(double)minimum maximum:(double)maximum current:(double)current;
/* Sets the children and posts the notifications the changes need. */
- (void)commit;
/* Asks assistive technology to speak text. */
- (void)announce:(NSString *)text assertive:(BOOL)assertive;
/* Takes the oldest waiting action; NO when none waits. */
- (BOOL)takeAction;
- (int64_t)actionKey;
- (NSInteger)actionKind;
/* Removes the elements from the view. */
- (void)detach;

/* The view's accessibility tree, depth first, read through NSAccessibility. */
- (NSInteger)exposedCount;
- (NSString *)exposedRole:(NSInteger)index;
- (NSString *)exposedSubrole:(NSInteger)index;
- (NSString *)exposedLabel:(NSInteger)index;
- (NSString *)exposedValue:(NSInteger)index;
- (NSInteger)exposedDepth:(NSInteger)index;
- (BOOL)exposedEnabled:(NSInteger)index;
- (BOOL)exposedFocused:(NSInteger)index;
/* The frame on screen, in points from the bottom left of the main screen. */
- (double)exposedX:(NSInteger)index;
- (double)exposedY:(NSInteger)index;
- (double)exposedWidth:(NSInteger)index;
- (double)exposedHeight:(NSInteger)index;
/* Performs an action the way assistive technology does. */
- (BOOL)exposedPerform:(NSInteger)index action:(NSInteger)action;
/* The key of the element NSAccessibility hit testing finds at a point in
 * view points from the top left, or -1. */
- (int64_t)exposedKeyAtX:(double)x y:(double)y;
@end

NS_ASSUME_NONNULL_END

#endif
