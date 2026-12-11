/* The material control over UIKit (../Shim/Material.h): a UIVisualEffectView
 * the placement puts beneath the window's drawn frame (UIKitControls.m), so
 * the material shows where the frame, a CAMetalLayer that is then not
 * opaque, is transparent. Liquid Glass (UIGlassEffect, iOS 26 and later)
 * for bars, popovers and sheets; a system blur for every other kind and on
 * older systems. */
#import "UIKitShimPrivate.h"
#include "../Shim/Material.h"

#if defined(__IPHONE_26_0)
#define BTRC_UIKIT_HAS_GLASS 1
#else
#define BTRC_UIKIT_HAS_GLASS 0
#endif

/* The material's view. It takes no touches: they go to whatever lies over
 * it. */
@interface BtrcUIKitMaterialView : UIVisualEffectView {
@public
	BOOL glass;
}
@end

@implementation BtrcUIKitMaterialView
- (UIView*)hitTest:(CGPoint)point withEvent:(UIEvent*)event {
	(void)point;
	(void)event;
	return nil;
}
@end

static UIBlurEffectStyle btrcUIKitMaterialStyle(int kind) {
	switch (kind) {
	case 0: return UIBlurEffectStyleSystemMaterial;
	case 1: return UIBlurEffectStyleSystemThinMaterial;
	case 2: return UIBlurEffectStyleSystemChromeMaterial;
	default: return UIBlurEffectStyleSystemThickMaterial;
	}
}

/* UIKit has its materials in every scene a program can open. */
const char* btrcShimMaterialLimitation(void) { return NULL; }

BtrcShimControl* btrcShimMaterialCreate(unsigned int id, int kind) {
	if (kind < 0 || kind > 4) { return NULL; }
	__block BtrcShimControl* made = NULL;
	btrcUIKitOnMain(^{
		UIVisualEffect* effect = nil;
		BOOL glass = NO;
#if BTRC_UIKIT_HAS_GLASS
		if (kind >= 2) {
			if (@available(iOS 26.0, *)) {
				effect = [UIGlassEffect effectWithStyle:UIGlassEffectStyleRegular];
				glass = effect != nil;
			}
		}
#endif
		if (effect == nil) { effect = [UIBlurEffect effectWithStyle:btrcUIKitMaterialStyle(kind)]; }
		BtrcUIKitMaterialView* view = [[BtrcUIKitMaterialView alloc] initWithEffect:effect];
		if (view == nil) { return; }
		view->glass = glass;
		view.userInteractionEnabled = NO;
		made = btrcUIKitControlAdopt(BTRC_UIKIT_MATERIAL, id, view);
		btrcUIKitControl(made)->slot.userInteractionEnabled = NO;
		[view release];
	});
	return made;
}

static BtrcUIKitMaterialView* btrcUIKitMaterial(BtrcShimControl* handle) { return (BtrcUIKitMaterialView*)btrcUIKitControl(handle)->view; }

bool btrcShimMaterialIsGlass(BtrcShimControl* handle) {
	BtrcUIKitMaterialView* view = btrcUIKitMaterial(handle);
	__block bool glass = false;
	btrcUIKitOnMain(^{ glass = view->glass; });
	return glass;
}

bool btrcShimMaterialSetTint(BtrcShimControl* handle, double red, double green, double blue, double alpha) {
	BtrcUIKitMaterialView* view = btrcUIKitMaterial(handle);
	__block bool tinted = false;
	btrcUIKitOnMain(^{
		if (!view->glass) { return; }
#if BTRC_UIKIT_HAS_GLASS
		if (@available(iOS 26.0, *)) {
			/* A view copies its effect: a new tint is a new effect. */
			UIGlassEffect* effect = [UIGlassEffect effectWithStyle:UIGlassEffectStyleRegular];
			effect.tintColor = alpha <= 0.0 ? nil : [UIColor colorWithRed:(CGFloat)red green:(CGFloat)green blue:(CGFloat)blue alpha:(CGFloat)alpha];
			view.effect = effect;
			tinted = true;
		}
#else
		(void)red;
		(void)green;
		(void)blue;
		(void)alpha;
#endif
	});
	return tinted;
}

void btrcShimMaterialSetCornerRadius(BtrcShimControl* handle, double radius) {
	BtrcUIKitMaterialView* view = btrcUIKitMaterial(handle);
	CGFloat value = radius > 0.0 ? (CGFloat)radius : 0.0;
	btrcUIKitOnMain(^{
#if BTRC_UIKIT_HAS_GLASS
		if (@available(iOS 26.0, *)) {
			view.cornerConfiguration = [UICornerConfiguration configurationWithUniformRadius:[UICornerRadius fixedRadius:value]];
			return;
		}
#endif
		view.layer.cornerRadius = value;
		view.layer.masksToBounds = value > 0.0;
	});
}
