#import "AppKitCanvas.h"
#import "../Canvas2DQuartz.h"
#import <AppKit/AppKit.h>
#import <QuartzCore/QuartzCore.h>

@implementation BTRCCanvasView {
	BtrcCanvasQuartz _canvas;
}

+ (instancetype)makeView {
	BTRCCanvasView *view = [[BTRCCanvasView alloc] initWithFrame:NSZeroRect];
	view.wantsLayer = YES;
	view.layerContentsRedrawPolicy = NSViewLayerContentsRedrawDuringViewResize;
	/* Let Core Animation queue the Core Graphics calls instead of running them inside drawRect:. */
	view.layer.drawsAsynchronously = YES;
	return [view autorelease];
}

- (void)dealloc {
	btrcCanvasQuartzReset(&_canvas);
	[super dealloc];
}

- (BOOL)isFlipped { return YES; }

- (BOOL)isOpaque { return NO; }

- (void)beginDrawing { btrcCanvasQuartzReset(&_canvas); }

- (void)addNumber:(double)value { btrcCanvasListNumber(&_canvas.list, value); }

- (void)addImage:(const unsigned char *)rgba width:(int)width height:(int)height { btrcCanvasListImage(&_canvas.list, rgba, width, height); }

- (BOOL)endDrawing {
	BOOL accepted = btrcCanvasListCheck(&_canvas.list);
	if (!accepted) { btrcCanvasQuartzReset(&_canvas); }
	self.needsDisplay = YES;
	return accepted;
}

- (void)drawRect:(NSRect)dirty {
	(void)dirty;
	CGContextRef context = NSGraphicsContext.currentContext.CGContext;
	if (!context) { return; }
	CGContextSaveGState(context);
	CGContextClipToRect(context, NSRectToCGRect(self.bounds));
	btrcCanvasQuartzDraw(&_canvas, context);
	CGContextRestoreGState(context);
}

@end
