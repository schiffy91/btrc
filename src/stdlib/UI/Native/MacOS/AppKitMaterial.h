#pragma once
#import <AppKit/NSView.h>

/* A view holding one system material that fills it: NSGlassEffectView for
 * bars, popovers and sheets where the system has it (macOS 26 and later,
 * whose own sheet material is opaque), found at run time so this builds
 * with older SDKs, else NSVisualEffectView. `kind`
 * is a MaterialViewKind: 0 window, 1 sidebar, 2 bar, 3 popover, 4 sheet. */
@interface BTRCMaterialHost : NSView
+ (instancetype)makeViewWithKind:(int)kind;
/* Makes a view's layer composite with transparency. */
+ (void)showThrough:(NSView *)view;
- (BOOL)isGlass;
/* Tints glass and returns YES; returns NO for other materials. */
- (BOOL)setTintRed:(double)red green:(double)green blue:(double)blue alpha:(double)alpha;
- (void)setMaterialCornerRadius:(double)radius;
@end
