#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <bluetoothapis.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "../Radio.h"

long long btrcBluetoothRadioOpen(const char *name) {
    unsigned long index = 0;
    if (strcmp(name, "default")) {
        if (strncmp(name, "hci", 3) || !name[3] || strspn(name + 3, "0123456789") != strlen(name + 3)) return -1;
        index = strtoul(name + 3, NULL, 10);
    }
    BLUETOOTH_FIND_RADIO_PARAMS search = {.dwSize = sizeof(search)};
    HANDLE radio = NULL;
    HBLUETOOTH_RADIO_FIND cursor = BluetoothFindFirstRadio(&search, &radio);
    if (!cursor) return -1;
    for (unsigned long n = 0; n < index; ++n) {
        CloseHandle(radio);
        if (!BluetoothFindNextRadio(cursor, &radio)) { radio = NULL; break; }
    }
    BluetoothFindRadioClose(cursor);
    return radio ? (long long)(intptr_t)radio : -1;
}

int btrcBluetoothRadioAvailable(void) {
    long long radio = btrcBluetoothRadioOpen("default");
    if (radio < 0) return 0;
    btrcBluetoothRadioClose(radio);
    return 1;
}

void btrcBluetoothRadioClose(long long radio) { CloseHandle((HANDLE)(intptr_t)radio); }

char *btrcBluetoothRadioText(long long handle, const char *property) {
    BLUETOOTH_RADIO_INFO radio = {.dwSize = sizeof(radio)};
    if (BluetoothGetRadioInfo((HANDLE)(intptr_t)handle, &radio) != ERROR_SUCCESS) return NULL;
    if (!strcmp(property, "Address")) {
        char *address = malloc(18);
        if (address) {
            BYTE *b = radio.address.rgBytes;
            snprintf(address, 18, "%02X:%02X:%02X:%02X:%02X:%02X", b[5], b[4], b[3], b[2], b[1], b[0]);
        }
        return address;
    }
    if (strcmp(property, "Alias")) return NULL;
    int bytes = WideCharToMultiByte(CP_UTF8, 0, radio.szName, -1, NULL, 0, NULL, NULL);
    char *name = bytes ? malloc((size_t)bytes) : NULL;
    if (name && !WideCharToMultiByte(CP_UTF8, 0, radio.szName, -1, name, bytes, NULL, NULL)) {
        free(name);
        name = NULL;
    }
    return name;
}

int btrcBluetoothRadioFlag(long long handle, const char *property) {
    HANDLE radio = (HANDLE)(intptr_t)handle;
    if (!strcmp(property, "Discoverable")) return BluetoothIsDiscoverable(radio);
    if (!strcmp(property, "Pairable")) return BluetoothIsConnectable(radio);
    if (!strcmp(property, "Powered")) {
        BOOL powered = FALSE;
        return GetDevicePowerState(radio, &powered) && powered;
    }
    return 0;
}

int btrcBluetoothRadioSetFlag(long long handle, const char *property, int value) {
    HANDLE radio = (HANDLE)(intptr_t)handle;
    if (!strcmp(property, "Discoverable")) return BluetoothEnableDiscovery(radio, value != 0);
    if (!strcmp(property, "Pairable")) return BluetoothEnableIncomingConnections(radio, value != 0);
    return 0;
}

static int addressOf(const char *text, BLUETOOTH_ADDRESS *address) {
    if (strlen(text) != 17) return 0;
    unsigned b[6];
    if (sscanf(text, "%2x:%2x:%2x:%2x:%2x:%2x", &b[5], &b[4], &b[3], &b[2], &b[1], &b[0]) != 6) return 0;
    address->ullLong = 0;
    for (int i = 0; i < 6; ++i) address->rgBytes[i] = (BYTE)b[i];
    return 1;
}

int btrcBluetoothRadioDeviceFlag(long long handle, const char *address, const char *property) {
    BLUETOOTH_DEVICE_INFO device = {.dwSize = sizeof(device)};
    if (!addressOf(address, &device.Address) || BluetoothGetDeviceInfo((HANDLE)(intptr_t)handle, &device) != ERROR_SUCCESS)
        return 0;
    if (!strcmp(property, "Bonded")) return device.fAuthenticated;
    if (!strcmp(property, "Connected")) return device.fConnected;
    return 0;
}

int btrcBluetoothRadioForget(long long handle, const char *address) {
    BLUETOOTH_ADDRESS peer;
    return addressOf(address, &peer) && btrcBluetoothRadioDeviceFlag(handle, address, "Bonded")
           && BluetoothRemoveDevice(&peer) == ERROR_SUCCESS;
}

int btrcBluetoothRadioSetText(long long radio, const char *property, const char *value) {
    (void)radio; (void)property; (void)value; return 0;
}
