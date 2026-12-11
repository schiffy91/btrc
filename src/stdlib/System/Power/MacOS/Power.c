/* Library.System.Power on macOS: IOKit power assertions for WakeLock, and one
 * run-loop thread that hears the root power domain (sleep, wake, lid), the
 * display wrangler (display off and on) and the power sources (battery and
 * external power). */
#include "../PowerNative.h"
#include "../PowerQueue.h"

#include <CoreFoundation/CoreFoundation.h>
#include <IOKit/IOKitLib.h>
#include <IOKit/IOMessage.h>
#include <IOKit/ps/IOPSKeys.h>
#include <IOKit/ps/IOPowerSources.h>
#include <IOKit/pwr_mgt/IOPM.h>
#include <IOKit/pwr_mgt/IOPMLib.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void powerFail(char **error, const char *text) {
	if (error == NULL) return;
	size_t length = strlen(text);
	char *copy = (char *)malloc(length + 1u);
	if (copy != NULL) memcpy(copy, text, length + 1u);
	*error = copy;
}

/* --- WakeLock --- */

struct BtrcWakeLock {
	IOPMAssertionID assertion;
};

int btrcWakeLockSupported(int kind) {
	return kind == BTRC_WAKE_LOCK_DISPLAY || kind == BTRC_WAKE_LOCK_SYSTEM;
}

BtrcWakeLock *btrcWakeLockAcquire(int kind, const char *reason, char **error) {
	if (error != NULL) *error = NULL;
	if (!btrcWakeLockSupported(kind)) {
		powerFail(error, "no such kind of wake lock");
		return NULL;
	}
	BtrcWakeLock *lock = (BtrcWakeLock *)calloc(1u, sizeof(*lock));
	CFStringRef name = CFStringCreateWithCString(kCFAllocatorDefault, reason != NULL ? reason : "", kCFStringEncodingUTF8);
	if (lock == NULL || name == NULL) {
		powerFail(error, "out of memory");
		if (name != NULL) CFRelease(name);
		free(lock);
		return NULL;
	}
	CFStringRef type = kind == BTRC_WAKE_LOCK_DISPLAY ? kIOPMAssertionTypePreventUserIdleDisplaySleep : kIOPMAssertionTypePreventUserIdleSystemSleep;
	IOReturn status = IOPMAssertionCreateWithName(type, kIOPMAssertionLevelOn, name, &lock->assertion);
	CFRelease(name);
	if (status != kIOReturnSuccess) {
		char text[96];
		snprintf(text, sizeof(text), "IOPMAssertionCreateWithName failed with 0x%08x", (unsigned)status);
		powerFail(error, text);
		free(lock);
		return NULL;
	}
	return lock;
}

void btrcWakeLockRelease(BtrcWakeLock *lock) {
	if (lock == NULL) return;
	(void)IOPMAssertionRelease(lock->assertion);
	free(lock);
}

/* --- Power source --- */

static void powerRead(int *source, int *percent) {
	*source = BTRC_POWER_SOURCE_UNKNOWN;
	*percent = -1;
	CFTypeRef info = IOPSCopyPowerSourcesInfo();
	if (info == NULL) return;
	CFStringRef providing = IOPSGetProvidingPowerSourceType(info);
	if (providing != NULL) {
		*source = CFEqual(providing, CFSTR(kIOPMACPowerKey)) ? BTRC_POWER_SOURCE_EXTERNAL : BTRC_POWER_SOURCE_BATTERY;
	}
	CFArrayRef list = IOPSCopyPowerSourcesList(info);
	if (list != NULL) {
		CFIndex count = CFArrayGetCount(list);
		for (CFIndex index = 0; index < count && *percent < 0; index++) {
			CFDictionaryRef description = IOPSGetPowerSourceDescription(info, CFArrayGetValueAtIndex(list, index));
			if (description == NULL) continue;
			CFTypeRef type = CFDictionaryGetValue(description, CFSTR(kIOPSTypeKey));
			if (type == NULL || !CFEqual(type, CFSTR(kIOPSInternalBatteryType))) continue;
			CFTypeRef current = CFDictionaryGetValue(description, CFSTR(kIOPSCurrentCapacityKey));
			CFTypeRef full = CFDictionaryGetValue(description, CFSTR(kIOPSMaxCapacityKey));
			int currentValue = 0;
			int fullValue = 0;
			if (current == NULL || full == NULL || CFGetTypeID(current) != CFNumberGetTypeID() || CFGetTypeID(full) != CFNumberGetTypeID()) continue;
			if (!CFNumberGetValue((CFNumberRef)current, kCFNumberIntType, &currentValue) || !CFNumberGetValue((CFNumberRef)full, kCFNumberIntType, &fullValue) || fullValue <= 0) continue;
			int value = (int)(((long long)currentValue * 100 + fullValue / 2) / fullValue);
			*percent = value < 0 ? 0 : value > 100 ? 100 : value;
		}
		CFRelease(list);
	}
	CFRelease(info);
}

int btrcPowerSourceNow(void) {
	int source = 0;
	int percent = 0;
	powerRead(&source, &percent);
	return source;
}

int btrcPowerBatteryPercentNow(void) {
	int source = 0;
	int percent = 0;
	powerRead(&source, &percent);
	return percent;
}

/* --- Monitor --- */

static io_service_t powerRootDomain(void) {
	return IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("IOPMrootDomain"));
}

static io_service_t powerDisplayWrangler(void) {
	return IOServiceGetMatchingService(kIOMainPortDefault, IOServiceMatching("IODisplayWrangler"));
}

/* A machine with a lid publishes AppleClamshellState on the root domain. */
static int powerHasLid(void) {
	io_service_t root = powerRootDomain();
	if (root == IO_OBJECT_NULL) return 0;
	CFTypeRef state = IORegistryEntryCreateCFProperty(root, CFSTR("AppleClamshellState"), kCFAllocatorDefault, 0);
	IOObjectRelease(root);
	if (state == NULL) return 0;
	CFRelease(state);
	return 1;
}

static int powerHasDisplayWrangler(void) {
	io_service_t wrangler = powerDisplayWrangler();
	if (wrangler == IO_OBJECT_NULL) return 0;
	IOObjectRelease(wrangler);
	return 1;
}

int btrcPowerMonitorReports(int kind) {
	switch (kind) {
	case BTRC_POWER_EVENT_SLEEP:
	case BTRC_POWER_EVENT_WAKE:
	case BTRC_POWER_EVENT_ON_BATTERY:
	case BTRC_POWER_EVENT_ON_EXTERNAL_POWER:
	case BTRC_POWER_EVENT_BATTERY_LEVEL:
		return 1;
	case BTRC_POWER_EVENT_DISPLAY_OFF:
	case BTRC_POWER_EVENT_DISPLAY_ON:
		return powerHasDisplayWrangler();
	case BTRC_POWER_EVENT_LID_CLOSED:
	case BTRC_POWER_EVENT_LID_OPENED:
		return powerHasLid();
	default:
		return 0;
	}
}

struct BtrcPowerMonitor {
	BtrcPowerQueue queue;
	pthread_t thread;
	pthread_mutex_t startLock;
	pthread_cond_t startSignal;
	int started; /* 0 starting, 1 running, -1 failed */
	CFRunLoopRef loop;
	CFRunLoopSourceRef stopSource;
	io_connect_t rootPort;
	int source;
	int percent;
	int lidClosed;  /* -1 unknown */
	int displayOff; /* -1 unknown */
};

static void powerPush(BtrcPowerMonitor *monitor, int kind) {
	btrcPowerQueuePush(&monitor->queue, kind, monitor->percent);
}

static void powerSystemChanged(void *context, io_service_t service, natural_t message, void *argument) {
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)context;
	(void)service;
	if (message == kIOMessageCanSystemSleep) {
		(void)IOAllowPowerChange(monitor->rootPort, (long)(intptr_t)argument);
	} else if (message == kIOMessageSystemWillSleep) {
		powerPush(monitor, BTRC_POWER_EVENT_SLEEP);
		(void)IOAllowPowerChange(monitor->rootPort, (long)(intptr_t)argument);
	} else if (message == kIOMessageSystemHasPoweredOn) {
		powerPush(monitor, BTRC_POWER_EVENT_WAKE);
	}
}

static void powerLidChanged(void *context, io_service_t service, natural_t message, void *argument) {
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)context;
	(void)service;
	if (message != kIOPMMessageClamshellStateChange) return;
	int closed = ((uintptr_t)argument & (uintptr_t)kClamshellStateBit) != 0u ? 1 : 0;
	if (closed == monitor->lidClosed) return;
	monitor->lidClosed = closed;
	powerPush(monitor, closed ? BTRC_POWER_EVENT_LID_CLOSED : BTRC_POWER_EVENT_LID_OPENED);
}

/* The wrangler steps down through dimmed states before it is off, and says
 * "will power off" at each step, so only the first one counts. */
static void powerDisplayChanged(void *context, io_service_t service, natural_t message, void *argument) {
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)context;
	(void)service;
	(void)argument;
	int off = monitor->displayOff;
	if (message == kIOMessageDeviceWillPowerOff) off = 1;
	if (message == kIOMessageDeviceHasPoweredOn) off = 0;
	if (off == monitor->displayOff) return;
	monitor->displayOff = off;
	powerPush(monitor, off ? BTRC_POWER_EVENT_DISPLAY_OFF : BTRC_POWER_EVENT_DISPLAY_ON);
}

static void powerSourcesChanged(void *context) {
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)context;
	int source = 0;
	int percent = 0;
	powerRead(&source, &percent);
	int sourceChanged = source != monitor->source && source != BTRC_POWER_SOURCE_UNKNOWN;
	int percentChanged = percent != monitor->percent && percent >= 0;
	monitor->source = source;
	monitor->percent = percent;
	if (sourceChanged) powerPush(monitor, source == BTRC_POWER_SOURCE_BATTERY ? BTRC_POWER_EVENT_ON_BATTERY : BTRC_POWER_EVENT_ON_EXTERNAL_POWER);
	if (percentChanged) powerPush(monitor, BTRC_POWER_EVENT_BATTERY_LEVEL);
}

static void powerStopRequested(void *context) {
	(void)context;
	CFRunLoopStop(CFRunLoopGetCurrent());
}

static void powerAnnounce(BtrcPowerMonitor *monitor, int state) {
	pthread_mutex_lock(&monitor->startLock);
	monitor->started = state;
	pthread_cond_signal(&monitor->startSignal);
	pthread_mutex_unlock(&monitor->startLock);
}

static void *powerThread(void *context) {
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)context;
	CFRunLoopRef loop = CFRunLoopGetCurrent();

	IONotificationPortRef systemPort = NULL;
	io_object_t systemNotifier = IO_OBJECT_NULL;
	monitor->rootPort = IORegisterForSystemPower(monitor, &systemPort, powerSystemChanged, &systemNotifier);
	CFRunLoopSourceContext stopContext;
	memset(&stopContext, 0, sizeof(stopContext));
	stopContext.info = monitor;
	stopContext.perform = powerStopRequested;
	CFRunLoopSourceRef stopSource = CFRunLoopSourceCreate(kCFAllocatorDefault, 0, &stopContext);
	if (monitor->rootPort == MACH_PORT_NULL || systemPort == NULL || stopSource == NULL) {
		if (stopSource != NULL) CFRelease(stopSource);
		if (systemNotifier != IO_OBJECT_NULL) (void)IODeregisterForSystemPower(&systemNotifier);
		if (monitor->rootPort != MACH_PORT_NULL) IOServiceClose(monitor->rootPort);
		if (systemPort != NULL) IONotificationPortDestroy(systemPort);
		powerAnnounce(monitor, -1);
		return NULL;
	}
	CFRunLoopAddSource(loop, stopSource, kCFRunLoopDefaultMode);
	CFRunLoopAddSource(loop, IONotificationPortGetRunLoopSource(systemPort), kCFRunLoopDefaultMode);

	/* The lid and the display are optional: a desktop Mac has no lid. */
	IONotificationPortRef interestPort = IONotificationPortCreate(kIOMainPortDefault);
	io_object_t lidNotifier = IO_OBJECT_NULL;
	io_object_t displayNotifier = IO_OBJECT_NULL;
	if (interestPort != NULL) {
		CFRunLoopAddSource(loop, IONotificationPortGetRunLoopSource(interestPort), kCFRunLoopDefaultMode);
		io_service_t root = powerRootDomain();
		if (root != IO_OBJECT_NULL) {
			CFTypeRef state = IORegistryEntryCreateCFProperty(root, CFSTR("AppleClamshellState"), kCFAllocatorDefault, 0);
			if (state != NULL) {
				monitor->lidClosed = CFGetTypeID(state) == CFBooleanGetTypeID() && CFBooleanGetValue((CFBooleanRef)state) ? 1 : 0;
				CFRelease(state);
				(void)IOServiceAddInterestNotification(interestPort, root, kIOGeneralInterest, powerLidChanged, monitor, &lidNotifier);
			}
			IOObjectRelease(root);
		}
		io_service_t wrangler = powerDisplayWrangler();
		if (wrangler != IO_OBJECT_NULL) {
			(void)IOServiceAddInterestNotification(interestPort, wrangler, kIOGeneralInterest, powerDisplayChanged, monitor, &displayNotifier);
			IOObjectRelease(wrangler);
		}
	}

	CFRunLoopSourceRef sources = IOPSNotificationCreateRunLoopSource(powerSourcesChanged, monitor);
	if (sources != NULL) CFRunLoopAddSource(loop, sources, kCFRunLoopDefaultMode);
	powerRead(&monitor->source, &monitor->percent);

	monitor->loop = loop;
	monitor->stopSource = stopSource;
	powerAnnounce(monitor, 1);
	CFRunLoopRun();

	if (sources != NULL) {
		CFRunLoopRemoveSource(loop, sources, kCFRunLoopDefaultMode);
		CFRelease(sources);
	}
	if (lidNotifier != IO_OBJECT_NULL) IOObjectRelease(lidNotifier);
	if (displayNotifier != IO_OBJECT_NULL) IOObjectRelease(displayNotifier);
	if (interestPort != NULL) IONotificationPortDestroy(interestPort);
	(void)IODeregisterForSystemPower(&systemNotifier);
	IOServiceClose(monitor->rootPort);
	IONotificationPortDestroy(systemPort);
	CFRunLoopRemoveSource(loop, stopSource, kCFRunLoopDefaultMode);
	CFRelease(stopSource);
	return NULL;
}

BtrcPowerMonitor *btrcPowerMonitorStart(char **error) {
	if (error != NULL) *error = NULL;
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)calloc(1u, sizeof(*monitor));
	if (monitor == NULL) {
		powerFail(error, "out of memory");
		return NULL;
	}
	btrcPowerQueueInit(&monitor->queue);
	pthread_mutex_init(&monitor->startLock, NULL);
	pthread_cond_init(&monitor->startSignal, NULL);
	monitor->lidClosed = -1;
	monitor->displayOff = -1;
	monitor->percent = -1;
	int created = pthread_create(&monitor->thread, NULL, powerThread, monitor);
	if (created == 0) {
		pthread_mutex_lock(&monitor->startLock);
		while (monitor->started == 0) pthread_cond_wait(&monitor->startSignal, &monitor->startLock);
		pthread_mutex_unlock(&monitor->startLock);
		if (monitor->started == 1) return monitor;
		(void)pthread_join(monitor->thread, NULL);
	}
	powerFail(error, created != 0 ? "cannot start the power monitor thread" : "cannot register for system power notifications");
	pthread_cond_destroy(&monitor->startSignal);
	pthread_mutex_destroy(&monitor->startLock);
	btrcPowerQueueDestroy(&monitor->queue);
	free(monitor);
	return NULL;
}

int btrcPowerMonitorNext(BtrcPowerMonitor *monitor, int *kind, int *batteryPercent) {
	if (monitor == NULL) return 0;
	return btrcPowerQueuePop(&monitor->queue, kind, batteryPercent);
}

void btrcPowerMonitorStop(BtrcPowerMonitor *monitor) {
	if (monitor == NULL) return;
	/* A signalled source stays pending, so the stop is not lost if the loop has not begun to run. */
	CFRunLoopSourceSignal(monitor->stopSource);
	CFRunLoopWakeUp(monitor->loop);
	(void)pthread_join(monitor->thread, NULL);
	pthread_cond_destroy(&monitor->startSignal);
	pthread_mutex_destroy(&monitor->startLock);
	btrcPowerQueueDestroy(&monitor->queue);
	free(monitor);
}
