#import <AppKit/AppKit.h>

/* Reads the state of the first CAMetalLayer in the application's windows,
 * independently of the GPU driver that configured it. */
@interface LayerProbe : NSObject
/* The layer's MTLPixelFormat, or 0 when no window hosts a Metal layer. */
+ (int)pixelFormat;
/* 0 no layer, 1 a layer without a color space, 2 sRGB, 3 Display P3,
 * 4 ITU-R BT.2020 with the sRGB curve, 5 extended linear sRGB, 6 extended
 * sRGB, 9 any other space. */
+ (int)colorSpace;
+ (BOOL)wantsExtendedRange;
@end
