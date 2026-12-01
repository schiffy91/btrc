#import <AppKit/AppKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <objc/runtime.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#if __has_feature(objc_arc)
#define BTRC_OBJC_RELEASE(obj) ((void)(obj))
#else
#define BTRC_OBJC_RELEASE(obj) do { if ((obj) != nil) { [(obj) release]; } } while (0)
#endif

static const void *kBtrcCursorKey = &kBtrcCursorKey;
static const void *kBtrcTrackingAreaKey = &kBtrcTrackingAreaKey;

@interface BtrcCursorTracker : NSObject
@property (nonatomic, retain) NSCursor *cursor;
@property (nonatomic, assign) NSView *view;
@end

@implementation BtrcCursorTracker
#if !__has_feature(objc_arc)
- (void)dealloc {
	[_cursor release];
	_cursor = nil;
	[super dealloc];
}
#endif
- (void)mouseEntered:(NSEvent *)event {
	(void)event;
	if (self.cursor != nil) { [self.cursor set]; }
}
- (void)mouseMoved:(NSEvent *)event {
	(void)event;
	if (self.cursor != nil) { [self.cursor set]; }
}
- (void)cursorUpdate:(NSEvent *)event {
	(void)event;
	if (self.cursor != nil) { [self.cursor set]; }
}
- (void)mouseExited:(NSEvent *)event {
	(void)event;
	[[NSCursor arrowCursor] set];
}
@end

static NSCursor *btrcMacSystemCursor(int kind) {
	switch (kind) {
	case 1: return [NSCursor IBeamCursor];
	case 2: return [NSCursor pointingHandCursor];
	case 3: return [NSCursor crosshairCursor];
	case 4: return [NSCursor resizeLeftRightCursor];
	case 5: return [NSCursor resizeUpDownCursor];
	default: return [NSCursor arrowCursor];
	}
}

static void btrcMacApplyViewCursor(NSView *view, NSCursor *cursor) {
	if (view == nil) { return; }
	NSTrackingArea *existing = objc_getAssociatedObject(view, kBtrcTrackingAreaKey);
	if (existing != nil) {
		[view removeTrackingArea:existing];
		objc_setAssociatedObject(view, kBtrcTrackingAreaKey, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
	}
	if (cursor == nil) {
		objc_setAssociatedObject(view, kBtrcCursorKey, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
		if (view.window != nil) { [view.window invalidateCursorRectsForView:view]; }
		return;
	}
	BtrcCursorTracker *tracker = objc_getAssociatedObject(view, kBtrcCursorKey);
	if (tracker == nil) {
		tracker = [[BtrcCursorTracker alloc] init];
		tracker.view = view;
		objc_setAssociatedObject(view, kBtrcCursorKey, tracker, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
		BTRC_OBJC_RELEASE(tracker);
	}
	tracker.cursor = cursor;
	NSTrackingAreaOptions opts = NSTrackingCursorUpdate | NSTrackingMouseEnteredAndExited |
		NSTrackingActiveInKeyWindow | NSTrackingInVisibleRect;
	NSTrackingArea *area = [[NSTrackingArea alloc] initWithRect:NSZeroRect options:opts owner:tracker userInfo:nil];
	[view addTrackingArea:area];
	objc_setAssociatedObject(view, kBtrcTrackingAreaKey, area, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
	BTRC_OBJC_RELEASE(area);
	if (view.window != nil) {
		[view.window invalidateCursorRectsForView:view];
		NSPoint screenPt = [NSEvent mouseLocation];
		NSPoint winPt = [view.window convertPointFromScreen:screenPt];
		NSPoint localPt = [view convertPoint:winPt fromView:nil];
		if (NSPointInRect(localPt, view.bounds)) { [cursor set]; }
	}
}

@implementation NSWindow (BtrcDisplay)
- (int)btrcRefreshRateMillihertz {
	NSScreen *screen = self.screen != nil ? self.screen : [NSScreen mainScreen];
	if (screen == nil) { return 0; }
	if (@available(macOS 12.0, *)) {
		NSInteger fps = [screen maximumFramesPerSecond];
		if (fps > 0) { return (int)(fps * 1000); }
	}
	NSNumber *num = screen.deviceDescription[@"NSScreenNumber"];
	if (num != nil) {
		CGDirectDisplayID did = (CGDirectDisplayID)[num unsignedIntValue];
		CGDisplayModeRef mode = CGDisplayCopyDisplayMode(did);
		if (mode != NULL) {
			double hz = CGDisplayModeGetRefreshRate(mode);
			CGDisplayModeRelease(mode);
			if (hz > 0.0) { return (int)llround(hz * 1000.0); }
		}
	}
	return 60000;
}

- (long long)btrcDisplayId {
	NSScreen *screen = self.screen != nil ? self.screen : [NSScreen mainScreen];
	if (screen == nil) { return 0; }
	NSNumber *num = screen.deviceDescription[@"NSScreenNumber"];
	return num != nil ? (long long)[num unsignedIntValue] : 0;
}
@end

@implementation NSView (BtrcCursor)
- (BOOL)btrcSetCursorKind:(int)kind {
	btrcMacApplyViewCursor(self, btrcMacSystemCursor(kind));
	return YES;
}

- (BOOL)btrcSetPixelCursor:(const unsigned char *)rgba width:(int)width height:(int)height hotX:(int)hotX hotY:(int)hotY {
	if (rgba == NULL || width <= 0 || height <= 0) {
		btrcMacApplyViewCursor(self, [NSCursor arrowCursor]);
		return YES;
	}
	if (width > 256 || height > 256) { return NO; }
	NSBitmapImageRep *rep = [[NSBitmapImageRep alloc]
		initWithBitmapDataPlanes:NULL
		pixelsWide:width
		pixelsHigh:height
		bitsPerSample:8
		samplesPerPixel:4
		hasAlpha:YES
		isPlanar:NO
		colorSpaceName:NSCalibratedRGBColorSpace
		bitmapFormat:NSBitmapFormatAlphaNonpremultiplied
		bytesPerRow:width * 4
		bitsPerPixel:32];
	if (rep == nil || [rep bitmapData] == NULL) {
		BTRC_OBJC_RELEASE(rep);
		return NO;
	}
	memcpy([rep bitmapData], rgba, (size_t)width * (size_t)height * 4u);
	NSImage *image = [[NSImage alloc] initWithSize:NSMakeSize((CGFloat)width, (CGFloat)height)];
	[image addRepresentation:rep];
	BTRC_OBJC_RELEASE(rep);
	int clampedX = hotX < 0 ? 0 : (hotX >= width ? width - 1 : hotX);
	int clampedY = hotY < 0 ? 0 : (hotY >= height ? height - 1 : hotY);
	NSCursor *cursor = [[NSCursor alloc] initWithImage:image hotSpot:NSMakePoint((CGFloat)clampedX, (CGFloat)clampedY)];
	BTRC_OBJC_RELEASE(image);
	if (cursor == nil) { return NO; }
	btrcMacApplyViewCursor(self, cursor);
	BTRC_OBJC_RELEASE(cursor);
	return YES;
}
@end
