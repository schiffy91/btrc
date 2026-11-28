#import <Foundation/Foundation.h>
#import <TargetConditionals.h>
#import <CoreBluetooth/CoreBluetooth.h>
#if TARGET_OS_OSX
#import <IOBluetooth/IOBluetooth.h>
#endif
#include "../Radio.h"
#include <stdint.h>
#include <string.h>

#if !TARGET_OS_OSX
@interface BTRCRadioState : NSObject <CBCentralManagerDelegate>
@property(nonatomic, strong) CBCentralManager *manager;
@property(nonatomic, strong) dispatch_semaphore_t initialized;
@end

@implementation BTRCRadioState
- (void)centralManagerDidUpdateState:(CBCentralManager *)central {
    if (central.state != CBManagerStateUnknown && central.state != CBManagerStateResetting)
        dispatch_semaphore_signal(_initialized);
}
#if !__has_feature(objc_arc)
- (void)dealloc {
    [_manager release];
    [_initialized release];
    [super dealloc];
}
#endif
@end
#endif

int btrcBluetoothRadioAvailable(void) {
    /* Touching Bluetooth in a process without a purpose string terminates it,
     * on macOS as on iOS, so a bare command-line program has no radio. */
    if ([[NSBundle mainBundle] objectForInfoDictionaryKey:@"NSBluetoothAlwaysUsageDescription"] == nil) return 0;
#if TARGET_OS_OSX
    @autoreleasepool { return [IOBluetoothHostController defaultController] != nil; }
#else
    return 1;
#endif
}

long long btrcBluetoothRadioOpen(const char *name) {
    if (strcmp(name, "default") && strcmp(name, "hci0")) return -1;
    @autoreleasepool {
#if TARGET_OS_OSX
        IOBluetoothHostController *controller = [IOBluetoothHostController defaultController];
        if (!controller) return -1;
        return (long long)(intptr_t)CFRetain((__bridge CFTypeRef)controller);
#else
        if (!btrcBluetoothRadioAvailable()) return -1;
        BTRCRadioState *state = [[BTRCRadioState alloc] init];
        dispatch_semaphore_t started = dispatch_semaphore_create(0);
        state.initialized = started;
        dispatch_queue_t queue = dispatch_queue_create("dev.btrc.bluetooth.state", DISPATCH_QUEUE_SERIAL);
        CBCentralManager *manager = [[CBCentralManager alloc] initWithDelegate:state queue:queue
            options:@{CBCentralManagerOptionShowPowerAlertKey: @NO}];
        state.manager = manager;
        dispatch_semaphore_wait(started, dispatch_time(DISPATCH_TIME_NOW, 5LL * NSEC_PER_SEC));
        BOOL available = manager.state == CBManagerStatePoweredOn || manager.state == CBManagerStatePoweredOff;
        CFTypeRef owned = available ? CFRetain((__bridge CFTypeRef)state) : NULL;
#if !__has_feature(objc_arc)
        [manager release];
        [state release];
        dispatch_release(started);
        dispatch_release(queue);
#endif
        return owned ? (long long)(intptr_t)owned : -1;
#endif
    }
}

void btrcBluetoothRadioClose(long long radio) {
    @autoreleasepool {
#if !TARGET_OS_OSX
        BTRCRadioState *state = (__bridge BTRCRadioState *)(void *)(intptr_t)radio;
        state.manager.delegate = nil;
#endif
        CFRelease((CFTypeRef)(intptr_t)radio);
    }
}

char *btrcBluetoothRadioText(long long radio, const char *property) {
    @autoreleasepool {
#if TARGET_OS_OSX
        IOBluetoothHostController *controller = (__bridge IOBluetoothHostController *)(void *)(intptr_t)radio;
        NSString *text = nil;
        if (!strcmp(property, "Alias")) text = controller.nameAsString;
        if (!strcmp(property, "Address")) text = [controller.addressAsString stringByReplacingOccurrencesOfString:@"-" withString:@":"];
        return text ? strdup(text.UTF8String) : NULL;
#else
        (void)radio;
        return !strcmp(property, "Address") ? strdup("00:00:00:00:00:00") : NULL;
#endif
    }
}

int btrcBluetoothRadioFlag(long long radio, const char *property) {
    if (strcmp(property, "Powered")) return 0;
#if TARGET_OS_OSX
    IOBluetoothHostController *controller = (__bridge IOBluetoothHostController *)(void *)(intptr_t)radio;
    return controller.powerState == kBluetoothHCIPowerStateON;
#else
    BTRCRadioState *state = (__bridge BTRCRadioState *)(void *)(intptr_t)radio;
    return state.manager.state == CBManagerStatePoweredOn;
#endif
}

int btrcBluetoothRadioDeviceFlag(long long radio, const char *address, const char *property) {
    (void)radio;
#if TARGET_OS_OSX
    @autoreleasepool {
        IOBluetoothDevice *device = [IOBluetoothDevice deviceWithAddressString:[NSString stringWithUTF8String:address]];
        if (!strcmp(property, "Bonded")) return device.isPaired;
        if (!strcmp(property, "Connected")) return device.isConnected;
    }
#else
    (void)address;
    (void)property;
#endif
    return 0;
}

/* Apple reserves global radio settings and the pairing database for the OS. */
int btrcBluetoothRadioSetText(long long radio, const char *property, const char *value) {
    (void)radio; (void)property; (void)value; return 0;
}
int btrcBluetoothRadioSetFlag(long long radio, const char *property, int value) {
    (void)radio; (void)property; (void)value; return 0;
}
int btrcBluetoothRadioForget(long long radio, const char *address) { (void)radio; (void)address; return 0; }
