#pragma once
#import <AppKit/NSView.h>

/* A producer publishes one frame as one Mach message to the bootstrap service
 * named by listenToProcess: message id 1, complex, with one port descriptor
 * holding a send right made by IOSurfaceCreateMachPort. A full queue makes
 * the producer's timed send fail, which is how it learns the consumer is behind.
 *
 * While announcing, the receive right is watched by a dispatch source on the
 * main queue. Each accepted frame is held (two at most) and sends `action` to
 * `target` once; takeAnnouncement hands the count to the program. Otherwise
 * nothing watches the port and presentPending reads it directly. */
@interface BTRCSharedFrameHost : NSView
@property(nonatomic, assign, nullable) id target;
@property(nonatomic, assign, nullable) SEL action;
+ (nullable instancetype)makeView;
- (nullable NSString *)listenToProcess:(int)pid;
- (void)disconnect;
- (BOOL)presentPending;
- (void)setAnnouncing:(BOOL)announcing;
/* YES once for each frame accepted since the last call that returned NO. */
- (BOOL)takeAnnouncement;
- (int)frameWidth;
- (int)frameHeight;
@end
