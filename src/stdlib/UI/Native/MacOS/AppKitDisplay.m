#import <AppKit/AppKit.h>
#import <CoreFoundation/CoreFoundation.h>
#import <CoreGraphics/CoreGraphics.h>
#import <objc/runtime.h>
#include <math.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#if __has_feature(objc_arc)
#define BTRC_OBJC_RELEASE(obj) ((void)(obj))
#define BTRC_OBJC_AUTORELEASE(obj) (obj)
#else
#define BTRC_OBJC_RELEASE(obj) do { if ((obj) != nil) { [(obj) release]; } } while (0)
#define BTRC_OBJC_AUTORELEASE(obj) [(obj) autorelease]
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

/* VIEW_CURSOR_NONE: a fully transparent cursor, so nothing is drawn over the
 * view while the pointer is in it, and the pointer shows again as it leaves. */
static NSCursor *btrcMacHiddenCursor(void) {
	static NSCursor *hidden = nil;
	if (hidden != nil) { return hidden; }
	NSImage *image = [[NSImage alloc] initWithSize:NSMakeSize(16.0, 16.0)];
	if (image == nil) { return [NSCursor arrowCursor]; }
	[image lockFocus];
	[[NSColor clearColor] set];
	NSRectFillUsingOperation(NSMakeRect(0.0, 0.0, 16.0, 16.0), NSCompositingOperationCopy);
	[image unlockFocus];
	hidden = [[NSCursor alloc] initWithImage:image hotSpot:NSZeroPoint];
	BTRC_OBJC_RELEASE(image);
	return hidden != nil ? hidden : [NSCursor arrowCursor];
}

static NSCursor *btrcMacSystemCursor(int kind) {
	switch (kind) {
	case 1: return [NSCursor IBeamCursor];
	case 2: return [NSCursor pointingHandCursor];
	case 3: return [NSCursor crosshairCursor];
	case 4: return [NSCursor resizeLeftRightCursor];
	case 5: return [NSCursor resizeUpDownCursor];
	case 6: return [NSCursor openHandCursor];
	case 7: return [NSCursor closedHandCursor];
	case 8:
#if defined(__MAC_15_0) && __MAC_OS_X_VERSION_MAX_ALLOWED >= __MAC_15_0
		if (@available(macOS 15.0, *)) {
			return [NSCursor frameResizeCursorFromPosition:NSCursorFrameResizePositionTopLeft
				inDirections:NSCursorFrameResizeDirectionsAll];
		}
#endif
		return [NSCursor crosshairCursor];
	case 9:
#if defined(__MAC_15_0) && __MAC_OS_X_VERSION_MAX_ALLOWED >= __MAC_15_0
		if (@available(macOS 15.0, *)) {
			return [NSCursor frameResizeCursorFromPosition:NSCursorFrameResizePositionTopRight
				inDirections:NSCursorFrameResizeDirectionsAll];
		}
#endif
		return [NSCursor crosshairCursor];
	case 10: return [NSCursor dragCopyCursor];
	case 11: return [NSCursor openHandCursor];
	case 12: return [NSCursor operationNotAllowedCursor];
	case 13: return btrcMacHiddenCursor();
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

- (void)btrcBeginSheet:(NSWindow *)sheet {
	if (sheet == nil) { return; }
	[self beginSheet:sheet completionHandler:nil];
}

- (void)btrcEndSheet:(NSWindow *)sheet {
	if (sheet == nil) { return; }
	[self endSheet:sheet];
}

- (NSString *)btrcPromptTitle:(NSString *)title message:(NSString *)message defaultValue:(NSString *)defaultValue placeholder:(NSString *)placeholder confirmLabel:(NSString *)confirmLabel cancelLabel:(NSString *)cancelLabel {
	NSAlert *alert = [[NSAlert alloc] init];
	if (alert == nil) { return nil; }
	alert.messageText = title != nil ? title : @"";
	alert.informativeText = message != nil ? message : @"";
	NSString *okTitle = (confirmLabel != nil && confirmLabel.length > 0) ? confirmLabel : @"OK";
	NSString *cancelTitle = (cancelLabel != nil && cancelLabel.length > 0) ? cancelLabel : @"Cancel";
	[alert addButtonWithTitle:okTitle];
	[alert addButtonWithTitle:cancelTitle];
	NSTextField *field = [[NSTextField alloc] initWithFrame:NSMakeRect(0.0, 0.0, 280.0, 24.0)];
	if (field != nil) {
		field.stringValue = defaultValue != nil ? defaultValue : @"";
		if (placeholder != nil && placeholder.length > 0) {
			field.placeholderString = placeholder;
		}
		alert.accessoryView = field;
		[alert layout];
		if (alert.window != nil) {
			[alert.window setInitialFirstResponder:field];
		}
	}
	NSModalResponse response = [alert runModal];
	NSString *result = nil;
	if (response == NSAlertFirstButtonReturn) {
		NSString *text = field != nil ? field.stringValue : @"";
		result = BTRC_OBJC_AUTORELEASE([text copy]);
	}
	BTRC_OBJC_RELEASE(field);
	BTRC_OBJC_RELEASE(alert);
	return result;
}
@end

@implementation NSView (BtrcCursor)
- (BOOL)btrcSetCursorKind:(int)kind {
	btrcMacApplyViewCursor(self, btrcMacSystemCursor(kind));
	return YES;
}

/* The image is drawn width / scale by height / scale points: on a display
 * with `scale` pixels per point every image pixel is one display pixel, and
 * AppKit resamples it for any other density. */
- (BOOL)btrcSetPixelCursor:(const unsigned char *)rgba width:(int)width height:(int)height hotX:(int)hotX hotY:(int)hotY scale:(double)scale {
	if (rgba == NULL || width <= 0 || height <= 0) {
		btrcMacApplyViewCursor(self, [NSCursor arrowCursor]);
		return YES;
	}
	if (width > 256 || height > 256 || !(scale > 0.0) || !isfinite(scale)) { return NO; }
	CGFloat pointWidth = (CGFloat)((double)width / scale);
	CGFloat pointHeight = (CGFloat)((double)height / scale);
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
	[rep setSize:NSMakeSize(pointWidth, pointHeight)];
	NSImage *image = [[NSImage alloc] initWithSize:NSMakeSize(pointWidth, pointHeight)];
	[image addRepresentation:rep];
	BTRC_OBJC_RELEASE(rep);
	int clampedX = hotX < 0 ? 0 : (hotX >= width ? width - 1 : hotX);
	int clampedY = hotY < 0 ? 0 : (hotY >= height ? height - 1 : hotY);
	NSPoint hotSpot = NSMakePoint((CGFloat)((double)clampedX / scale), (CGFloat)((double)clampedY / scale));
	NSCursor *cursor = [[NSCursor alloc] initWithImage:image hotSpot:hotSpot];
	BTRC_OBJC_RELEASE(image);
	if (cursor == nil) { return NO; }
	btrcMacApplyViewCursor(self, cursor);
	BTRC_OBJC_RELEASE(cursor);
	return YES;
}

- (void)btrcCacheDisplayInRect:(NSRect)rect toBitmapImageRep:(NSBitmapImageRep *)bitmap {
	[self cacheDisplayInRect:rect toBitmapImageRep:bitmap];
	if (!self.isOpaque && self.window != nil && self.window.backgroundColor != nil) {
		NSColor *background = self.window.backgroundColor;
		NSGraphicsContext *previous = [NSGraphicsContext currentContext];
		NSGraphicsContext *context = [NSGraphicsContext graphicsContextWithBitmapImageRep:bitmap];
		if (context != nil) {
			[NSGraphicsContext setCurrentContext:context];
			CGFloat fillWidth = fmax((CGFloat)bitmap.pixelsWide, bitmap.size.width);
			CGFloat fillHeight = fmax((CGFloat)bitmap.pixelsHigh, bitmap.size.height);
			NSRect fillRect = NSMakeRect(0.0, 0.0, fillWidth, fillHeight);
			NSAppearance *effective = self.effectiveAppearance;
			void (^fill)(void) = ^{
				[background setFill];
				NSRectFillUsingOperation(fillRect, NSCompositingOperationDestinationOver);
			};
			if (effective != nil) {
				[effective performAsCurrentDrawingAppearance:fill];
			} else {
				fill();
			}
			[context flushGraphics];
			[NSGraphicsContext setCurrentContext:previous];
		}
	}
}
@end

@implementation NSButton (BtrcRole)
- (void)btrcConfigureTruncation {
	self.lineBreakMode = NSLineBreakByTruncatingTail;
	if (self.cell != nil) {
		[self.cell setTruncatesLastVisibleLine:YES];
	}
}

- (void)btrcSetButtonRole:(int)role bordered:(BOOL)bordered {
	if (role == 1) {
		if (@available(macOS 11.0, *)) { self.hasDestructiveAction = NO; }
		if (@available(macOS 10.14, *)) { self.bezelColor = [NSColor controlAccentColor]; }
		self.showsBorderOnlyWhileMouseInside = NO;
		self.bordered = YES;
	} else if (role == 2) {
		if (@available(macOS 11.0, *)) { self.hasDestructiveAction = YES; }
		if (@available(macOS 10.14, *)) { self.bezelColor = [NSColor systemRedColor]; }
		self.showsBorderOnlyWhileMouseInside = NO;
		self.bordered = YES;
	} else if (role == 3) {
		if (@available(macOS 11.0, *)) { self.hasDestructiveAction = NO; }
		if (@available(macOS 10.12.2, *)) { self.bezelColor = nil; }
		self.bordered = bordered;
		self.showsBorderOnlyWhileMouseInside = YES;
	} else {
		if (@available(macOS 11.0, *)) { self.hasDestructiveAction = NO; }
		if (@available(macOS 10.12.2, *)) { self.bezelColor = nil; }
		self.showsBorderOnlyWhileMouseInside = NO;
		self.bordered = bordered;
	}
}
@end

@interface BtrcCenteredTextFieldCell : NSTextFieldCell
@property (nonatomic, assign) BOOL btrcSingleBezel;
@end

@implementation BtrcCenteredTextFieldCell
- (NSRect)btrcAdjustedRect:(NSRect)rect {
	if (!self.btrcSingleBezel) { return rect; }
	NSFont *font = self.font != nil ? self.font : [NSFont systemFontOfSize:13.0];
	CGFloat textHeight = ceil(font.ascender - font.descender + font.leading) + 2.0;
	CGFloat insetY = floor((rect.size.height - textHeight) * 0.5);
	if (insetY < 2.0) { insetY = 2.0; }
	CGFloat insetX = 8.0;
	if (rect.size.width <= insetX * 2.0) { insetX = 2.0; }
	NSRect inner = NSMakeRect(
		rect.origin.x + insetX,
		rect.origin.y + insetY,
		fmax(0.0, rect.size.width - insetX * 2.0),
		fmax(0.0, rect.size.height - insetY * 2.0)
	);
	return inner;
}

- (NSRect)drawingRectForBounds:(NSRect)rect {
	if (!self.btrcSingleBezel) { return [super drawingRectForBounds:rect]; }
	return [self btrcAdjustedRect:rect];
}

- (void)editWithFrame:(NSRect)rect inView:(NSView *)controlView editor:(NSText *)textObj delegate:(id)delegate event:(NSEvent *)event {
	[super editWithFrame:[self btrcAdjustedRect:rect] inView:controlView editor:textObj delegate:delegate event:event];
}

- (void)selectWithFrame:(NSRect)rect inView:(NSView *)controlView editor:(NSText *)textObj delegate:(id)delegate start:(NSInteger)selStart length:(NSInteger)selLength {
	[super selectWithFrame:[self btrcAdjustedRect:rect] inView:controlView editor:textObj delegate:delegate start:selStart length:selLength];
}

- (void)drawWithFrame:(NSRect)cellFrame inView:(NSView *)controlView {
	if (!self.btrcSingleBezel) {
		[super drawWithFrame:cellFrame inView:controlView];
		return;
	}
	[NSGraphicsContext saveGraphicsState];
	NSRect borderRect = NSInsetRect(cellFrame, 0.5, 0.5);
	NSBezierPath *path = [NSBezierPath bezierPathWithRoundedRect:borderRect xRadius:6.0 yRadius:6.0];
	[[NSColor textBackgroundColor] setFill];
	[path fill];
	BOOL focused = NO;
	if (controlView != nil && controlView.window != nil) {
		NSResponder *first = controlView.window.firstResponder;
		if (first == controlView) { focused = YES; }
		else if ([first isKindOfClass:[NSTextView class]] && ((NSTextView *)first).delegate == (id)controlView) { focused = YES; }
	}
	if (focused) {
		if (@available(macOS 10.14, *)) { [[NSColor controlAccentColor] setStroke]; }
		else { [[NSColor keyboardFocusIndicatorColor] setStroke]; }
		path.lineWidth = 1.5;
	} else {
		if (@available(macOS 10.14, *)) { [[NSColor separatorColor] setStroke]; }
		else { [[NSColor gridColor] setStroke]; }
		path.lineWidth = 1.0;
	}
	[path stroke];
	[NSGraphicsContext restoreGraphicsState];
	[self drawInteriorWithFrame:cellFrame inView:controlView];
}
@end

@implementation NSTextField (BtrcStyling)
- (void)btrcApplySingleBezelForHeight:(double)height {
	NSFont *font = self.font != nil ? self.font : [NSFont systemFontOfSize:13.0];
	double naturalHeight = fmax(22.0, ceil(font.ascender - font.descender + font.leading) + 7.0);
	BOOL wantSingle = height > naturalHeight + 2.0;
	NSTextFieldCell *existing = [self.cell isKindOfClass:[NSTextFieldCell class]] ? (NSTextFieldCell *)self.cell : nil;
	BOOL isSingleBezel = [existing isKindOfClass:[BtrcCenteredTextFieldCell class]] && ((BtrcCenteredTextFieldCell *)existing).btrcSingleBezel;
	if (!isSingleBezel && !self.bezeled && !self.bordered && !self.drawsBackground) {
		return;
	}
	if (!wantSingle) {
		if (isSingleBezel) {
			BtrcCenteredTextFieldCell *custom = (BtrcCenteredTextFieldCell *)existing;
			custom.btrcSingleBezel = NO;
			self.bezeled = YES;
			self.bezelStyle = NSTextFieldRoundedBezel;
			self.drawsBackground = YES;
			NSNumber *savedRing = objc_getAssociatedObject(self, @selector(btrcApplySingleBezelForHeight:));
			if (savedRing != nil) {
				self.focusRingType = (NSFocusRingType)[savedRing unsignedIntegerValue];
				objc_setAssociatedObject(self, @selector(btrcApplySingleBezelForHeight:), nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
			}
			[self setNeedsDisplay:YES];
		}
		return;
	}
	BtrcCenteredTextFieldCell *custom = nil;
	if ([existing isKindOfClass:[BtrcCenteredTextFieldCell class]]) {
		custom = (BtrcCenteredTextFieldCell *)existing;
	} else if (self.currentEditor == nil) {
		custom = [[BtrcCenteredTextFieldCell alloc] initTextCell:self.stringValue != nil ? self.stringValue : @""];
		if (custom != nil) {
			custom.placeholderString = self.placeholderString;
			custom.font = font;
			custom.enabled = self.enabled;
			custom.editable = self.editable;
			custom.selectable = self.selectable;
			custom.wraps = NO;
			custom.scrollable = YES;
			custom.usesSingleLineMode = YES;
			custom.lineBreakMode = NSLineBreakByClipping;
			custom.alignment = self.alignment;
			custom.textColor = self.textColor;
			custom.controlSize = self.controlSize;
			self.cell = custom;
			BTRC_OBJC_RELEASE(custom);
			custom = (BtrcCenteredTextFieldCell *)self.cell;
		}
	}
	if (custom != nil && !custom.btrcSingleBezel) {
		objc_setAssociatedObject(
			self,
			@selector(btrcApplySingleBezelForHeight:),
			[NSNumber numberWithUnsignedInteger:(NSUInteger)self.focusRingType],
			OBJC_ASSOCIATION_RETAIN_NONATOMIC
		);
		custom.btrcSingleBezel = YES;
		self.bezeled = NO;
		self.bordered = NO;
		self.drawsBackground = NO;
		self.focusRingType = NSFocusRingTypeNone;
		[self setNeedsDisplay:YES];
	}
}

- (void)btrcSetLabelFontSize:(double)size bold:(BOOL)bold monospacedDigits:(BOOL)monospacedDigits {
	if (!isfinite(size) || size <= 0.0 || size > 512.0) { return; }
	NSFont *font = nil;
	if (monospacedDigits) {
		font = [NSFont monospacedDigitSystemFontOfSize:(CGFloat)size
			weight:(bold ? NSFontWeightBold : NSFontWeightRegular)];
	} else {
		font = bold ? [NSFont boldSystemFontOfSize:(CGFloat)size] : [NSFont systemFontOfSize:(CGFloat)size];
	}
	if (font != nil) { self.font = font; }
}

- (void)btrcSetWrapping:(BOOL)wrapping preferredMaxWidth:(double)width {
	self.usesSingleLineMode = !wrapping;
	self.maximumNumberOfLines = wrapping ? 0 : 1;
	self.lineBreakMode = wrapping ? NSLineBreakByWordWrapping : NSLineBreakByTruncatingTail;
	self.preferredMaxLayoutWidth = (wrapping && isfinite(width) && width > 0.0) ? (CGFloat)width : 0.0;
	[self setContentCompressionResistancePriority:(wrapping ? NSLayoutPriorityDefaultLow : NSLayoutPriorityDefaultHigh)
		forOrientation:NSLayoutConstraintOrientationHorizontal];
}
@end

@implementation NSGridView (BtrcGridLookup)
- (long)btrcCellSlotForView:(NSView *)view {
	if (view == nil) { return -1L; }
	NSGridCell *cell = [self cellForView:view];
	if (cell == nil) { return -1L; }
	NSInteger col = [self indexOfColumn:cell.column];
	NSInteger row = [self indexOfRow:cell.row];
	if (col < 0 || row < 0 || col == NSNotFound || row == NSNotFound) { return -1L; }
	return (long)(row * self.numberOfColumns + col);
}
@end

@implementation NSApplication (BtrcAppName)
- (void)btrcSetAppName:(NSString *)name {
	if (name == nil || name.length == 0) { return; }
	NSMenu *mainMenu = self.mainMenu;
	if (mainMenu == nil || mainMenu.numberOfItems == 0) { return; }
	NSMenuItem *appItem = [mainMenu itemAtIndex:0];
	if (appItem == nil) { return; }
	appItem.title = name;
	NSMenu *appMenu = appItem.submenu;
	if (appMenu == nil) { return; }
	appMenu.title = name;
	for (NSMenuItem *item in appMenu.itemArray) {
		if (item.action == @selector(hide:)) {
			item.title = [@"Hide " stringByAppendingString:name];
		} else if (item.action == @selector(terminate:)) {
			item.title = [@"Quit " stringByAppendingString:name];
		}
	}
}
@end

@implementation NSApplication (BtrcClipboard)
- (BOOL)btrcClipboardHasText {
	NSPasteboard *pasteboard = [NSPasteboard generalPasteboard];
	if (pasteboard == nil) { return NO; }
	return [pasteboard stringForType:NSPasteboardTypeString] != nil;
}

- (NSString *)btrcClipboardGetText {
	NSPasteboard *pasteboard = [NSPasteboard generalPasteboard];
	if (pasteboard == nil) { return nil; }
	return [pasteboard stringForType:NSPasteboardTypeString];
}

- (BOOL)btrcClipboardSetText:(NSString *)text {
	NSPasteboard *pasteboard = [NSPasteboard generalPasteboard];
	if (pasteboard == nil) { return NO; }
	[pasteboard clearContents];
	return [pasteboard setString:(text != nil ? text : @"") forType:NSPasteboardTypeString];
}
@end

@implementation NSImage (BtrcPixels)
+ (NSImage *)btrcImageWithRGBA:(const unsigned char *)rgba width:(int)width height:(int)height {
	if (rgba == NULL || width <= 0 || height <= 0) { return nil; }
	uint64_t pixelCount = (uint64_t)width * (uint64_t)height;
	if (pixelCount == 0u || pixelCount > 268435200u) { return nil; }
	size_t rowBytes = (size_t)width * 4u;
	size_t totalBytes = (size_t)pixelCount * 4u;
	NSImage *image = nil;
	@autoreleasepool {
		/* Wrap the caller's buffer without allocating, then retag to sRGB so AppKit
		 * performs a single copy into its owned backing store instead of zero-filling
		 * and copying twice. Fall back to an explicit owned copy if AppKit ever returns
		 * the wrapper itself. */
		unsigned char *planes[5] = { (unsigned char *)rgba, NULL, NULL, NULL, NULL };
		NSBitmapImageRep *rawRep = [[NSBitmapImageRep alloc]
			initWithBitmapDataPlanes:planes
			pixelsWide:width
			pixelsHigh:height
			bitsPerSample:8
			samplesPerPixel:4
			hasAlpha:YES
			isPlanar:NO
			colorSpaceName:NSCalibratedRGBColorSpace
			bitmapFormat:NSBitmapFormatAlphaNonpremultiplied
			bytesPerRow:(NSInteger)rowBytes
			bitsPerPixel:32];
		if (rawRep == nil) {
			return nil;
		}
		NSBitmapImageRep *rep = [rawRep bitmapImageRepByRetaggingWithColorSpace:[NSColorSpace sRGBColorSpace]];
		if (rep == nil || rep == rawRep) {
			BTRC_OBJC_RELEASE(rawRep);
			rawRep = [[NSBitmapImageRep alloc]
				initWithBitmapDataPlanes:NULL
				pixelsWide:width
				pixelsHigh:height
				bitsPerSample:8
				samplesPerPixel:4
				hasAlpha:YES
				isPlanar:NO
				colorSpaceName:NSCalibratedRGBColorSpace
				bitmapFormat:NSBitmapFormatAlphaNonpremultiplied
				bytesPerRow:(NSInteger)rowBytes
				bitsPerPixel:32];
			if (rawRep == nil || [rawRep bitmapData] == NULL) {
				BTRC_OBJC_RELEASE(rawRep);
				return nil;
			}
			memcpy([rawRep bitmapData], rgba, totalBytes);
			rep = [rawRep bitmapImageRepByRetaggingWithColorSpace:[NSColorSpace sRGBColorSpace]];
			if (rep == nil) {
				BTRC_OBJC_RELEASE(rawRep);
				return nil;
			}
		}
		image = [[NSImage alloc] initWithSize:NSMakeSize((CGFloat)width, (CGFloat)height)];
		if (image != nil) {
			[image addRepresentation:rep];
		}
		BTRC_OBJC_RELEASE(rawRep);
	}
	if (image == nil) { return nil; }
	return BTRC_OBJC_AUTORELEASE(image);
}
@end
