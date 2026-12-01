#import "RunLoop.h"

/* Clang 21 arm64 UBSan traps inside Apple's inline dispatch_once macro; call
 * libdispatch's exported dispatch_once directly. */
#undef dispatch_once

static CFRunLoopRef events;


@interface BTRCBluetoothThread : NSObject
+ (void)run:(dispatch_semaphore_t)ready;
@end

@implementation BTRCBluetoothThread
+ (void)run:(dispatch_semaphore_t)ready {
    @autoreleasepool {
        events = CFRunLoopGetCurrent();
        [[NSRunLoop currentRunLoop] addPort:[NSPort port] forMode:NSDefaultRunLoopMode];
        dispatch_semaphore_signal(ready);
    }
    for (;;) @autoreleasepool {
        [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate distantFuture]];
    }
}
@end

void btrcBluetoothOnRunLoop(void (^work)(void)) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        dispatch_semaphore_t ready = dispatch_semaphore_create(0);
        [NSThread detachNewThreadSelector:@selector(run:) toTarget:[BTRCBluetoothThread class] withObject:ready];
        dispatch_semaphore_wait(ready, DISPATCH_TIME_FOREVER);
        BTRC_BT_DROP(ready);
    });
    if (events == CFRunLoopGetCurrent()) { work(); return; }
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    CFRunLoopPerformBlock(events, kCFRunLoopDefaultMode, ^{
        @autoreleasepool { work(); }
        dispatch_semaphore_signal(done);
    });
    CFRunLoopWakeUp(events);
    dispatch_semaphore_wait(done, DISPATCH_TIME_FOREVER);
    BTRC_BT_DROP(done);
}
