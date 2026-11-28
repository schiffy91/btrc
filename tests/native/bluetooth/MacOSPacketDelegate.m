/* Exercise the delegate/run-loop boundary without publishing an SDP record
 * or requiring permission to access a Bluetooth radio. */
#import "../../../src/stdlib/Hardware/Bluetooth/Apple/RunLoop.m"
#import "../../../src/stdlib/Hardware/Bluetooth/MacOS/Classic.m"
#include <assert.h>
#include <poll.h>

int main(void) {
    @autoreleasepool {
        __block int descriptor = -1;
        btrcBluetoothOnRunLoop(^{
            BTRCClassicEndpoint *entry = endpoint(0);
            descriptor = entry.fd;
            unsigned char first[] = {1, 2};
            unsigned char last = 3;
            [entry l2capChannelData:nil data:first length:sizeof(first)];
            [entry l2capChannelData:nil data:&last length:1];
        });
        assert(descriptor >= 0);
        struct pollfd pending = {.fd = descriptor, .events = POLLIN};
        assert(poll(&pending, 1, 100) == 1);
        unsigned char data[8];
        assert(read(descriptor, data, sizeof(data)) == 2 && data[0] == 1 && data[1] == 2);
        assert(read(descriptor, data, sizeof(data)) == 1 && data[0] == 3);
        assert(btrcMacClassicClose(descriptor));
        assert(!btrcMacClassicClose(descriptor));
        assert(fcntl(descriptor, F_GETFD) < 0 && errno == EBADF);
    }
    return 0;
}
