#ifndef BTRC_BLUETOOTH_RADIO_H
#define BTRC_BLUETOOTH_RADIO_H
/* text returns malloc-owned UTF-8. Property names belong to BluetoothAdapter. */
long long btrcBluetoothRadioOpen(const char *name);
void btrcBluetoothRadioClose(long long radio);
int btrcBluetoothRadioAvailable(void);
char *btrcBluetoothRadioText(long long radio, const char *property);
int btrcBluetoothRadioFlag(long long radio, const char *property);
int btrcBluetoothRadioSetText(long long radio, const char *property, const char *value);
int btrcBluetoothRadioSetFlag(long long radio, const char *property, int value);
int btrcBluetoothRadioDeviceFlag(long long radio, const char *address, const char *property);
int btrcBluetoothRadioForget(long long radio, const char *address);
#endif
