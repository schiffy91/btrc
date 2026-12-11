#import <Foundation/Foundation.h>
/* Reads this app's own views: which system materials its windows hold,
 * which are Liquid Glass, how they stack against the view holding the GPU
 * frame's CAMetalLayer, and whether that layer is opaque. Changes nothing.
 * Any thread: it reads on the main thread. */
@interface MaterialProbe : NSObject
+ (int)materialViews;
+ (int)glassViews;
+ (int)visibleMaterials;
+ (int)materialsBelowMetal;
+ (int)transparentMetalLayers;
+ (void)describe;
@end
