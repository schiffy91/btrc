#import <AppKit/AppKit.h>

@interface NSWindow (BtrcDisplay)
- (int)btrcRefreshRateMillihertz;
- (long long)btrcDisplayId;
@end

@interface NSView (BtrcCursor)
- (BOOL)btrcSetCursorKind:(int)kind;
- (BOOL)btrcSetPixelCursor:(const unsigned char *)rgba width:(int)width height:(int)height hotX:(int)hotX hotY:(int)hotY;
@end
