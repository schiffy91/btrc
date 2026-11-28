#import <Foundation/Foundation.h>
#import <IOKit/IOKitLib.h>
#import <IOKit/usb/USB.h>
#import <IOUSBHost/IOUSBHost.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include "../Host.h"

typedef struct {
    CFTypeRef device;
    CFTypeRef interfaces[256];
} Host;

#if __has_feature(objc_arc)
#define STORE_OWNED(object) ((__bridge_retained CFTypeRef)(object))
#define DROP_OWNED(object) ((void)(object))
#else
#define STORE_OWNED(object) ((CFTypeRef)(object))
#define DROP_OWNED(object) [(object) release]
#endif

int btrcUSBHostAvailable(void) { return 1; }

char *btrcUSBHostFind(int vendor, int product) {
    @autoreleasepool {
        CFMutableDictionaryRef match = [IOUSBHostDevice createMatchingDictionaryWithVendorID:@(vendor)
            productID:@(product) bcdDevice:nil deviceClass:nil deviceSubclass:nil deviceProtocol:nil speed:nil productIDArray:nil];
        io_iterator_t iter;
        if (!match || IOServiceGetMatchingServices(kIOMainPortDefault, match, &iter) != KERN_SUCCESS) return NULL;
        uint64_t first = UINT64_MAX;
        io_service_t service;
        while ((service = IOIteratorNext(iter))) {
            uint64_t entry;
            if (IORegistryEntryGetRegistryEntryID(service, &entry) == KERN_SUCCESS && entry < first) first = entry;
            IOObjectRelease(service);
        }
        IOObjectRelease(iter);
        if (first == UINT64_MAX) return NULL;
        char path[17];
        snprintf(path, sizeof(path), "%016llx", (unsigned long long)first);
        return strdup(path);
    }
}

long long btrcUSBHostOpen(const char *location) {
    @autoreleasepool {
        if (!location || strlen(location) != 16 || strspn(location, "0123456789abcdef") != 16) return -1;
        io_service_t service = IOServiceGetMatchingService(kIOMainPortDefault, IORegistryEntryIDMatching(strtoull(location, NULL, 16)));
        if (!service) return -1;
        IOUSBHostDevice *device = nil;
        if (IOObjectConformsTo(service, "IOUSBHostDevice")) {
            device = [[IOUSBHostDevice alloc] initWithIOService:service options:IOUSBHostObjectInitOptionsNone
                queue:nil error:NULL interestHandler:nil];
        }
        IOObjectRelease(service);
        if (!device) return -1;
        Host *host = calloc(1, sizeof(*host));
        if (!host) {
            [device destroy];
            DROP_OWNED(device);
            return -1;
        }
        host->device = STORE_OWNED(device);
        return (long long)(intptr_t)host;
    }
}

int btrcUSBHostClaim(long long handle, int number) {
    @autoreleasepool {
        Host *host = (Host *)(intptr_t)handle;
        if (number < 0 || number > 255 || host->interfaces[number]) return 0;
        IOUSBHostDevice *device = (__bridge IOUSBHostDevice *)host->device;
        io_iterator_t iter;
        if (IORegistryEntryGetChildIterator(device.ioService, kIOServicePlane, &iter) != KERN_SUCCESS) return 0;
        io_service_t service;
        while (!host->interfaces[number] && (service = IOIteratorNext(iter))) {
            if (IOObjectConformsTo(service, "IOUSBHostInterface")) {
                CFTypeRef property = IORegistryEntryCreateCFProperty(service, CFSTR("bInterfaceNumber"), NULL, 0);
                int actual;
                if (property && CFGetTypeID(property) == CFNumberGetTypeID() &&
                    CFNumberGetValue(property, kCFNumberIntType, &actual) && actual == number) {
                    IOUSBHostInterface *interface = [[IOUSBHostInterface alloc] initWithIOService:service
                        options:IOUSBHostObjectInitOptionsNone queue:nil error:NULL interestHandler:nil];
                    if (interface) host->interfaces[number] = STORE_OWNED(interface);
                }
                if (property) CFRelease(property);
            }
            IOObjectRelease(service);
        }
        IOObjectRelease(iter);
        return host->interfaces[number] != NULL;
    }
}

int btrcUSBHostUnclaim(long long handle, int number) {
    @autoreleasepool {
        Host *host = (Host *)(intptr_t)handle;
        if (number < 0 || number > 255 || !host->interfaces[number]) return 0;
        [(__bridge IOUSBHostInterface *)host->interfaces[number] destroy];
        CFRelease(host->interfaces[number]);
        host->interfaces[number] = NULL;
        return 1;
    }
}

void btrcUSBHostClose(long long handle) {
    @autoreleasepool {
        Host *host = (Host *)(intptr_t)handle;
        for (int n = 0; n < 256; ++n) if (host->interfaces[n]) btrcUSBHostUnclaim(handle, n);
        [(__bridge IOUSBHostDevice *)host->device destroy];
        CFRelease(host->device);
        free(host);
    }
}

static int failure(IOReturn status) {
    switch (status) {
    case kIOReturnTimeout: case kIOUSBTransactionTimeout: return -ETIMEDOUT;
    case kIOReturnNoDevice: case kIOReturnNotAttached: return -ENODEV;
    case kIOReturnNotPermitted: return -EACCES;
    case kIOUSBPipeStalled: return -EPIPE;
    case kIOReturnBadArgument: return -EINVAL;
    default: return -EIO;
    }
}

int btrcUSBHostControl(long long handle, int type, int request, int value, int index, unsigned char *data, int length, int timeout) {
    @autoreleasepool {
        Host *host = (Host *)(intptr_t)handle;
        IOUSBHostDevice *device = (__bridge IOUSBHostDevice *)host->device;
        IOUSBDeviceRequest setup = {.bmRequestType = type, .bRequest = request, .wValue = value, .wIndex = index, .wLength = length};
        NSMutableData *buffer = [NSMutableData dataWithBytesNoCopy:data length:length freeWhenDone:NO];
        NSUInteger count = 0;
        NSError *error = nil;
        if (![device sendDeviceRequest:setup data:buffer bytesTransferred:&count completionTimeout:timeout / 1000.0 error:&error])
            return failure((IOReturn)error.code);
        return count <= (NSUInteger)length ? (int)count : -EIO;
    }
}

/* IOUSBHost requires a zero device timeout on interrupt pipes. Keep the
 * transfer buffer alive in the completion block if the caller times out. */
static int timedInterrupt(IOUSBHostPipe *pipe, int endpoint, unsigned char *data, int length, int timeout) {
    NSMutableData *buffer = [NSMutableData dataWithLength:length];
    if (!(endpoint & 0x80)) memcpy(buffer.mutableBytes, data, length);
    dispatch_semaphore_t done = dispatch_semaphore_create(0);
    __block int result = -EIO;
    NSError *error = nil;
    BOOL queued = [pipe enqueueIORequestWithData:buffer completionTimeout:0 error:&error
        completionHandler:^(IOReturn status, NSUInteger count) {
            result = status ? failure(status) : count <= buffer.length ? (int)count : -EIO;
            dispatch_semaphore_signal(done);
        }];
    if (!queued) result = failure((IOReturn)error.code);
    else if (dispatch_semaphore_wait(done, dispatch_time(DISPATCH_TIME_NOW, (int64_t)timeout * NSEC_PER_MSEC))) {
        [pipe abortWithOption:IOUSBHostAbortOptionAsynchronous error:NULL];
#if !__has_feature(objc_arc)
        dispatch_release(done);
#endif
        return -ETIMEDOUT;
    } else if ((endpoint & 0x80) && result > 0) memcpy(data, buffer.bytes, (size_t)result);
#if !__has_feature(objc_arc)
    dispatch_release(done);
#endif
    return result;
}

int btrcUSBHostTransfer(long long handle, int endpoint, unsigned char *data, int length, int timeout) {
    @autoreleasepool {
        Host *host = (Host *)(intptr_t)handle;
        for (int n = 0; n < 256; ++n) {
            IOUSBHostInterface *interface = (__bridge IOUSBHostInterface *)host->interfaces[n];
            IOUSBHostPipe *pipe = [interface copyPipeWithAddress:endpoint error:NULL];
            if (!pipe) continue;
            int kind = pipe.descriptors->descriptor.bmAttributes & 3;
            int result = -EINVAL;
            if (kind == 3 && timeout > 0) result = timedInterrupt(pipe, endpoint, data, length, timeout);
            else if (kind == 2 || kind == 3) {
                NSError *error = nil;
                NSUInteger count = 0;
                NSMutableData *buffer = [NSMutableData dataWithBytesNoCopy:data length:length freeWhenDone:NO];
                BOOL ok = [pipe sendIORequestWithData:buffer bytesTransferred:&count completionTimeout:timeout / 1000.0 error:&error];
                result = ok ? count <= (NSUInteger)length ? (int)count : -EIO : failure((IOReturn)error.code);
            }
            DROP_OWNED(pipe);
            return result;
        }
        return -ENOENT;
    }
}
