/* The canvas control on iOS and iPadOS: a view that keeps one recorded
 * drawing and redraws it with Core Graphics into its own layer whenever UIKit
 * asks, after a new drawing, a change of size or a change of display scale.
 * The painter is the one AppKit uses (../Canvas2DQuartz.c). */
#import "UIKitShimPrivate.h"
#include "../Shim/Canvas2D.h"
#include "../Canvas2DQuartz.h"

/* The program's thread fills `pending`; the main thread draws `canvas`. End
 * moves one into the other on the main thread, so drawing never meets a list
 * that is still being written. */
@interface BTRCCanvasPicture : UIView {
@public
	BtrcCanvasQuartz canvas;
	BtrcCanvasList pending;
}
@end

@implementation BTRCCanvasPicture

- (void)dealloc {
	btrcCanvasQuartzReset(&canvas);
	btrcCanvasListReset(&pending);
	[super dealloc];
}

/* UIKit hands drawRect: a context with the origin at the top-left and y downwards. */
- (void)drawRect:(CGRect)dirty {
	(void)dirty;
	CGContextRef context = UIGraphicsGetCurrentContext();
	if (!context) { return; }
	CGContextSaveGState(context);
	CGContextClipToRect(context, self.bounds);
	btrcCanvasQuartzDraw(&canvas, context);
	CGContextRestoreGState(context);
}

@end

static BTRCCanvasPicture *picture(BtrcShimControl *control) {
	return (BTRCCanvasPicture *)btrcUIKitControl(control)->view;
}

BtrcShimControl *btrcShimCanvasCreate(unsigned int identifier) {
	__block BtrcShimControl *control = NULL;
	btrcUIKitOnMain(^{
		BTRCCanvasPicture *view = [[[BTRCCanvasPicture alloc] initWithFrame:CGRectZero] autorelease];
		view.opaque = NO;
		view.backgroundColor = UIColor.clearColor;
		view.userInteractionEnabled = NO;
		/* Draw again at the new size instead of stretching the old pixels. */
		view.contentMode = UIViewContentModeRedraw;
		view.layer.drawsAsynchronously = YES;
		control = btrcUIKitControlAdopt(BTRC_UIKIT_PICTURE, identifier, view);
	});
	return control;
}

void btrcShimCanvasBegin(BtrcShimControl *control) { btrcCanvasListReset(&picture(control)->pending); }

void btrcShimCanvasNumber(BtrcShimControl *control, double value) { btrcCanvasListNumber(&picture(control)->pending, value); }

void btrcShimCanvasImage(BtrcShimControl *control, const unsigned char *rgba, int width, int height) {
	btrcCanvasListImage(&picture(control)->pending, rgba, width, height);
}

bool btrcShimCanvasEnd(BtrcShimControl *control) {
	BTRCCanvasPicture *view = picture(control);
	/* A refused list is already empty, so the view ends up empty either way. */
	bool accepted = btrcCanvasListCheck(&view->pending);
	btrcUIKitOnMain(^{
		btrcCanvasQuartzReset(&view->canvas);
		view->canvas.list = view->pending;
		view->pending = (BtrcCanvasList){0};
		[view setNeedsDisplay];
	});
	return accepted;
}
