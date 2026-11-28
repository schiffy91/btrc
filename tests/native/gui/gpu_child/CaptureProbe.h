#import <AppKit/AppKit.h>

@interface CaptureProbe : NSObject
+ (NSUInteger)childCount:(NSView *)view;
+ (NSPoint)layerPosition:(NSView *)view;
+ (void)drainRunLoop;
@end
