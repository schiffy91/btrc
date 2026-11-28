#import "CaptureProbe.h"
#import <QuartzCore/QuartzCore.h>

@implementation CaptureProbe
+ (NSUInteger)childCount:(NSView *)view { return view.subviews.count; }
+ (NSPoint)layerPosition:(NSView *)view { return view.layer.position; }
/* One turn of the main run loop without dispatching input events: the main
 * queue and run-loop sources make progress while setup waits on the GPU. */
+ (void)drainRunLoop { [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate distantPast]]; }
@end
