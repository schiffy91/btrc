#import "../../../src/stdlib/Hardware/Bluetooth/Apple/RunLoop.m"
#import "../../../src/stdlib/Hardware/Bluetooth/Apple/LowEnergy.m"
#include <assert.h>

/* CBL2CAPChannel supplies Foundation streams to the same port code. */
@interface TestChannel : NSObject
@property(nonatomic, strong) NSInputStream *inputStream;
@property(nonatomic, strong) NSOutputStream *outputStream;
@end
@implementation TestChannel
@end

int main(void) {
    @autoreleasepool {
        BTRCLEHost *host = [[BTRCLEHost alloc] init];
        TestChannel *channel = [[TestChannel alloc] init];
        channel.inputStream = [NSInputStream inputStreamWithData:[@"abcdef" dataUsingEncoding:NSUTF8StringEncoding]];
        channel.outputStream = [NSOutputStream outputStreamToMemory];
        __block long long handle = -1;
        btrcBluetoothOnRunLoop(^{ handle = port(host, (CBL2CAPChannel *)(id)channel); });
        unsigned char buffer[8];
        assert(btrcLERead(handle, buffer, 2, 1000) == 2 && !memcmp(buffer, "ab", 2));
        assert(btrcLERead(handle, buffer, 4, 1000) == 4 && !memcmp(buffer, "cdef", 4));
        assert(btrcLERead(handle, buffer, 4, 1000) == 0);
        assert(btrcLEWrite(handle, (unsigned char *)"sent", 4, 1000) == 4);
        NSData *written = [channel.outputStream propertyForKey:NSStreamDataWrittenToMemoryStreamKey];
        assert(written.length == 4 && !memcmp(written.bytes, "sent", 4));
        btrcLEClose(handle);
        BTRC_BT_DROP(channel); BTRC_BT_DROP(host);
    }
    return 0;
}
