#pragma once
#import <AppKit/NSView.h>

/* A layer-backed view that keeps one recorded drawing and redraws it with
 * Core Graphics whenever AppKit asks: after a new drawing, a resize or a
 * change of backing scale. The program records; it never repaints.
 *
 * A drawing arrives between beginDrawing and endDrawing as the numbers of
 * Library.UI.Native.Canvas2D and the images they name, in order. */
@interface BTRCCanvasView : NSView
+ (nullable instancetype)makeView;
- (void)beginDrawing;
- (void)addNumber:(double)value;
- (void)addImage:(nonnull const unsigned char *)rgba width:(int)width height:(int)height;
/* NO when the drawing is malformed or too large; the view is then empty. */
- (BOOL)endDrawing;
@end
