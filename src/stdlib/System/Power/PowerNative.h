#ifndef BTRC_SYSTEM_POWER_NATIVE_H
#define BTRC_SYSTEM_POWER_NATIVE_H

/* The contract every C backend of Library.System.Power implements: macOS
 * (MacOS/Power.c), Windows (Windows/Power.c), iOS and iPadOS (IOS/Power.m),
 * Android (Android/Power.c) and the browser (Web/Power.c). Linux speaks D-Bus
 * from BTRC (Linux/PowerProvider.btrc) and does not use this header.
 *
 * Every function may be called from any thread. */

/* Values of WakeLockKind in Power.btrc. */
enum {
	BTRC_WAKE_LOCK_DISPLAY = 0, /* the display stays on, and so does the system */
	BTRC_WAKE_LOCK_SYSTEM = 1   /* the system does not idle-sleep; the display may turn off */
};

/* Values of PowerEventKind in Power.btrc. */
enum {
	BTRC_POWER_EVENT_SLEEP = 0,             /* the system is about to sleep */
	BTRC_POWER_EVENT_WAKE = 1,              /* the system woke up */
	BTRC_POWER_EVENT_DISPLAY_OFF = 2,       /* the display turned off or the screen locked dark */
	BTRC_POWER_EVENT_DISPLAY_ON = 3,
	BTRC_POWER_EVENT_LID_CLOSED = 4,
	BTRC_POWER_EVENT_LID_OPENED = 5,
	BTRC_POWER_EVENT_ON_BATTERY = 6,        /* external power was removed */
	BTRC_POWER_EVENT_ON_EXTERNAL_POWER = 7, /* external power was connected */
	BTRC_POWER_EVENT_BATTERY_LEVEL = 8,     /* the charge changed by a whole percent */
	BTRC_POWER_EVENT_COUNT = 9
};

/* Values of PowerSource in Power.btrc. */
enum {
	BTRC_POWER_SOURCE_UNKNOWN = 0,
	BTRC_POWER_SOURCE_EXTERNAL = 1,
	BTRC_POWER_SOURCE_BATTERY = 2
};

typedef struct BtrcWakeLock BtrcWakeLock;
typedef struct BtrcPowerMonitor BtrcPowerMonitor;

/* 1 when this system can hold a lock of that kind, 0 when it has no such
 * thing. An unsupported kind is never acquired as some other kind. */
int btrcWakeLockSupported(int kind);

/* Takes the lock. `reason` is what the system shows for it (`pmset -g
 * assertions`, `powercfg /requests`). NULL on failure, with `*error` a
 * malloc'd reason for the caller to free. */
BtrcWakeLock *btrcWakeLockAcquire(int kind, const char *reason, char **error);

/* Gives the lock back and frees it. NULL is ignored. */
void btrcWakeLockRelease(BtrcWakeLock *lock);

/* 1 when this system can deliver events of that kind, 0 when it cannot. A
 * monitor never delivers a kind this reports 0 for. */
int btrcPowerMonitorReports(int kind);

/* Starts listening. Events are queued as they happen, on whatever thread the
 * system reports them, and wait for btrcPowerMonitorNext. NULL on failure,
 * with `*error` a malloc'd reason for the caller to free. */
BtrcPowerMonitor *btrcPowerMonitorStart(char **error);

/* Takes the oldest queued event. Returns 1 and fills `*kind` and
 * `*batteryPercent` (0..100, or -1 when there is no battery or the charge is
 * unknown), or returns 0 when the queue is empty. Never blocks. */
int btrcPowerMonitorNext(BtrcPowerMonitor *monitor, int *kind, int *batteryPercent);

/* Stops listening and frees the monitor. NULL is ignored. */
void btrcPowerMonitorStop(BtrcPowerMonitor *monitor);

/* What powers the machine now: a BTRC_POWER_SOURCE_* value. */
int btrcPowerSourceNow(void);

/* The battery's charge now, 0..100; -1 when there is no battery or the system
 * does not tell. */
int btrcPowerBatteryPercentNow(void);

#endif
