#ifndef BTRC_WINDOWS_RFCOMM_H
#define BTRC_WINDOWS_RFCOMM_H
int btrcRFCOMMAvailable(void);
long long btrcRFCOMMConnect(unsigned char *peer, int port, int secure, int timeout);
long long btrcRFCOMMListen(int port, int secure, int *assigned);
long long btrcRFCOMMAccept(long long listener, unsigned char *peer, int timeout);
int btrcRFCOMMRead(long long channel, unsigned char *data, int size, int timeout);
int btrcRFCOMMWrite(long long channel, unsigned char *data, int size, int timeout);
void btrcRFCOMMClose(long long handle);
#endif
