#import "QuartzCore.h"

@implementation CAMetalLayer (BtrcEDR)
- (void)btrcSetExtendedSRGB:(BOOL)enabled {
	self.wantsExtendedDynamicRangeContent = enabled;
	self.contentsGravity = kCAGravityCenter;
	if (enabled) {
		CGColorSpaceRef cs = CGColorSpaceCreateWithName(kCGColorSpaceExtendedSRGB);
		if (cs) {
			self.colorspace = cs;
			CGColorSpaceRelease(cs);
		}
	} else {
		self.colorspace = NULL;
	}
}

- (void)btrcConfigureLayerGeometry {
	[CATransaction begin];
	[CATransaction setDisableActions:YES];
	self.contentsGravity = kCAGravityCenter;
	self.needsDisplayOnBoundsChange = YES;
	[CATransaction commit];
}

- (void)btrcSyncGeometryToView:(NSView *)view scale:(double)scale width:(double)pixelWidth height:(double)pixelHeight {
	if (view == nil) { return; }
	[CATransaction begin];
	[CATransaction setDisableActions:YES];
	if (view.layer == self) {
		/* AppKit positions the hosting layer in the parent view. */
		CGRect bounds = self.bounds;
		bounds.size = view.bounds.size;
		self.bounds = bounds;
	} else {
		self.frame = view.bounds;
	}
	if (scale > 0.0) { self.contentsScale = (CGFloat)scale; }
	if (pixelWidth > 0.0 && pixelHeight > 0.0) { self.drawableSize = CGSizeMake((CGFloat)pixelWidth, (CGFloat)pixelHeight); }
	[CATransaction commit];
}

static NSScreen *btrcScreenOfView(NSView *view) {
	NSScreen *screen = view.window.screen;
	return screen != nil ? screen : [NSScreen mainScreen];
}

- (double)btrcCurrentEdrHeadroomForView:(NSView *)view {
	NSScreen *screen = btrcScreenOfView(view);
	double value = screen != nil ? (double)screen.maximumExtendedDynamicRangeColorComponentValue : 1.0;
	return value >= 1.0 ? value : 1.0;
}

- (double)btrcPotentialEdrHeadroomForView:(NSView *)view {
	NSScreen *screen = btrcScreenOfView(view);
	double value = screen != nil ? (double)screen.maximumPotentialExtendedDynamicRangeColorComponentValue : 1.0;
	return value >= 1.0 ? value : 1.0;
}
@end
