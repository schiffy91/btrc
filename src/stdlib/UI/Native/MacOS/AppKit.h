#import <AppKit/AppKit.h>

@interface NSWindow (BtrcDisplay)
- (int)btrcRefreshRateMillihertz;
- (long long)btrcDisplayId;
- (void)btrcBeginSheet:(NSWindow *)sheet;
- (void)btrcEndSheet:(NSWindow *)sheet;
@end

@interface NSView (BtrcCursor)
- (BOOL)btrcSetCursorKind:(int)kind;
- (BOOL)btrcSetPixelCursor:(const unsigned char *)rgba width:(int)width height:(int)height hotX:(int)hotX hotY:(int)hotY;
- (void)btrcCacheDisplayInRect:(NSRect)rect toBitmapImageRep:(NSBitmapImageRep *)bitmap;
@end

@interface NSButton (BtrcRole)
- (void)btrcConfigureTruncation;
- (void)btrcSetButtonRole:(int)role bordered:(BOOL)bordered;
@end

@interface NSTextField (BtrcStyling)
- (void)btrcApplySingleBezelForHeight:(double)height;
- (void)btrcSetLabelFontSize:(double)size bold:(BOOL)bold monospacedDigits:(BOOL)monospacedDigits;
- (void)btrcSetWrapping:(BOOL)wrapping preferredMaxWidth:(double)width;
@end

@interface NSGridView (BtrcGridLookup)
- (long)btrcCellSlotForView:(NSView *)view;
@end

@interface NSApplication (BtrcAppName)
- (void)btrcSetAppName:(NSString *)name;
@end

@interface NSImage (BtrcPixels)
+ (NSImage *)btrcImageWithRGBA:(const unsigned char *)rgba width:(int)width height:(int)height;
@end

#import "AppKitControls.h"
#import "AppKitTelemetry.h"
