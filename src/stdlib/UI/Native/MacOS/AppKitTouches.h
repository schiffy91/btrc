#pragma once
#import <AppKit/AppKit.h>

/* One view's trackpad touches as plain values. AppKit names a touch by an
 * opaque identity object; the tracker gives each touch a number when it
 * begins and forgets it once the touch ends, so numbers are stable for a
 * touch's life and never reused. Main thread only. */
@interface BTRCTouchTracker : NSObject
+ (instancetype)tracker;
/* Let `view` receive indirect (trackpad) touches. Resting touches stay off. */
- (void)attachToView:(NSView *)view;
/* Snapshot the indirect or direct touches of `event` that target `view`;
 * falls back to window-wide indirect trackpad touches when the pointer sits
 * over a descendant subview. Returns how many were taken (at most 16). */
- (long)captureEvent:(NSEvent *)event inView:(NSView *)view;
- (double)timestamp;
- (long long)identityAt:(long)index;
/* An AppTouchPhase: 0 began, 1 moved, 2 stationary, 3 ended, 4 cancelled. */
- (long)phaseAt:(long)index;
/* True when the contact is a direct screen/TouchBar touch, false for trackpad. */
- (bool)isDirectAt:(long)index;
/* Normalized position with the origin at the trackpad's top-left. */
- (double)normalizedXAt:(long)index;
- (double)normalizedYAt:(long)index;
/* The trackpad's size in points, from the last capture. */
- (double)surfaceWidth;
- (double)surfaceHeight;
/* Forget every touch, as when the stream is cancelled. */
- (void)forget;
@end
