/* Library.System.Power on iOS and iPadOS: the application's idle timer for a
 * display WakeLock, and UIDevice's battery notifications for the monitor.
 *
 * An app cannot keep the device awake with the display off, and iOS does not
 * tell it about sleep, wake, the display or a lid, so there is no system lock
 * and none of those events.
 *
 * UIApplication and UIDevice belong to the main thread. A call from another
 * thread hands its work to the main queue and waits up to five seconds for
 * it: a process whose main thread runs no queue (one that never entered
 * UIApplicationMain) gets a refusal instead of a hang. Everything below that
 * is marked "main thread" runs only there, so it needs no lock.
 *
 * This file is compiled without ARC, like the stdlib's other Objective-C
 * sources. */
#include "../PowerNative.h"
#include "../PowerQueue.h"

#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#include <dispatch/dispatch.h>
#include <pthread.h>
#include <stdatomic.h>
#include <stdlib.h>
#include <string.h>

static void powerFail(char **error, const char *text) {
	if (error == NULL) return;
	size_t length = strlen(text);
	char *copy = (char *)malloc(length + 1u);
	if (copy != NULL) memcpy(copy, text, length + 1u);
	*error = copy;
}

/* --- The main thread --- */

enum { POWER_MAIN_WAIT_SECONDS = 5 };

typedef struct {
	atomic_int state; /* 0 waiting, 1 running or done, 2 given up on */
	dispatch_semaphore_t done;
} PowerMainCall;

/* Runs `work` on the main thread and waits for it. Returns 0, with `work`
 * never to run, when the main thread did not take it in time. */
static int powerOnMain(void (^work)(void)) {
	if (pthread_main_np() != 0) {
		@autoreleasepool {
			work();
		}
		return 1;
	}
	PowerMainCall *call = (PowerMainCall *)calloc(1u, sizeof(*call));
	if (call == NULL) return 0;
	call->done = dispatch_semaphore_create(0);
	if (call->done == NULL) {
		free(call);
		return 0;
	}
	atomic_init(&call->state, 0);
	dispatch_async(dispatch_get_main_queue(), ^{
		int waiting = 0;
		if (atomic_compare_exchange_strong(&call->state, &waiting, 1)) {
			work();
			dispatch_semaphore_signal(call->done);
		} else {
			/* The caller gave up, and left the call for this block to free. */
			dispatch_release(call->done);
			free(call);
		}
	});
	if (dispatch_semaphore_wait(call->done, dispatch_time(DISPATCH_TIME_NOW, (int64_t)POWER_MAIN_WAIT_SECONDS * (int64_t)NSEC_PER_SEC)) != 0) {
		int waiting = 0;
		if (atomic_compare_exchange_strong(&call->state, &waiting, 2)) return 0;
		/* The work began as the wait ran out: it is running, so it will finish. */
		(void)dispatch_semaphore_wait(call->done, DISPATCH_TIME_FOREVER);
	}
	dispatch_release(call->done);
	free(call);
	return 1;
}

/* Runs `work` on the main thread, now when this is the main thread and
 * otherwise whenever the main queue next runs. For giving things back, which
 * has nothing to report. */
static void powerOnMainLater(void (^work)(void)) {
	if (pthread_main_np() != 0) {
		@autoreleasepool {
			work();
		}
		return;
	}
	dispatch_async(dispatch_get_main_queue(), work);
}

/* --- WakeLock --- */

struct BtrcWakeLock {
	int kind;
};

/* Main thread: how many display locks are held, and the idle timer's setting before the first. */
static int powerDisplayHolders;
static BOOL powerIdleTimerWasDisabled;

int btrcWakeLockSupported(int kind) {
	if (kind != BTRC_WAKE_LOCK_DISPLAY) return 0;
	__block int running = 0;
	(void)powerOnMain(^{
		running = UIApplication.sharedApplication != nil ? 1 : 0;
	});
	return running;
}

BtrcWakeLock *btrcWakeLockAcquire(int kind, const char *reason, char **error) {
	(void)reason; /* iOS shows no list of who holds the display on */
	if (error != NULL) *error = NULL;
	if (kind != BTRC_WAKE_LOCK_DISPLAY) {
		powerFail(error, "iOS has no such kind of wake lock");
		return NULL;
	}
	BtrcWakeLock *lock = (BtrcWakeLock *)calloc(1u, sizeof(*lock));
	if (lock == NULL) {
		powerFail(error, "out of memory");
		return NULL;
	}
	lock->kind = kind;
	__block int held = 0;
	int ran = powerOnMain(^{
		UIApplication *application = UIApplication.sharedApplication;
		if (application == nil) return;
		if (powerDisplayHolders == 0) powerIdleTimerWasDisabled = application.idleTimerDisabled;
		powerDisplayHolders++;
		application.idleTimerDisabled = YES;
		held = 1;
	});
	if (!held) {
		powerFail(error, ran ? "the process has no UIApplication" : "the main thread did not answer");
		free(lock);
		return NULL;
	}
	return lock;
}

void btrcWakeLockRelease(BtrcWakeLock *lock) {
	if (lock == NULL) return;
	free(lock);
	powerOnMainLater(^{
		if (powerDisplayHolders <= 0) return;
		powerDisplayHolders--;
		if (powerDisplayHolders == 0) UIApplication.sharedApplication.idleTimerDisabled = powerIdleTimerWasDisabled;
	});
}

/* --- Battery --- */

/* Main thread: how many readers need battery monitoring on, and its setting before the first. */
static int powerBatteryHolders;
static BOOL powerBatteryWasMonitored;

/* Main thread. */
static void powerBatteryBegin(void) {
	UIDevice *device = UIDevice.currentDevice;
	if (powerBatteryHolders == 0) {
		powerBatteryWasMonitored = device.batteryMonitoringEnabled;
		device.batteryMonitoringEnabled = YES;
	}
	powerBatteryHolders++;
}

/* Main thread. */
static void powerBatteryEnd(void) {
	if (powerBatteryHolders <= 0) return;
	powerBatteryHolders--;
	if (powerBatteryHolders == 0) UIDevice.currentDevice.batteryMonitoringEnabled = powerBatteryWasMonitored;
}

/* Main thread, with battery monitoring on. */
static void powerRead(int *source, int *percent) {
	UIDevice *device = UIDevice.currentDevice;
	UIDeviceBatteryState state = device.batteryState;
	*source = BTRC_POWER_SOURCE_UNKNOWN;
	if (state == UIDeviceBatteryStateUnplugged) *source = BTRC_POWER_SOURCE_BATTERY;
	if (state == UIDeviceBatteryStateCharging || state == UIDeviceBatteryStateFull) *source = BTRC_POWER_SOURCE_EXTERNAL;
	/* The level is 0 to 1, or -1 when the device does not tell. */
	float level = device.batteryLevel;
	int value = level < 0.0f ? -1 : (int)(level * 100.0f + 0.5f);
	*percent = value > 100 ? 100 : value;
}

static void powerReadNow(int *source, int *percent) {
	__block int readSource = BTRC_POWER_SOURCE_UNKNOWN;
	__block int readPercent = -1;
	(void)powerOnMain(^{
		powerBatteryBegin();
		powerRead(&readSource, &readPercent);
		powerBatteryEnd();
	});
	*source = readSource;
	*percent = readPercent;
}

int btrcPowerSourceNow(void) {
	int source = 0;
	int percent = 0;
	powerReadNow(&source, &percent);
	return source;
}

int btrcPowerBatteryPercentNow(void) {
	int source = 0;
	int percent = 0;
	powerReadNow(&source, &percent);
	return percent;
}

/* --- Monitor --- */

/* A device that tells its battery state delivers the battery events. The
 * Simulator tells nothing: its state is "unknown" and it posts no
 * notification. */
int btrcPowerMonitorReports(int kind) {
	if (kind != BTRC_POWER_EVENT_ON_BATTERY && kind != BTRC_POWER_EVENT_ON_EXTERNAL_POWER && kind != BTRC_POWER_EVENT_BATTERY_LEVEL) return 0;
	int source = 0;
	int percent = 0;
	powerReadNow(&source, &percent);
	return source != BTRC_POWER_SOURCE_UNKNOWN;
}

struct BtrcPowerMonitor {
	BtrcPowerQueue queue;
	id levelObserver; /* main thread, like the rest */
	id stateObserver;
	int source;
	int percent;
};

/* Main thread: UIKit posts both battery notifications there. */
static void powerBatteryChanged(BtrcPowerMonitor *monitor) {
	int source = 0;
	int percent = 0;
	powerRead(&source, &percent);
	int sourceChanged = source != monitor->source && source != BTRC_POWER_SOURCE_UNKNOWN;
	int percentChanged = percent != monitor->percent && percent >= 0;
	monitor->source = source;
	monitor->percent = percent;
	if (sourceChanged) btrcPowerQueuePush(&monitor->queue, source == BTRC_POWER_SOURCE_BATTERY ? BTRC_POWER_EVENT_ON_BATTERY : BTRC_POWER_EVENT_ON_EXTERNAL_POWER, percent);
	if (percentChanged) btrcPowerQueuePush(&monitor->queue, BTRC_POWER_EVENT_BATTERY_LEVEL, percent);
}

BtrcPowerMonitor *btrcPowerMonitorStart(char **error) {
	if (error != NULL) *error = NULL;
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)calloc(1u, sizeof(*monitor));
	if (monitor == NULL) {
		powerFail(error, "out of memory");
		return NULL;
	}
	btrcPowerQueueInit(&monitor->queue);
	int ran = powerOnMain(^{
		powerBatteryBegin();
		powerRead(&monitor->source, &monitor->percent);
		NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
		UIDevice *device = UIDevice.currentDevice;
		/* With no queue named, a block runs on the thread that posts, which is the main thread. */
		monitor->levelObserver = [[center addObserverForName:UIDeviceBatteryLevelDidChangeNotification object:device queue:nil usingBlock:^(NSNotification *note) {
			(void)note;
			powerBatteryChanged(monitor);
		}] retain];
		monitor->stateObserver = [[center addObserverForName:UIDeviceBatteryStateDidChangeNotification object:device queue:nil usingBlock:^(NSNotification *note) {
			(void)note;
			powerBatteryChanged(monitor);
		}] retain];
	});
	if (!ran) {
		powerFail(error, "the main thread did not answer");
		btrcPowerQueueDestroy(&monitor->queue);
		free(monitor);
		return NULL;
	}
	return monitor;
}

int btrcPowerMonitorNext(BtrcPowerMonitor *monitor, int *kind, int *batteryPercent) {
	if (monitor == NULL) return 0;
	return btrcPowerQueuePop(&monitor->queue, kind, batteryPercent);
}

/* The observers are removed where their blocks run, so none is running when the monitor is freed. */
void btrcPowerMonitorStop(BtrcPowerMonitor *monitor) {
	if (monitor == NULL) return;
	powerOnMainLater(^{
		NSNotificationCenter *center = NSNotificationCenter.defaultCenter;
		[center removeObserver:monitor->levelObserver];
		[center removeObserver:monitor->stateObserver];
		[monitor->levelObserver release];
		[monitor->stateObserver release];
		powerBatteryEnd();
		btrcPowerQueueDestroy(&monitor->queue);
		free(monitor);
	});
}
