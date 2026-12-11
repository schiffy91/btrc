#include "Canvas2DQuartz.h"

#include <CoreText/CoreText.h>

typedef struct Quartz {
	BtrcCanvasQuartz *canvas;
	CGContextRef context;
	CGColorSpaceRef space;
	/* The fill in force: a gradient, or the context's own fill colour. */
	CGGradientRef gradient;
	bool radial;
	double geometry[4];
} Quartz;

void btrcCanvasQuartzReset(BtrcCanvasQuartz *canvas) {
	for (int index = 0; index < BTRC_CANVAS_IMAGE_LIMIT; ++index) {
		if (canvas->images[index]) { CGImageRelease(canvas->images[index]); canvas->images[index] = NULL; }
	}
	btrcCanvasListReset(&canvas->list);
}

static void save(void *context) { CGContextSaveGState(((Quartz *)context)->context); }

static void restore(void *context) { CGContextRestoreGState(((Quartz *)context)->context); }

static void transform(void *context, const double m[6]) {
	CGContextConcatCTM(((Quartz *)context)->context, CGAffineTransformMake(m[0], m[1], m[2], m[3], m[4], m[5]));
}

/* Replace the context's current path with the shape. False for a shape with no outline. */
static bool trace(CGContextRef context, const BtrcCanvasShape *shape) {
	CGContextBeginPath(context);
	CGRect box = CGRectMake(shape->x, shape->y, shape->width, shape->height);
	if (shape->kind == BTRC_CANVAS_RECT) { CGContextAddRect(context, box); return true; }
	if (shape->kind == BTRC_CANVAS_ROUNDED_RECT) {
		CGPathRef rounded = CGPathCreateWithRoundedRect(box, shape->radius, shape->radius, NULL);
		CGContextAddPath(context, rounded);
		CGPathRelease(rounded);
		return true;
	}
	const double *s = shape->steps;
	for (int at = 0; at < shape->stepCount;) {
		switch ((int)s[at]) {
		case BTRC_CANVAS_MOVE: CGContextMoveToPoint(context, s[at + 1], s[at + 2]); at += 3; break;
		case BTRC_CANVAS_LINE: CGContextAddLineToPoint(context, s[at + 1], s[at + 2]); at += 3; break;
		case BTRC_CANVAS_QUAD: CGContextAddQuadCurveToPoint(context, s[at + 1], s[at + 2], s[at + 3], s[at + 4]); at += 5; break;
		case BTRC_CANVAS_CUBIC: CGContextAddCurveToPoint(context, s[at + 1], s[at + 2], s[at + 3], s[at + 4], s[at + 5], s[at + 6]); at += 7; break;
		default: CGContextClosePath(context); at += 1; break;
		}
	}
	return !CGContextIsPathEmpty(context);
}

static void clip(void *context, const BtrcCanvasShape *shape) {
	CGContextRef target = ((Quartz *)context)->context;
	/* Core Graphics ignores a clip to an empty path; the drawing means "nothing shows". */
	if (trace(target, shape)) { CGContextClip(target); } else { CGContextClipToRect(target, CGRectZero); }
}

static void dropGradient(Quartz *quartz) {
	if (quartz->gradient) { CGGradientRelease(quartz->gradient); quartz->gradient = NULL; }
}

static void fillColor(void *context, const double rgba[4]) {
	Quartz *quartz = context;
	dropGradient(quartz);
	CGFloat components[4] = {rgba[0] / 255.0, rgba[1] / 255.0, rgba[2] / 255.0, rgba[3] / 255.0};
	CGContextSetFillColorSpace(quartz->context, quartz->space);
	CGContextSetFillColor(quartz->context, components);
}

static void fillGradient(Quartz *quartz, bool radial, const double *geometry, int numbers, const BtrcCanvasStop *stops, int count) {
	dropGradient(quartz);
	CGFloat components[BTRC_CANVAS_STOP_LIMIT * 4];
	CGFloat locations[BTRC_CANVAS_STOP_LIMIT];
	for (int index = 0; index < count; ++index) {
		locations[index] = stops[index].offset;
		components[index * 4 + 0] = stops[index].red / 255.0;
		components[index * 4 + 1] = stops[index].green / 255.0;
		components[index * 4 + 2] = stops[index].blue / 255.0;
		components[index * 4 + 3] = stops[index].alpha / 255.0;
	}
	quartz->gradient = CGGradientCreateWithColorComponents(quartz->space, components, locations, (size_t)count);
	quartz->radial = radial;
	for (int index = 0; index < numbers; ++index) { quartz->geometry[index] = geometry[index]; }
}

static void fillLinear(void *context, const double line[4], const BtrcCanvasStop *stops, int count) { fillGradient(context, false, line, 4, stops, count); }

static void fillRadial(void *context, const double circle[3], const BtrcCanvasStop *stops, int count) { fillGradient(context, true, circle, 3, stops, count); }

/* Paint the gradient over everything the clip lets through. */
static void pour(Quartz *quartz) {
	const double *g = quartz->geometry;
	CGGradientDrawingOptions beyond = kCGGradientDrawsBeforeStartLocation | kCGGradientDrawsAfterEndLocation;
	if (quartz->radial) { CGContextDrawRadialGradient(quartz->context, quartz->gradient, CGPointMake(g[0], g[1]), 0.0, CGPointMake(g[0], g[1]), g[2], beyond); }
	else { CGContextDrawLinearGradient(quartz->context, quartz->gradient, CGPointMake(g[0], g[1]), CGPointMake(g[2], g[3]), beyond); }
}

static void fill(void *context, const BtrcCanvasShape *shape) {
	Quartz *quartz = context;
	if (!trace(quartz->context, shape)) { return; }
	if (!quartz->gradient) { CGContextFillPath(quartz->context); return; }
	CGContextSaveGState(quartz->context);
	CGContextClip(quartz->context);
	pour(quartz);
	CGContextRestoreGState(quartz->context);
}

static void strokeColor(void *context, const double rgba[4]) {
	Quartz *quartz = context;
	CGFloat components[4] = {rgba[0] / 255.0, rgba[1] / 255.0, rgba[2] / 255.0, rgba[3] / 255.0};
	CGContextSetStrokeColorSpace(quartz->context, quartz->space);
	CGContextSetStrokeColor(quartz->context, components);
}

static void strokeWidth(void *context, double width) { CGContextSetLineWidth(((Quartz *)context)->context, width); }

static void stroke(void *context, const BtrcCanvasShape *shape) {
	CGContextRef target = ((Quartz *)context)->context;
	if (trace(target, shape)) { CGContextStrokePath(target); }
}

/* The system interface font at a size, at one of the four weights a drawing may ask for. */
static CTFontRef fontFor(double size, int weight) {
	CTFontRef base = CTFontCreateUIFontForLanguage(kCTFontUIFontSystem, size, NULL);
	if (!base || weight == 400) { return base; }
	CGFloat heaviness = weight == 500 ? 0.23 : weight == 600 ? 0.3 : 0.4;
	CFNumberRef number = CFNumberCreate(NULL, kCFNumberCGFloatType, &heaviness);
	CFDictionaryRef traits = CFDictionaryCreate(NULL, (const void *[]){kCTFontWeightTrait}, (const void *[]){number}, 1, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
	CFDictionaryRef attributes = CFDictionaryCreate(NULL, (const void *[]){kCTFontTraitsAttribute}, (const void *[]){traits}, 1, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
	CTFontDescriptorRef plain = CTFontCopyFontDescriptor(base);
	CTFontDescriptorRef heavier = CTFontDescriptorCreateCopyWithAttributes(plain, attributes);
	CTFontRef font = CTFontCreateWithFontDescriptor(heavier, size, NULL);
	CFRelease(heavier);
	CFRelease(plain);
	CFRelease(attributes);
	CFRelease(traits);
	CFRelease(number);
	if (!font) { return base; }
	CFRelease(base);
	return font;
}

static void text(void *context, const char *utf8, double x, double y, double size, int weight) {
	Quartz *quartz = context;
	CFStringRef string = CFStringCreateWithCString(NULL, utf8, kCFStringEncodingUTF8);
	CTFontRef font = fontFor(size, weight);
	if (!string || !font) {
		if (string) { CFRelease(string); }
		if (font) { CFRelease(font); }
		return;
	}
	CFDictionaryRef attributes = CFDictionaryCreate(NULL, (const void *[]){kCTFontAttributeName, kCTForegroundColorFromContextAttributeName}, (const void *[]){font, kCFBooleanTrue}, 2, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
	CFAttributedStringRef attributed = CFAttributedStringCreate(NULL, string, attributes);
	CTLineRef line = CTLineCreateWithAttributedString(attributed);
	/* Core Text draws with y upwards from the baseline: turn the line over about it. */
	CGAffineTransform upright = CGAffineTransformMake(1.0, 0.0, 0.0, -1.0, x, y + CTFontGetAscent(font));
	CGContextSaveGState(quartz->context);
	CGContextConcatCTM(quartz->context, upright);
	CGContextSetTextMatrix(quartz->context, CGAffineTransformIdentity);
	CGContextSetTextPosition(quartz->context, 0.0, 0.0);
	if (quartz->gradient) {
		CGContextSetTextDrawingMode(quartz->context, kCGTextClip);
		CTLineDraw(line, quartz->context);
		CGContextConcatCTM(quartz->context, CGAffineTransformInvert(upright));
		pour(quartz);
	} else {
		CGContextSetTextDrawingMode(quartz->context, kCGTextFill);
		CTLineDraw(line, quartz->context);
	}
	CGContextRestoreGState(quartz->context);
	CFRelease(line);
	CFRelease(attributed);
	CFRelease(attributes);
	CFRelease(font);
	CFRelease(string);
}

static void image(void *context, int index, const BtrcCanvasImage *image, double x, double y, double width, double height) {
	Quartz *quartz = context;
	CGImageRef decoded = quartz->canvas->images[index];
	if (!decoded) {
		size_t length = (size_t)image->width * (size_t)image->height * 4u;
		CGDataProviderRef provider = CGDataProviderCreateWithData(NULL, image->pixels, length, NULL);
		if (!provider) { return; }
		/* The list owns the pixels and outlives this image: both go in btrcCanvasQuartzReset. */
		decoded = CGImageCreate((size_t)image->width, (size_t)image->height, 8, 32, (size_t)image->width * 4u, quartz->space, (CGBitmapInfo)kCGImageAlphaLast | kCGBitmapByteOrderDefault, provider, NULL, true, kCGRenderingIntentDefault);
		CGDataProviderRelease(provider);
		if (!decoded) { return; }
		quartz->canvas->images[index] = decoded;
	}
	/* Core Graphics draws an image's first row at the bottom of its rectangle. */
	CGContextSaveGState(quartz->context);
	CGContextConcatCTM(quartz->context, CGAffineTransformMake(1.0, 0.0, 0.0, -1.0, x, y + height));
	CGContextDrawImage(quartz->context, CGRectMake(0.0, 0.0, width, height), decoded);
	CGContextRestoreGState(quartz->context);
}

void btrcCanvasQuartzDraw(BtrcCanvasQuartz *canvas, CGContextRef context) {
	Quartz quartz = {.canvas = canvas, .context = context, .space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB)};
	if (!quartz.space) { return; }
	CGContextSaveGState(context);
	CGContextSetLineJoin(context, kCGLineJoinRound);
	CGContextSetLineCap(context, kCGLineCapRound);
	CGContextSetLineWidth(context, 1.0);
	fillColor(&quartz, (const double[4]){0.0, 0.0, 0.0, 255.0});
	strokeColor(&quartz, (const double[4]){0.0, 0.0, 0.0, 255.0});
	BtrcCanvasPainter painter = {&quartz, save, restore, transform, clip, fillColor, fillLinear, fillRadial, strokeColor, strokeWidth, fill, stroke, text, image};
	btrcCanvasListReplay(&canvas->list, &painter);
	dropGradient(&quartz);
	CGContextRestoreGState(context);
	CGColorSpaceRelease(quartz.space);
}
