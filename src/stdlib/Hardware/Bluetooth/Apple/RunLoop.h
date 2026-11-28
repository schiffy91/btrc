#ifndef BTRC_BLUETOOTH_APPLE_RUN_LOOP_H
#define BTRC_BLUETOOTH_APPLE_RUN_LOOP_H
#import <Foundation/Foundation.h>

#if __has_feature(objc_arc)
#define BTRC_BT_AUTORELEASE(x) (x)
#define BTRC_BT_DROP(x) ((void)(x))
#else
#define BTRC_BT_AUTORELEASE(x) [(x) autorelease]
#define BTRC_BT_DROP(x) [(x) release]
#endif
void btrcBluetoothOnRunLoop(void (^work)(void));
#endif
