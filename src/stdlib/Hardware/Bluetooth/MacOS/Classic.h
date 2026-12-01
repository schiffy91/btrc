#ifndef BTRC_BLUETOOTH_MAC_CLASSIC_H
#define BTRC_BLUETOOTH_MAC_CLASSIC_H
int btrcMacClassicAvailable(void);
int btrcMacClassicBound(unsigned char *local, int psm, int *error);
int btrcMacClassicListen(int fd);
int btrcMacClassicAccept(int fd, unsigned char *remote);
int btrcMacClassicConnect(int fd, unsigned char *remote, int psm, int timeout, int *error);
int btrcMacClassicSecure(int fd, int level, int *error);
int btrcMacClassicError(int fd);
int btrcMacClassicUnsent(int fd);
/* Return -3 for a plain descriptor passed to L2CAPChannel.adopt. */
int btrcMacClassicWrite(int fd, const unsigned char *data, int length);
int btrcMacClassicWriteReady(int fd, int timeout);
int btrcMacClassicClose(int fd);
#endif
