#import <Foundation/Foundation.h>
#import <IOSurface/IOSurfaceObjC.h>

/* Export the service on the app's existing extension XPC connection, or
 * forward this method to it synchronously from an exported object. The
 * endpoint is the address returned by ISharedFrameView.listen().
 *
 * The reply is the signal in both directions. YES means the frame was taken:
 * a view with a frame handler has queued its announcement by then. NO from
 * such a view also means it already holds two frames nobody has presented;
 * send the same frame again after a short wait. */
@protocol BTRCSharedFrameDelivery <NSObject>
- (void)deliverFrame:(IOSurface *)surface toEndpoint:(NSString *)address reply:(void (^)(BOOL accepted))reply;
@end

@interface BTRCSharedFrameService : NSObject <BTRCSharedFrameDelivery>
@end
