#ifndef BTRC_BLUETOOTH_LE_H
#define BTRC_BLUETOOTH_LE_H
int btrcLEAvailable(void);
long long btrcLEConnect(const char *peer, int psm, int encryption, int timeout);
long long btrcLEListen(int encryption, int timeout, int *assigned);
long long btrcLEAccept(long long listener, int timeout);
char *btrcLEPeer(long long channel);
int btrcLERead(long long channel, unsigned char *data, int capacity, int timeout);
int btrcLEWrite(long long channel, unsigned char *data, int length, int timeout);
void btrcLEClose(long long handle);
#endif
