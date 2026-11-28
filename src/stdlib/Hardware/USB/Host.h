#ifndef BTRC_STDLIB_USB_HOST_H
#define BTRC_STDLIB_USB_HOST_H

/* A nonnegative handle belongs to its USBHostDevice until close. Find
 * returns a malloc-owned UTF-8 location, or NULL when the device is absent. */
int btrcUSBHostAvailable(void);
char *btrcUSBHostFind(int vendor, int product);
long long btrcUSBHostOpen(const char *location);
void btrcUSBHostClose(long long handle);
int btrcUSBHostClaim(long long handle, int number);
int btrcUSBHostUnclaim(long long handle, int number);
int btrcUSBHostControl(long long handle, int type, int request, int value, int index, unsigned char *data, int length, int timeout);
int btrcUSBHostTransfer(long long handle, int endpoint, unsigned char *data, int length, int timeout);

#endif
