#import <AppKit/AppKit.h>
#include <stdlib.h>
#include <string.h>
#include "AppleSymbols.h"

/* The symbol is drawn into an RGBA bitmap (AppKit does not draw into an
 * alpha-only one), whose alpha is kept, at the requested
 * size, scaled to fit the square with its aspect ratio kept. Bitmap rows
 * are stored top first. */
bool btrcIconsRenderAppleSymbol(const char *name, int pixels, unsigned char *rgba) {
	if (name == NULL || rgba == NULL || pixels <= 0 || pixels > 4096) { return false; }
	@autoreleasepool {
		NSString *symbol = [NSString stringWithUTF8String:name];
		if (symbol == nil) { return false; }
		NSImage *image = [NSImage imageWithSystemSymbolName:symbol accessibilityDescription:nil];
		if (image == nil) { return false; }
		NSImageSymbolConfiguration *configuration = [NSImageSymbolConfiguration configurationWithPointSize:(CGFloat)pixels weight:NSFontWeightRegular scale:NSImageSymbolScaleMedium];
		NSImage *sized = [image imageWithSymbolConfiguration:configuration];
		if (sized == nil) { sized = image; }
		NSSize natural = sized.size;
		if (natural.width <= 0.0 || natural.height <= 0.0) { return false; }
		size_t side = (size_t)pixels;
		unsigned char *pixelsRGBA = calloc(side * side, 4);
		if (pixelsRGBA == NULL) { return false; }
		CGColorSpaceRef space = CGColorSpaceCreateDeviceRGB();
		CGContextRef context = space == NULL ? NULL : CGBitmapContextCreate(pixelsRGBA, side, side, 8, side * 4, space, (CGBitmapInfo)kCGImageAlphaPremultipliedLast | (CGBitmapInfo)kCGBitmapByteOrder32Big);
		if (space != NULL) { CGColorSpaceRelease(space); }
		if (context == NULL) {
			free(pixelsRGBA);
			return false;
		}
		CGFloat scale = MIN((CGFloat)pixels / natural.width, (CGFloat)pixels / natural.height);
		CGFloat width = natural.width * scale;
		CGFloat height = natural.height * scale;
		NSRect target = NSMakeRect(((CGFloat)pixels - width) / 2.0, ((CGFloat)pixels - height) / 2.0, width, height);
		NSGraphicsContext *graphics = [NSGraphicsContext graphicsContextWithCGContext:context flipped:NO];
		[NSGraphicsContext saveGraphicsState];
		[NSGraphicsContext setCurrentContext:graphics];
		[sized drawInRect:target fromRect:NSZeroRect operation:NSCompositingOperationSourceOver fraction:1.0];
		[NSGraphicsContext restoreGraphicsState];
		CGContextFlush(context);
		CGContextRelease(context);
		for (size_t index = 0; index < side * side; index++) {
			rgba[index * 4] = 255;
			rgba[index * 4 + 1] = 255;
			rgba[index * 4 + 2] = 255;
			rgba[index * 4 + 3] = pixelsRGBA[index * 4 + 3];
		}
		free(pixelsRGBA);
		return true;
	}
}
