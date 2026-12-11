#import <CoreGraphics/CoreGraphics.h>
#import <QuartzCore/QuartzCore.h>
#include <dlfcn.h>
#include <stdio.h>
#import "MaterialProbe.h"

static BOOL probeIsMaterial(NSView *view) {
	return [view isKindOfClass:[NSVisualEffectView class]] || [NSStringFromClass([view class]) isEqualToString:@"NSGlassEffectView"];
}

static void probeCollect(NSView *view, NSMutableArray *materials, NSMutableArray *metal) {
	if (probeIsMaterial(view)) { [materials addObject:view]; }
	if ([view.layer isKindOfClass:[CAMetalLayer class]]) { [metal addObject:view]; }
	for (NSView *child in view.subviews) { probeCollect(child, materials, metal); }
}

static void probeViews(NSMutableArray *materials, NSMutableArray *metal) {
	for (NSWindow *window in [NSApp windows]) {
		if (window.contentView != nil) { probeCollect(window.contentView, materials, metal); }
	}
}

static BOOL probeHasBackdrop(CALayer *layer) {
	if ([NSStringFromClass([layer class]) isEqualToString:@"CABackdropLayer"]) { return YES; }
	for (CALayer *child in layer.sublayers) {
		if (probeHasBackdrop(child)) { return YES; }
	}
	return NO;
}

/* The ancestor of `view` that is a direct child of `container`. */
static NSView *probeChildOf(NSView *view, NSView *container) {
	NSView *current = view;
	while (current != nil && current.superview != container) { current = current.superview; }
	return current;
}

@implementation MaterialProbe
+ (int)materialViews {
	NSMutableArray *materials = [NSMutableArray array];
	probeViews(materials, [NSMutableArray array]);
	return (int)materials.count;
}

+ (int)glassViews {
	NSMutableArray *materials = [NSMutableArray array];
	probeViews(materials, [NSMutableArray array]);
	int count = 0;
	for (NSView *view in materials) {
		if (![view isKindOfClass:[NSVisualEffectView class]]) { count++; }
	}
	return count;
}

+ (int)backdropMaterials {
	NSMutableArray *materials = [NSMutableArray array];
	probeViews(materials, [NSMutableArray array]);
	int count = 0;
	for (NSView *view in materials) {
		if (view.layer != nil && probeHasBackdrop(view.layer)) { count++; }
	}
	return count;
}

+ (int)inactiveFollowers {
	NSMutableArray *materials = [NSMutableArray array];
	probeViews(materials, [NSMutableArray array]);
	int count = 0;
	for (NSView *view in materials) {
		if ([view isKindOfClass:[NSVisualEffectView class]] && ((NSVisualEffectView *)view).state == NSVisualEffectStateFollowsWindowActiveState && !view.window.isKeyWindow) { count++; }
	}
	return count;
}

+ (void)activateFollowers {
	NSMutableArray *materials = [NSMutableArray array];
	probeViews(materials, [NSMutableArray array]);
	for (NSView *view in materials) {
		if ([view isKindOfClass:[NSVisualEffectView class]] && ((NSVisualEffectView *)view).state == NSVisualEffectStateFollowsWindowActiveState) { ((NSVisualEffectView *)view).state = NSVisualEffectStateActive; }
	}
}

+ (int)hiddenMaterials {
	NSMutableArray *materials = [NSMutableArray array];
	probeViews(materials, [NSMutableArray array]);
	int count = 0;
	for (NSView *view in materials) {
		if (view.isHiddenOrHasHiddenAncestor) { count++; }
	}
	return count;
}

+ (int)materialsBelowMetal {
	NSMutableArray *materials = [NSMutableArray array];
	NSMutableArray *metal = [NSMutableArray array];
	probeViews(materials, metal);
	int count = 0;
	for (NSView *material in materials) {
		for (NSView *gpu in metal) {
			NSView *container = gpu.superview;
			NSView *branch = probeChildOf(material, container);
			if (branch == nil) { continue; }
			NSUInteger below = [container.subviews indexOfObject:branch];
			NSUInteger above = [container.subviews indexOfObject:gpu];
			if (below != NSNotFound && above != NSNotFound && below < above) {
				count++;
				break;
			}
		}
	}
	return count;
}

+ (int)transparentMetalLayers {
	NSMutableArray *metal = [NSMutableArray array];
	probeViews([NSMutableArray array], metal);
	int count = 0;
	for (NSView *view in metal) {
		if (!view.layer.opaque) { count++; }
	}
	return count;
}

+ (void)describe {
	NSMutableArray *materials = [NSMutableArray array];
	probeViews(materials, [NSMutableArray array]);
	for (NSView *view in materials) {
		NSRect frame = [view convertRect:view.bounds toView:nil];
		NSString *detail = @"";
		if ([view isKindOfClass:[NSVisualEffectView class]]) {
			NSVisualEffectView *effect = (NSVisualEffectView *)view;
			detail = [NSString stringWithFormat:@"NSVisualEffectMaterial %ld, %@, %@", (long)effect.material, effect.blendingMode == NSVisualEffectBlendingModeBehindWindow ? @"behind window" : @"within window",
				effect.state == NSVisualEffectStateActive ? @"active" : @"follows window"];
		} else {
			detail = @"Liquid Glass";
		}
		printf("material: %s at %.0f,%.0f %.0fx%.0f, backdrop layer %s, hidden %s, %s\n", NSStringFromClass([view class]).UTF8String, frame.origin.x, frame.origin.y, frame.size.width, frame.size.height,
			probeHasBackdrop(view.layer) ? "yes" : "no", view.isHiddenOrHasHiddenAncestor ? "yes" : "no", detail.UTF8String);
	}
}

+ (int)screenLocked {
	CFDictionaryRef session = CGSessionCopyCurrentDictionary();
	if (session == NULL) { return 1; }
	CFBooleanRef locked = (CFBooleanRef)CFDictionaryGetValue(session, CFSTR("CGSSessionScreenIsLocked"));
	int result = locked != NULL && CFBooleanGetValue(locked) ? 1 : 0;
	CFRelease(session);
	return result;
}

/* Writes the first window as the window server composited it to
 * material.png. CGWindowListCreateImage is looked up at run time: newer SDKs
 * mark it unavailable, but a process may still capture its own windows. */
+ (int)captureWindow {
	typedef CGImageRef (*ProbeCreateImage)(CGRect, CGWindowListOption, CGWindowID, CGWindowImageOption);
	ProbeCreateImage create = (ProbeCreateImage)dlsym(RTLD_DEFAULT, "CGWindowListCreateImage");
	NSWindow *window = [NSApp windows].firstObject;
	if (create == NULL || window == nil) { return 0; }
	CGImageRef image = create(CGRectNull, kCGWindowListOptionIncludingWindow, (CGWindowID)window.windowNumber, kCGWindowImageBoundsIgnoreFraming | kCGWindowImageBestResolution);
	if (image == NULL) { return 0; }
	NSBitmapImageRep *bitmap = [[NSBitmapImageRep alloc] initWithCGImage:image];
	CGImageRelease(image);
	NSData *png = [bitmap representationUsingType:NSBitmapImageFileTypePNG properties:@{}];
	BOOL written = [png writeToFile:@"material.png" atomically:YES];
#if !__has_feature(objc_arc)
	[bitmap release];
#endif
	return written ? 1 : 0;
}

+ (void)spin:(double)seconds {
	@autoreleasepool { [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:seconds]]; }
}
@end
