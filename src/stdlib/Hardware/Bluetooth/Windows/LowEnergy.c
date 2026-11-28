#include "../LE.h"
#include <stddef.h>

/* Windows.Devices.Bluetooth exposes GATT and RFCOMM service APIs, with no
 * arbitrary LE L2CAP CoC open/listen entry point. */
int btrcLEAvailable(void) { return 0; }
long long btrcLEConnect(const char *peer, int psm, int encryption, int timeout) {
    (void)peer; (void)psm; (void)encryption; (void)timeout; return -1;
}
long long btrcLEListen(int encryption, int timeout, int *assigned) { (void)encryption; (void)timeout; (void)assigned; return -1; }
long long btrcLEAccept(long long listener, int timeout) { (void)listener; (void)timeout; return -1; }
char *btrcLEPeer(long long channel) { (void)channel; return NULL; }
int btrcLERead(long long channel, unsigned char *data, int capacity, int timeout) {
    (void)channel; (void)data; (void)capacity; (void)timeout; return -2;
}
int btrcLEWrite(long long channel, unsigned char *data, int length, int timeout) {
    (void)channel; (void)data; (void)length; (void)timeout; return -2;
}
void btrcLEClose(long long handle) { (void)handle; }
