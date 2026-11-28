#import "RunLoop.h"
#import <CoreBluetooth/CoreBluetooth.h>
#include "../LE.h"
#include <stdint.h>
#include <string.h>

@class BTRCLEHost;
@interface BTRCLEPort : NSObject <NSStreamDelegate>
@property(nonatomic, strong) BTRCLEHost *host;
@property(nonatomic, strong) CBL2CAPChannel *channel;
@property(nonatomic, strong) dispatch_semaphore_t changed;
@property(nonatomic) BOOL listener, ended;
- (instancetype)initWithHost:(BTRCLEHost *)host channel:(CBL2CAPChannel *)channel;
- (void)close;
@end

@interface BTRCLEHost : NSObject <CBCentralManagerDelegate, CBPeripheralManagerDelegate, CBPeripheralDelegate>
@property(nonatomic, strong) dispatch_semaphore_t changed;
@property(nonatomic, strong) dispatch_queue_t callbacks;
@property(nonatomic, strong) CBCentralManager *central;
@property(nonatomic, strong) CBPeripheralManager *server;
@property(nonatomic, strong) CBPeripheral *peer;
@property(nonatomic, strong) NSUUID *identifier;
@property(nonatomic, strong) NSMutableArray<CBL2CAPChannel *> *incoming;
@property(nonatomic) CBL2CAPPSM psm;
@property(nonatomic) BOOL encrypted, failed, stopped, requested;
- (void)stop;
@end

@implementation BTRCLEHost
- (instancetype)init {
    if ((self = [super init])) {
        _changed = dispatch_semaphore_create(0);
        _callbacks = dispatch_queue_create("dev.btrc.bluetooth.le.events", DISPATCH_QUEUE_SERIAL);
        _incoming = [[NSMutableArray alloc] init];
    }
    return self;
}
- (void)fail {
    _failed = YES;
    dispatch_semaphore_signal(_changed);
}
- (void)stop {
    if (_stopped) return;
    _stopped = YES;
    if (_psm && _server) [_server unpublishL2CAPChannel:_psm];
    if (_peer) [_central cancelPeripheralConnection:_peer];
    _central.delegate = nil;
    _server.delegate = nil;
    _peer.delegate = nil;
    for (CBL2CAPChannel *ch in _incoming) { [ch.inputStream close]; [ch.outputStream close]; }
    [_incoming removeAllObjects];
    dispatch_semaphore_signal(_changed);
}
- (void)centralManagerDidUpdateState:(CBCentralManager *)central {
    btrcBluetoothOnRunLoop(^{
        if (self.stopped) return;
        if (central.state == CBManagerStateUnknown || central.state == CBManagerStateResetting) return;
        if (central.state != CBManagerStatePoweredOn) { [self fail]; return; }
        if (self.requested) return;
        self.requested = YES;
        self.peer = [central retrievePeripheralsWithIdentifiers:@[self.identifier]].firstObject;
        if (!self.peer) { [self fail]; return; }
        self.peer.delegate = self;
        [central connectPeripheral:self.peer options:nil];
    });
}
- (void)centralManager:(CBCentralManager *)central didConnectPeripheral:(CBPeripheral *)peer {
    (void)central;
    btrcBluetoothOnRunLoop(^{ if (!self.stopped) [peer openL2CAPChannel:self.psm]; });
}
- (void)centralManager:(CBCentralManager *)central didFailToConnectPeripheral:(CBPeripheral *)peer error:(NSError *)error {
    (void)central; (void)peer; (void)error;
    btrcBluetoothOnRunLoop(^{ [self fail]; });
}
- (void)centralManager:(CBCentralManager *)central didDisconnectPeripheral:(CBPeripheral *)peer error:(NSError *)error {
    (void)central; (void)peer; (void)error;
    btrcBluetoothOnRunLoop(^{ [self fail]; });
}
- (void)arrived:(CBL2CAPChannel *)channel error:(NSError *)error {
    btrcBluetoothOnRunLoop(^{
        if (!channel || error) { if (self.central) [self fail]; return; }
        if (self.stopped || self.incoming.count >= 4) {
            [channel.inputStream close]; [channel.outputStream close]; return;
        }
        [self.incoming addObject:channel];
        dispatch_semaphore_signal(self.changed);
    });
}
- (void)peripheral:(CBPeripheral *)peripheral didOpenL2CAPChannel:(CBL2CAPChannel *)channel error:(NSError *)error {
    (void)peripheral;
    [self arrived:channel error:error];
}
- (void)peripheralManagerDidUpdateState:(CBPeripheralManager *)server {
    btrcBluetoothOnRunLoop(^{
        if (self.stopped) return;
        if (server.state == CBManagerStateUnknown || server.state == CBManagerStateResetting) return;
        if (server.state != CBManagerStatePoweredOn) { [self fail]; return; }
        if (!self.requested) { self.requested = YES; [server publishL2CAPChannelWithEncryption:self.encrypted]; }
    });
}
- (void)peripheralManager:(CBPeripheralManager *)server didPublishL2CAPChannel:(CBL2CAPPSM)psm error:(NSError *)error {
    btrcBluetoothOnRunLoop(^{
        if (self.stopped) { if (!error) [server unpublishL2CAPChannel:psm]; return; }
        if (error) { [self fail]; return; }
        self.psm = psm;
        dispatch_semaphore_signal(self.changed);
    });
}
- (void)peripheralManager:(CBPeripheralManager *)server didOpenL2CAPChannel:(CBL2CAPChannel *)channel error:(NSError *)error {
    (void)server;
    [self arrived:channel error:error];
}
#if !__has_feature(objc_arc)
- (void)dealloc {
    [_changed release]; [_callbacks release]; [_central release]; [_server release];
    [_peer release]; [_identifier release]; [_incoming release]; [super dealloc];
}
#endif
@end

@implementation BTRCLEPort
- (instancetype)initWithHost:(BTRCLEHost *)host channel:(CBL2CAPChannel *)channel {
    if ((self = [super init])) {
        self.host = host;
        self.channel = channel;
        self.listener = channel == nil;
        _changed = dispatch_semaphore_create(0);
        if (channel) {
            channel.inputStream.delegate = self;
            channel.outputStream.delegate = self;
            NSRunLoop *loop = [NSRunLoop currentRunLoop];
            [channel.inputStream scheduleInRunLoop:loop forMode:NSDefaultRunLoopMode];
            [channel.outputStream scheduleInRunLoop:loop forMode:NSDefaultRunLoopMode];
            [channel.inputStream open]; [channel.outputStream open];
        }
    }
    return self;
}
- (void)stream:(NSStream *)stream handleEvent:(NSStreamEvent)event {
    (void)stream; (void)event;
    dispatch_semaphore_signal(_changed);
}
- (void)close {
    if (_ended) return;
    _ended = YES;
    if (_listener || _host.central) [_host stop];
    if (_channel) {
        for (NSStream *stream in @[_channel.inputStream, _channel.outputStream]) {
            stream.delegate = nil;
            [stream close];
            [stream removeFromRunLoop:[NSRunLoop currentRunLoop] forMode:NSDefaultRunLoopMode];
        }
    }
    dispatch_semaphore_signal(_changed);
}
#if !__has_feature(objc_arc)
- (void)dealloc { [_host release]; [_channel release]; [_changed release]; [super dealloc]; }
#endif
@end

static long long port(BTRCLEHost *host, CBL2CAPChannel *channel) {
    BTRCLEPort *entry = [[BTRCLEPort alloc] initWithHost:host channel:channel];
    if (!entry) return -1;
    long long handle = (long long)(intptr_t)CFRetain((__bridge CFTypeRef)entry);
    BTRC_BT_DROP(entry);
    return handle;
}

static dispatch_time_t deadline(int timeout) {
    return dispatch_time(DISPATCH_TIME_NOW, (int64_t)timeout * NSEC_PER_MSEC);
}

int btrcLEAvailable(void) {
    @autoreleasepool {
        if (![[NSBundle mainBundle] objectForInfoDictionaryKey:@"NSBluetoothAlwaysUsageDescription"]) return 0;
        return CBManager.authorization != CBManagerAuthorizationDenied && CBManager.authorization != CBManagerAuthorizationRestricted;
    }
}

static long long nextChannel(BTRCLEHost *host, dispatch_time_t until) {
    for (;;) {
        __block long long handle = -1;
        __block BOOL done = NO;
        btrcBluetoothOnRunLoop(^{
            if (host.failed || host.stopped) { done = YES; return; }
            CBL2CAPChannel *channel = host.incoming.firstObject;
            if (!channel) return;
            handle = port(host, channel);
            [host.incoming removeObjectAtIndex:0];
            done = YES;
        });
        if (done) return handle;
        if (dispatch_semaphore_wait(host.changed, until)) return -1;
    }
}

long long btrcLEConnect(const char *peer, int psm, int encryption, int timeout) {
    if (!btrcLEAvailable() || encryption) return -1;
    @autoreleasepool {
        NSUUID *identifier = [[NSUUID alloc] initWithUUIDString:[NSString stringWithUTF8String:peer]];
        if (!identifier) return -1;
        BTRCLEHost *host = [[BTRCLEHost alloc] init];
        dispatch_time_t until = deadline(timeout);
        btrcBluetoothOnRunLoop(^{
            host.identifier = identifier; host.psm = (CBL2CAPPSM)psm;
            CBCentralManager *central = [[CBCentralManager alloc] initWithDelegate:host queue:host.callbacks
                options:@{CBCentralManagerOptionShowPowerAlertKey:@NO}];
            host.central = central;
            BTRC_BT_DROP(central);
        });
        long long result = nextChannel(host, until);
        if (result < 0) btrcBluetoothOnRunLoop(^{ [host stop]; });
        BTRC_BT_DROP(identifier); BTRC_BT_DROP(host);
        return result;
    }
}

long long btrcLEListen(int encryption, int timeout, int *assigned) {
    if (!btrcLEAvailable()) return -1;
    @autoreleasepool {
        BTRCLEHost *host = [[BTRCLEHost alloc] init];
        dispatch_time_t until = deadline(timeout);
        btrcBluetoothOnRunLoop(^{
            host.encrypted = encryption != 0;
            CBPeripheralManager *server = [[CBPeripheralManager alloc] initWithDelegate:host queue:host.callbacks
                options:@{CBPeripheralManagerOptionShowPowerAlertKey:@NO}];
            host.server = server;
            BTRC_BT_DROP(server);
        });
        __block long long result = -1;
        for (;;) {
            __block BOOL done = NO;
            btrcBluetoothOnRunLoop(^{
                if (host.failed) { done = YES; return; }
                if (host.psm) { *assigned = host.psm; result = port(host, nil); done = YES; }
            });
            if (done || dispatch_semaphore_wait(host.changed, until)) break;
        }
        if (result < 0) btrcBluetoothOnRunLoop(^{ [host stop]; });
        BTRC_BT_DROP(host);
        return result;
    }
}

long long btrcLEAccept(long long handle, int timeout) {
    BTRCLEPort *listener = (__bridge BTRCLEPort *)(void *)(intptr_t)handle;
    return nextChannel(listener.host, deadline(timeout));
}

char *btrcLEPeer(long long handle) {
    BTRCLEPort *entry = (__bridge BTRCLEPort *)(void *)(intptr_t)handle;
    __block char *peer = NULL;
    btrcBluetoothOnRunLoop(^{
        NSString *name = entry.channel.peer.identifier.UUIDString;
        if (name) peer = strdup(name.UTF8String);
    });
    return peer;
}

static int transfer(long long handle, unsigned char *data, int size, int timeout, BOOL writing) {
    BTRCLEPort *entry = (__bridge BTRCLEPort *)(void *)(intptr_t)handle;
    dispatch_time_t until = deadline(timeout);
    for (;;) {
        __block int n = -1;
        btrcBluetoothOnRunLoop(^{
            NSInputStream *input = entry.channel.inputStream;
            NSOutputStream *output = entry.channel.outputStream;
            NSStreamStatus status = writing ? output.streamStatus : input.streamStatus;
            if (entry.ended || entry.host.failed || status == NSStreamStatusError) { n = -2; return; }
            if (status == NSStreamStatusAtEnd || status == NSStreamStatusClosed) { n = writing ? -2 : 0; return; }
            if (writing ? output.hasSpaceAvailable : input.hasBytesAvailable) {
                NSInteger count = writing ? [output write:data maxLength:size] : [input read:data maxLength:size];
                n = count >= 0 && count <= size ? (int)count : -2;
            }
        });
        if (n != -1) return n;
        if (dispatch_semaphore_wait(entry.changed, until)) return -1;
    }
}

int btrcLERead(long long channel, unsigned char *data, int capacity, int timeout) { return transfer(channel, data, capacity, timeout, NO); }
int btrcLEWrite(long long channel, unsigned char *data, int length, int timeout) { return transfer(channel, data, length, timeout, YES); }

void btrcLEClose(long long handle) {
    BTRCLEPort *entry = (__bridge BTRCLEPort *)(void *)(intptr_t)handle;
    btrcBluetoothOnRunLoop(^{ [entry close]; });
    CFRelease((CFTypeRef)(intptr_t)handle);
}
