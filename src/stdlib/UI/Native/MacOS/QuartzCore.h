#import <AppKit/AppKit.h>
#import <QuartzCore/QuartzCore.h>

@interface CAMetalLayer (BtrcEDR)
- (void)btrcSetExtendedSRGB:(BOOL)enabled;
/* Layer-hosting geometry: drawn centred, never stretched, while a resize
 * waits for the next drawable. */
- (void)btrcConfigureLayerGeometry;
/* The layer's geometry, scale and drawable size in one transaction without
 * implicit animation. */
- (void)btrcSyncGeometryToView:(NSView *)view scale:(double)scale width:(double)pixelWidth height:(double)pixelHeight;
/* The EDR headroom of the view's screen (the main screen when the view has
 * none), at least 1.0. */
- (double)btrcCurrentEdrHeadroomForView:(NSView *)view;
- (double)btrcPotentialEdrHeadroomForView:(NSView *)view;
@end
