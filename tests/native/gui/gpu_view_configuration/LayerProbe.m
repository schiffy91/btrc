#import "LayerProbe.h"
#import <QuartzCore/QuartzCore.h>

static CAMetalLayer *btrcProbeLayerUnder(NSView *view) {
	if ([view.layer isKindOfClass:[CAMetalLayer class]]) { return (CAMetalLayer *)view.layer; }
	for (NSView *child in view.subviews) {
		CAMetalLayer *found = btrcProbeLayerUnder(child);
		if (found != nil) { return found; }
	}
	return nil;
}

static CAMetalLayer *btrcProbeLayer(void) {
	for (NSWindow *window in NSApp.windows) {
		CAMetalLayer *found = btrcProbeLayerUnder(window.contentView);
		if (found != nil) { return found; }
	}
	return nil;
}

@implementation LayerProbe
+ (int)pixelFormat {
	CAMetalLayer *layer = btrcProbeLayer();
	return layer == nil ? 0 : (int)layer.pixelFormat;
}

+ (int)colorSpace {
	CAMetalLayer *layer = btrcProbeLayer();
	if (layer == nil) { return 0; }
	CGColorSpaceRef space = layer.colorspace;
	if (space == NULL) { return 1; }
	CFStringRef name = CGColorSpaceCopyName(space);
	if (name == NULL) { return 9; }
	int code = 9;
	if (CFEqual(name, kCGColorSpaceSRGB)) { code = 2; }
	else if (CFEqual(name, kCGColorSpaceDisplayP3)) { code = 3; }
	else if (CFEqual(name, kCGColorSpaceITUR_2020_sRGBGamma)) { code = 4; }
	else if (CFEqual(name, kCGColorSpaceExtendedLinearSRGB)) { code = 5; }
	else if (CFEqual(name, kCGColorSpaceExtendedSRGB)) { code = 6; }
	CFRelease(name);
	return code;
}

+ (BOOL)wantsExtendedRange {
	CAMetalLayer *layer = btrcProbeLayer();
	return layer != nil && layer.wantsExtendedDynamicRangeContent;
}
@end
