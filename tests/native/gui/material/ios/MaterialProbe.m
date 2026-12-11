#import "MaterialProbe.h"
#import <QuartzCore/QuartzCore.h>
#import <UIKit/UIKit.h>

static void onMain(void (^work)(void)) {
	if ([NSThread isMainThread]) {
		work();
	} else {
		dispatch_sync(dispatch_get_main_queue(), work);
	}
}

static NSArray<UIWindow*>* windows(void) {
	NSMutableArray<UIWindow*>* found = [NSMutableArray array];
	for (UIScene* scene in UIApplication.sharedApplication.connectedScenes) {
		if ([scene isKindOfClass:[UIWindowScene class]]) { [found addObjectsFromArray:((UIWindowScene*)scene).windows]; }
	}
	return found;
}

/* The Metal layer of the view presenting the frame: its own or a sublayer. */
static CAMetalLayer* metalOf(UIView* view) {
	if ([view.layer isKindOfClass:[CAMetalLayer class]]) { return (CAMetalLayer*)view.layer; }
	for (CALayer* layer in view.layer.sublayers) {
		if ([layer isKindOfClass:[CAMetalLayer class]]) { return (CAMetalLayer*)layer; }
	}
	return nil;
}

static void collect(UIView* view, NSMutableArray<UIView*>* materials, NSMutableArray<UIView*>* metal) {
	if ([view isKindOfClass:NSClassFromString(@"BtrcUIKitMaterialView")]) { [materials addObject:view]; }
	if (metalOf(view) != nil) { [metal addObject:view]; }
	for (UIView* child in view.subviews) { collect(child, materials, metal); }
}

static void walk(void (^visit)(NSArray<UIView*>* materials, NSArray<UIView*>* metal)) {
	onMain(^{
		NSMutableArray<UIView*>* materials = [NSMutableArray array];
		NSMutableArray<UIView*>* metal = [NSMutableArray array];
		for (UIWindow* window in windows()) { collect(window, materials, metal); }
		visit(materials, metal);
	});
}

static BOOL shown(UIView* view) {
	if (view.window == nil) { return NO; }
	for (UIView* at = view; at != nil; at = at.superview) {
		if (at.hidden || at.alpha <= 0.0) { return NO; }
	}
	return YES;
}

static BOOL glass(UIView* view) {
	Class type = NSClassFromString(@"UIGlassEffect");
	return type != Nil && [((UIVisualEffectView*)view).effect isKindOfClass:type];
}

@implementation MaterialProbe

+ (int)materialViews {
	__block int count = 0;
	walk(^(NSArray<UIView*>* materials, NSArray<UIView*>* metal) {
		(void)metal;
		count = (int)materials.count;
	});
	return count;
}

+ (int)glassViews {
	__block int count = 0;
	walk(^(NSArray<UIView*>* materials, NSArray<UIView*>* metal) {
		(void)metal;
		for (UIView* view in materials) { count += glass(view) ? 1 : 0; }
	});
	return count;
}

+ (int)visibleMaterials {
	__block int count = 0;
	walk(^(NSArray<UIView*>* materials, NSArray<UIView*>* metal) {
		(void)metal;
		for (UIView* view in materials) { count += shown(view) ? 1 : 0; }
	});
	return count;
}

/* Materials whose branch comes before the Metal view's among the children
 * of the view holding both: UIKit draws them first, beneath it. */
+ (int)materialsBelowMetal {
	__block int count = 0;
	walk(^(NSArray<UIView*>* materials, NSArray<UIView*>* metal) {
		if (metal.count != 1) { return; }
		UIView* surface = metal[0];
		UIView* parent = surface.superview;
		NSUInteger at = [parent.subviews indexOfObject:surface];
		for (UIView* view in materials) {
			UIView* branch = view;
			while (branch != nil && branch.superview != parent) { branch = branch.superview; }
			if (branch != nil && [parent.subviews indexOfObject:branch] < at) { count++; }
		}
	});
	return count;
}

+ (int)transparentMetalLayers {
	__block int count = 0;
	walk(^(NSArray<UIView*>* materials, NSArray<UIView*>* metal) {
		(void)materials;
		for (UIView* view in metal) { count += metalOf(view).opaque ? 0 : 1; }
	});
	return count;
}

+ (void)describe {
	walk(^(NSArray<UIView*>* materials, NSArray<UIView*>* metal) {
		for (UIView* surface in metal) {
			UIView* parent = surface.superview;
			printf("HIERARCHY %s\n", NSStringFromClass([parent class]).UTF8String);
			for (UIView* child in parent.subviews) {
				UIView* inner = child.subviews.count == 1 ? child.subviews[0] : nil;
				NSString* effect = [inner isKindOfClass:[UIVisualEffectView class]] ? NSStringFromClass([((UIVisualEffectView*)inner).effect class]) : @"-";
				CGRect frame = child.frame;
				CAMetalLayer* layer = metalOf(child);
				printf("HIERARCHY   %s %s metal=%s opaque=%d frame=%.0f,%.0f,%.0fx%.0f effect=%s hidden=%d\n", NSStringFromClass([child class]).UTF8String, inner == nil ? "-" : NSStringFromClass([inner class]).UTF8String, layer == nil ? "no" : "yes", layer == nil ? (child.layer.opaque ? 1 : 0) : (layer.opaque ? 1 : 0), frame.origin.x, frame.origin.y, frame.size.width, frame.size.height, effect.UTF8String, child.hidden ? 1 : 0);
			}
		}
		printf("HIERARCHY materials=%d metal=%d\n", (int)materials.count, (int)metal.count);
		fflush(stdout);
	});
}

@end
