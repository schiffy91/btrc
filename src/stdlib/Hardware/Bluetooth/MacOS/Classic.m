#import <Foundation/Foundation.h>
#import <IOBluetooth/IOBluetooth.h>
#include <errno.h>
#include <fcntl.h>
#include <stdatomic.h>
#include <sys/socket.h>
#include <unistd.h>
#include "Classic.h"

#if __has_feature(objc_arc)
#define AUTORELEASE(x) (x)
#define DROP(x) ((void)(x))
#else
#define AUTORELEASE(x) [(x) autorelease]
#define DROP(x) [(x) release]
#endif

/* IOBluetooth delivers delegate messages on a run loop. The app-facing socket
 * preserves each incoming SDU as one datagram and is readable by PollSet. */
@class BTRCClassicEndpoint;
static NSMutableDictionary<NSNumber *, BTRCClassicEndpoint *> *endpoints;
static CFRunLoopRef events;
static atomic_bool started;

@interface BTRCClassicThread : NSObject
+ (void)run:(dispatch_semaphore_t)ready;
@end

@implementation BTRCClassicThread
+ (void)run:(dispatch_semaphore_t)ready {
    @autoreleasepool {
        events = CFRunLoopGetCurrent();
        [[NSRunLoop currentRunLoop] addPort:[NSPort port] forMode:NSDefaultRunLoopMode];
        endpoints = [[NSMutableDictionary alloc] init];
        dispatch_semaphore_signal(ready);
    }
    for (;;) @autoreleasepool {
        [[NSRunLoop currentRunLoop] runMode:NSDefaultRunLoopMode beforeDate:[NSDate distantFuture]];
    }
}
@end

static void onRadio(void (^work)(void)) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        dispatch_semaphore_t ready = dispatch_semaphore_create(0);
        [NSThread detachNewThreadSelector:@selector(run:) toTarget:[BTRCClassicThread class] withObject:ready];
        dispatch_semaphore_wait(ready, DISPATCH_TIME_FOREVER);
        atomic_store(&started, true);
        DROP(ready);
    });
    if (events == CFRunLoopGetCurrent()) { work(); return; }
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    CFRunLoopPerformBlock(events, kCFRunLoopDefaultMode, ^{
        @autoreleasepool { work(); }
        dispatch_semaphore_signal(done);
    });
    CFRunLoopWakeUp(events);
    dispatch_semaphore_wait(done, DISPATCH_TIME_FOREVER);
    DROP(done);
}

@interface BTRCClassicEndpoint : NSObject <IOBluetoothL2CAPChannelDelegate>
@property(nonatomic) int fd, writer, psm, security, error, queued;
@property(nonatomic, strong) IOBluetoothL2CAPChannel *channel;
@property(nonatomic, strong) IOBluetoothUserNotification *notice;
@property(nonatomic, strong) IOBluetoothSDPServiceRecord *record;
@property(nonatomic, strong) NSMutableArray<NSNumber *> *pending;
@property(nonatomic, strong) dispatch_semaphore_t opened, room;
@property(nonatomic, strong) dispatch_queue_t writes;
- (void)close;
@end

static BTRCClassicEndpoint *endpoint(int psm) {
    int pair[2];
    if (socketpair(AF_UNIX, SOCK_DGRAM, 0, pair) < 0) return nil;
    int size = 256 * 1024;
    for (int n = 0; n < 2; ++n) {
        if (fcntl(pair[n], F_SETFL, O_NONBLOCK) < 0 || fcntl(pair[n], F_SETFD, FD_CLOEXEC) < 0) {
            close(pair[0]); close(pair[1]); return nil;
        }
        setsockopt(pair[n], SOL_SOCKET, SO_SNDBUF, &size, sizeof(size));
        setsockopt(pair[n], SOL_SOCKET, SO_RCVBUF, &size, sizeof(size));
    }
    BTRCClassicEndpoint *entry = AUTORELEASE([[BTRCClassicEndpoint alloc] init]);
    entry.fd = pair[0];
    entry.writer = pair[1];
    entry.security = 1;
    entry.psm = psm;
    entry.pending = [NSMutableArray array];
    dispatch_semaphore_t opened = dispatch_semaphore_create(0), room = dispatch_semaphore_create(0);
    dispatch_queue_t writes = dispatch_queue_create("dev.btrc.bluetooth.l2cap.write", DISPATCH_QUEUE_SERIAL);
    entry.opened = opened; entry.room = room; entry.writes = writes;
    DROP(opened); DROP(room); DROP(writes);
    endpoints[@(entry.fd)] = entry;
    return entry;
}

static BOOL secureLink(IOBluetoothL2CAPChannel *channel, int level) {
    if (level == 1) return YES;
    /* Values 1 (E0) and 2 (AES-CCM) are the HCI encrypted modes. The
     * controller does not expose a Classic link key's MITM property here. */
    BluetoothHCIEncryptionMode mode = [channel.device getEncryptionMode];
    return level == 2 && (mode == 1 || mode == 2);
}

@implementation BTRCClassicEndpoint
- (void)close {
    if (_fd < 0) return;
    [_notice unregister];
    [_record removeServiceRecord];
    [_channel setDelegate:nil];
    [_channel closeChannel];
    for (NSNumber *fd in _pending) [endpoints[fd] close];
    int fd = _fd;
    _fd = -1;
    close(fd);
    close(_writer);
    _writer = -1;
    dispatch_semaphore_signal(_opened);
    dispatch_semaphore_signal(_room);
    [endpoints removeObjectForKey:@(fd)];
}
- (void)lost:(int)error {
    _error = error;
    if (_fd >= 0) shutdown(_fd, SHUT_RDWR);
    dispatch_semaphore_signal(_opened);
    dispatch_semaphore_signal(_room);
}
- (void)l2capChannelOpenComplete:(IOBluetoothL2CAPChannel *)channel status:(IOReturn)status {
    if (status || !secureLink(channel, _security)) { [self lost:status ? ECONNREFUSED : EACCES]; return; }
    self.channel = channel;
    _error = 0;
    dispatch_semaphore_signal(_opened);
}
- (void)l2capChannelData:(IOBluetoothL2CAPChannel *)channel data:(void *)data length:(size_t)length {
    (void)channel;
    if (_writer < 0) return;
    if (length && send(_writer, data, length, 0) != (ssize_t)length) {
        [self lost:ENOBUFS];
        [_channel closeChannel];
    }
}
- (void)l2capChannelClosed:(IOBluetoothL2CAPChannel *)channel {
    (void)channel;
    [self lost:ECONNRESET];
}
- (void)incoming:(IOBluetoothUserNotification *)notice channel:(IOBluetoothL2CAPChannel *)channel {
    (void)notice;
    if (_fd < 0 || _pending.count >= 4 || !secureLink(channel, _security)) { [channel closeChannel]; return; }
    BTRCClassicEndpoint *child = endpoint(0);
    if (!child) { [channel closeChannel]; return; }
    child.channel = channel;
    if ([channel setDelegate:child] != kIOReturnSuccess) { [child close]; return; }
    char signal = 1;
    if (send(_writer, &signal, 1, 0) != 1) { [child close]; return; }
    [_pending addObject:@(child.fd)];
}
#if !__has_feature(objc_arc)
- (void)dealloc {
    [_channel release]; [_notice release]; [_record release]; [_pending release];
    [_opened release]; [_room release]; [_writes release];
    [super dealloc];
}
#endif
@end

int btrcMacClassicAvailable(void) {
    @autoreleasepool { return [IOBluetoothHostController defaultController] != nil; }
}

int btrcMacClassicBound(unsigned char *local, int psm, int *error) {
    __block int fd = -1;
    onRadio(^{
        IOBluetoothHostController *controller = [IOBluetoothHostController defaultController];
        if (!controller) { *error = ENODEV; return; }
        BluetoothDeviceAddress addr;
        for (int n = 0; n < 6; ++n) addr.data[n] = local[5 - n];
        if (memcmp(local, (unsigned char[6]){0}, 6)) {
            BluetoothDeviceAddress own;
            if (IOBluetoothNSStringToDeviceAddress(controller.addressAsString, &own) || memcmp(&own, &addr, sizeof(addr))) {
                *error = EADDRNOTAVAIL; return;
            }
        }
        BTRCClassicEndpoint *entry = endpoint(psm);
        if (!entry) { *error = errno; return; }
        fd = entry.fd;
    });
    return fd;
}

int btrcMacClassicListen(int fd) {
    __block BOOL ok = NO;
    onRadio(^{
        BTRCClassicEndpoint *entry = endpoints[@(fd)];
        if (!entry) return;
        uuid_t bytes;
        [[NSUUID UUID] getUUIDBytes:bytes];
        NSDictionary *record = @{
            @"0001 - ServiceClassIDList": @[[IOBluetoothSDPUUID uuidWithBytes:bytes length:16]],
            @"0004 - ProtocolDescriptorList": @[@[[IOBluetoothSDPUUID uuid16:0x0100], [NSNumber numberWithUnsignedShort:entry.psm]]]
        };
        entry.notice = [IOBluetoothL2CAPChannel registerForChannelOpenNotifications:entry selector:@selector(incoming:channel:)
            withPSM:entry.psm direction:kIOBluetoothUserNotificationChannelDirectionIncoming];
        if (!entry.notice) return;
        entry.record = [IOBluetoothSDPServiceRecord publishedServiceRecordWithDictionary:record];
        BluetoothL2CAPPSM assigned = 0;
        ok = entry.record && [entry.record getL2CAPPSM:&assigned] == kIOReturnSuccess && assigned == entry.psm;
    });
    return ok;
}

int btrcMacClassicAccept(int fd, unsigned char *remote) {
    __block int accepted = -1;
    onRadio(^{
        BTRCClassicEndpoint *entry = endpoints[@(fd)];
        if (!entry || entry.error) { accepted = -2; return; }
        NSNumber *number = entry.pending.firstObject;
        if (!number) return;
        BTRCClassicEndpoint *child = endpoints[number];
        char byte;
        if (recv(fd, &byte, 1, 0) != 1) { accepted = -2; return; }
        [entry.pending removeObjectAtIndex:0];
        const BluetoothDeviceAddress *address = [child.channel.device getAddress];
        if (!address || child.error || !secureLink(child.channel, entry.security)) { [child close]; return; }
        for (int n = 0; n < 6; ++n) remote[n] = address->data[5 - n];
        accepted = number.intValue;
    });
    return accepted;
}

int btrcMacClassicConnect(int fd, unsigned char *remote, int psm, int timeout, int *error) {
    __block dispatch_semaphore_t opened = NULL;
    onRadio(^{
        BTRCClassicEndpoint *entry = endpoints[@(fd)];
        if (!entry) { *error = EBADF; return; }
        BluetoothDeviceAddress address;
        for (int i = 0; i < 6; ++i) address.data[i] = remote[5 - i];
        IOBluetoothDevice *device = [IOBluetoothDevice deviceWithAddress:&address];
        IOBluetoothL2CAPChannel *channel = nil;
        entry.error = EINPROGRESS;
        if (!device || [device openL2CAPChannelAsync:&channel withPSM:psm delegate:entry] != kIOReturnSuccess) {
            *error = ECONNREFUSED; return;
        }
        entry.channel = channel;
        opened = entry.opened;
    });
    if (!opened) return -1;
    dispatch_time_t end = dispatch_time(DISPATCH_TIME_NOW, (int64_t)MAX(0, MIN(timeout, 86400000)) * NSEC_PER_MSEC);
    if (dispatch_semaphore_wait(opened, end)) { *error = ETIMEDOUT; return -1; }
    onRadio(^{ BTRCClassicEndpoint *entry = endpoints[@(fd)]; *error = entry ? entry.error : EBADF; });
    return *error ? -1 : 0;
}

int btrcMacClassicSecure(int fd, int level, int *error) {
    if (level != 1 && level != 2) { *error = ENOTSUP; return 0; }
    __block BOOL ok = NO;
    onRadio(^{ BTRCClassicEndpoint *entry = endpoints[@(fd)]; if (entry) { entry.security = level; ok = YES; } });
    if (!ok) *error = EBADF;
    return ok;
}

int btrcMacClassicUnsent(int fd) {
    if (!atomic_load(&started)) return 0;
    __block int bytes = 0;
    onRadio(^{ bytes = endpoints[@(fd)].queued; });
    return bytes;
}

int btrcMacClassicWrite(int fd, const unsigned char *data, int length) {
    if (!atomic_load(&started)) return -3;
    __block int result = -3;
    onRadio(^{
        BTRCClassicEndpoint *entry = endpoints[@(fd)];
        if (!entry) return;
        IOBluetoothL2CAPChannel *channel = entry.channel;
        if (entry.error || !channel || length < 0 || length > channel.outgoingMTU) { result = -1; return; }
        if (entry.queued >= 8192) { result = 0; return; }
        NSData *packet = [NSData dataWithBytes:data length:length];
        entry.queued += length;
        dispatch_async(entry.writes, ^{
            @autoreleasepool {
                IOReturn status = [channel writeSync:(void *)packet.bytes length:(UInt16)packet.length];
                onRadio(^{
                    entry.queued -= length;
                    if (status) [entry lost:EIO];
                    dispatch_semaphore_signal(entry.room);
                });
            }
        });
        result = 1;
    });
    return result;
}

int btrcMacClassicWriteReady(int fd, int timeout) {
    if (!atomic_load(&started)) return -3;
    dispatch_time_t end = dispatch_time(DISPATCH_TIME_NOW, (int64_t)MAX(timeout, 0) * NSEC_PER_MSEC);
    for (;;) {
        __block int ready = -3;
        __block dispatch_semaphore_t room = NULL;
        onRadio(^{
            BTRCClassicEndpoint *entry = endpoints[@(fd)];
            if (!entry) return;
            ready = entry.error || entry.queued < 8192;
            room = entry.room;
        });
        if (ready != 0) return ready;
        if (dispatch_semaphore_wait(room, end)) return 0;
    }
}

int btrcMacClassicClose(int fd) {
    if (!atomic_load(&started)) return 0;
    __block BOOL owned = NO;
    onRadio(^{ BTRCClassicEndpoint *entry = endpoints[@(fd)]; if (entry) { owned = YES; [entry close]; } });
    return owned;
}
