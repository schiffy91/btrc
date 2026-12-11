/* Library.System.Power on Windows: power requests for WakeLock (they show in
 * `powercfg /requests` with the reason), and suspend/resume and power-setting
 * notifications delivered to a callback, with no window, for the monitor.
 *
 * The notification functions live in powrprof.dll. It is loaded at run time,
 * so nothing links it, and a system whose powrprof.dll lacks a function
 * reports the events that function would bring as not delivered.
 *
 * The system calls back on threads of its own. A callback finds its monitor in
 * the list of live monitors under a lock, so one that arrives while a monitor
 * stops, or after, touches nothing that was freed. */
#include "../PowerNative.h"
#include "../PowerQueue.h"

#include <windows.h>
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

static void powerFailCode(char **error, const char *what, unsigned long code) {
	char text[128];
	snprintf(text, sizeof(text), "%s failed with error %lu", what, code);
	powerFail(error, text);
}

/* --- powrprof.dll --- */

/* DEVICE_NOTIFY_SUBSCRIBE_PARAMETERS and its callback, which the MinGW
 * headers do not declare. */
typedef ULONG CALLBACK PowerNotifyRoutine(PVOID context, ULONG type, PVOID setting);

typedef struct {
	PowerNotifyRoutine *callback;
	PVOID context;
} PowerNotifySubscription;

enum { POWER_NOTIFY_CALLBACK = 2 }; /* DEVICE_NOTIFY_CALLBACK */

typedef DWORD WINAPI PowerRegisterSuspendResume(DWORD flags, HANDLE recipient, PVOID *registration);
typedef DWORD WINAPI PowerUnregisterSuspendResume(PVOID registration);
typedef DWORD WINAPI PowerRegisterSetting(const GUID *setting, DWORD flags, HANDLE recipient, PVOID *registration);
typedef DWORD WINAPI PowerUnregisterSetting(PVOID registration);
typedef BOOLEAN WINAPI PowerGetCapabilities(SYSTEM_POWER_CAPABILITIES *capabilities);

typedef struct {
	PowerRegisterSuspendResume *registerSuspendResume;
	PowerUnregisterSuspendResume *unregisterSuspendResume;
	PowerRegisterSetting *registerSetting;
	PowerUnregisterSetting *unregisterSetting;
	PowerGetCapabilities *capabilities;
} PowerProfile;

static INIT_ONCE powerProfileOnce = INIT_ONCE_STATIC_INIT;
static PowerProfile powerProfileFunctions;

/* ISO C has no conversion between FARPROC and another function type but
 * through a function pointer cast, which is what this is. */
static void (*powerSymbol(HMODULE library, const char *name))(void) {
	return (void (*)(void))GetProcAddress(library, name);
}

static BOOL CALLBACK powerProfileLoad(PINIT_ONCE once, PVOID parameter, PVOID *context) {
	(void)once;
	(void)parameter;
	(void)context;
	/* The library stays loaded for the life of the process. */
	HMODULE library = LoadLibraryExW(L"powrprof.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
	if (library == NULL) return TRUE;
	powerProfileFunctions.registerSuspendResume = (PowerRegisterSuspendResume *)powerSymbol(library, "PowerRegisterSuspendResumeNotification");
	powerProfileFunctions.unregisterSuspendResume = (PowerUnregisterSuspendResume *)powerSymbol(library, "PowerUnregisterSuspendResumeNotification");
	powerProfileFunctions.registerSetting = (PowerRegisterSetting *)powerSymbol(library, "PowerSettingRegisterNotification");
	powerProfileFunctions.unregisterSetting = (PowerUnregisterSetting *)powerSymbol(library, "PowerSettingUnregisterNotification");
	powerProfileFunctions.capabilities = (PowerGetCapabilities *)powerSymbol(library, "GetPwrCapabilities");
	return TRUE;
}

static const PowerProfile *powerProfile(void) {
	(void)InitOnceExecuteOnce(&powerProfileOnce, powerProfileLoad, NULL, NULL);
	return &powerProfileFunctions;
}

static int powerHasSuspendResume(void) {
	const PowerProfile *profile = powerProfile();
	return profile->registerSuspendResume != NULL && profile->unregisterSuspendResume != NULL;
}

static int powerHasSettings(void) {
	const PowerProfile *profile = powerProfile();
	return profile->registerSetting != NULL && profile->unregisterSetting != NULL;
}

/* A desktop has no lid switch, and the system says so. */
static int powerHasLid(void) {
	const PowerProfile *profile = powerProfile();
	if (profile->capabilities == NULL) return 0;
	SYSTEM_POWER_CAPABILITIES capabilities;
	memset(&capabilities, 0, sizeof(capabilities));
	if (!profile->capabilities(&capabilities)) return 0;
	return capabilities.LidPresent ? 1 : 0;
}

/* --- WakeLock --- */

struct BtrcWakeLock {
	HANDLE request;
	int kind;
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
	const char *text = reason != NULL ? reason : "";
	int units = MultiByteToWideChar(CP_UTF8, 0, text, -1, NULL, 0);
	if (units <= 0) {
		powerFail(error, "the reason is not UTF-8");
		return NULL;
	}
	BtrcWakeLock *lock = (BtrcWakeLock *)calloc(1u, sizeof(*lock));
	wchar_t *wide = (wchar_t *)calloc((size_t)units, sizeof(*wide));
	if (lock == NULL || wide == NULL) {
		powerFail(error, "out of memory");
		free(wide);
		free(lock);
		return NULL;
	}
	(void)MultiByteToWideChar(CP_UTF8, 0, text, -1, wide, units);
	REASON_CONTEXT context;
	memset(&context, 0, sizeof(context));
	context.Version = POWER_REQUEST_CONTEXT_VERSION;
	context.Flags = POWER_REQUEST_CONTEXT_SIMPLE_STRING;
	context.Reason.SimpleReasonString = wide;
	/* The system copies the reason. */
	lock->request = PowerCreateRequest(&context);
	unsigned long createError = GetLastError();
	free(wide);
	if (lock->request == NULL || lock->request == INVALID_HANDLE_VALUE) {
		powerFailCode(error, "PowerCreateRequest", createError);
		free(lock);
		return NULL;
	}
	lock->kind = kind;
	/* A display request alone leaves the system free to sleep with the display on, so it takes both. */
	BOOL set = PowerSetRequest(lock->request, PowerRequestSystemRequired);
	if (set && kind == BTRC_WAKE_LOCK_DISPLAY) set = PowerSetRequest(lock->request, PowerRequestDisplayRequired);
	if (!set) {
		powerFailCode(error, "PowerSetRequest", GetLastError());
		(void)CloseHandle(lock->request);
		free(lock);
		return NULL;
	}
	return lock;
}

void btrcWakeLockRelease(BtrcWakeLock *lock) {
	if (lock == NULL) return;
	if (lock->kind == BTRC_WAKE_LOCK_DISPLAY) (void)PowerClearRequest(lock->request, PowerRequestDisplayRequired);
	(void)PowerClearRequest(lock->request, PowerRequestSystemRequired);
	(void)CloseHandle(lock->request);
	free(lock);
}

/* --- Power source --- */

static void powerRead(int *source, int *percent) {
	*source = BTRC_POWER_SOURCE_UNKNOWN;
	*percent = -1;
	SYSTEM_POWER_STATUS status;
	memset(&status, 0, sizeof(status));
	if (!GetSystemPowerStatus(&status)) return;
	if (status.ACLineStatus == 1) *source = BTRC_POWER_SOURCE_EXTERNAL;
	if (status.ACLineStatus == 0) *source = BTRC_POWER_SOURCE_BATTERY;
	/* BatteryFlag 255 is "unknown" and bit 128 is "no system battery"; a charge of 255 is "unknown". */
	if (status.BatteryFlag != 255 && (status.BatteryFlag & 128) == 0 && status.BatteryLifePercent <= 100) *percent = (int)status.BatteryLifePercent;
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

int btrcPowerMonitorReports(int kind) {
	switch (kind) {
	case BTRC_POWER_EVENT_SLEEP:
	case BTRC_POWER_EVENT_WAKE:
		return powerHasSuspendResume();
	case BTRC_POWER_EVENT_DISPLAY_OFF:
	case BTRC_POWER_EVENT_DISPLAY_ON:
		/* The console display state is a setting of Windows 8 and later, as the suspend and resume callback is. */
		return powerHasSettings() && powerHasSuspendResume();
	case BTRC_POWER_EVENT_LID_CLOSED:
	case BTRC_POWER_EVENT_LID_OPENED:
		return powerHasSettings() && powerHasLid();
	case BTRC_POWER_EVENT_ON_BATTERY:
	case BTRC_POWER_EVENT_ON_EXTERNAL_POWER:
	case BTRC_POWER_EVENT_BATTERY_LEVEL:
		return powerHasSettings();
	default:
		return 0;
	}
}

/* The settings the monitor follows, with the values winnt.h gives them. They
 * are spelled out here so nothing links the toolchain's table of identifiers. */
static const GUID powerSettingLid = {0xba3e0f4d, 0xb817, 0x4094, {0xa2, 0xd1, 0xd5, 0x63, 0x79, 0xe6, 0xa0, 0xf3}};     /* GUID_LIDSWITCH_STATE_CHANGE */
static const GUID powerSettingSource = {0x5d3e9a59, 0xe9d5, 0x4b00, {0xa6, 0xbd, 0xff, 0x34, 0xff, 0x51, 0x65, 0x48}};  /* GUID_ACDC_POWER_SOURCE */
static const GUID powerSettingCharge = {0xa7ad8041, 0xb45a, 0x4cae, {0x87, 0xa3, 0xee, 0xcb, 0xb4, 0x68, 0xa9, 0xe1}};  /* GUID_BATTERY_PERCENTAGE_REMAINING */
static const GUID powerSettingDisplay = {0x6fe69556, 0x704a, 0x47a0, {0x8f, 0x24, 0xc2, 0x8d, 0x93, 0x6f, 0xda, 0x47}}; /* GUID_CONSOLE_DISPLAY_STATE */

enum { POWER_SETTING_COUNT = 4 };

struct BtrcPowerMonitor {
	BtrcPowerQueue queue;
	BtrcPowerMonitor *next; /* in powerLive */
	PVOID suspendResume;
	PVOID settings[POWER_SETTING_COUNT];
	int reportsLid;
	int reportsDisplay;
	int source;
	int percent;
	int chargeSeen;
	int lidClosed;  /* -1 unknown */
	int displayOff; /* -1 unknown */
};

/* Guards the list and the state of every monitor in it. */
static SRWLOCK powerLiveLock = SRWLOCK_INIT;
static BtrcPowerMonitor *powerLive;

static int powerIsLive(const BtrcPowerMonitor *monitor) {
	for (const BtrcPowerMonitor *each = powerLive; each != NULL; each = each->next) {
		if (each == monitor) return 1;
	}
	return 0;
}

static void powerPush(BtrcPowerMonitor *monitor, int kind) {
	btrcPowerQueuePush(&monitor->queue, kind, monitor->percent);
}

static void powerSettingChanged(BtrcPowerMonitor *monitor, const POWERBROADCAST_SETTING *setting) {
	if (setting->DataLength < sizeof(DWORD)) return;
	DWORD value = 0;
	memcpy(&value, setting->Data, sizeof(value));
	int source = 0;
	int percent = 0;
	powerRead(&source, &percent);
	if (IsEqualGUID(&setting->PowerSetting, &powerSettingSource)) {
		/* 0 is mains, 1 the battery, 2 a short-term source such as a UPS. */
		int now = value == 0 ? BTRC_POWER_SOURCE_EXTERNAL : BTRC_POWER_SOURCE_BATTERY;
		int before = monitor->source;
		monitor->source = now;
		if (before == BTRC_POWER_SOURCE_UNKNOWN || before == now) return;
		powerPush(monitor, now == BTRC_POWER_SOURCE_BATTERY ? BTRC_POWER_EVENT_ON_BATTERY : BTRC_POWER_EVENT_ON_EXTERNAL_POWER);
	} else if (IsEqualGUID(&setting->PowerSetting, &powerSettingCharge)) {
		/* A machine without a battery has no charge to report, whatever the setting says. */
		int now = percent < 0 ? -1 : value > 100 ? 100 : (int)value;
		int before = monitor->percent;
		int first = !monitor->chargeSeen;
		monitor->chargeSeen = 1;
		monitor->percent = now;
		/* The first report is the present charge, which may round differently from the one read at the start. */
		if (first || before == now || now < 0) return;
		powerPush(monitor, BTRC_POWER_EVENT_BATTERY_LEVEL);
	} else if (IsEqualGUID(&setting->PowerSetting, &powerSettingLid)) {
		/* 0 is closed, 1 open. The first report is the present state, not a change. */
		int closed = value == 0 ? 1 : 0;
		int before = monitor->lidClosed;
		monitor->lidClosed = closed;
		if (before < 0 || before == closed || !monitor->reportsLid) return;
		powerPush(monitor, closed ? BTRC_POWER_EVENT_LID_CLOSED : BTRC_POWER_EVENT_LID_OPENED);
	} else if (IsEqualGUID(&setting->PowerSetting, &powerSettingDisplay)) {
		/* 0 is off, 1 on, 2 dimmed. The first report is the present state, not a change. */
		int off = value == 0 ? 1 : 0;
		int before = monitor->displayOff;
		monitor->displayOff = off;
		if (before < 0 || before == off || !monitor->reportsDisplay) return;
		powerPush(monitor, off ? BTRC_POWER_EVENT_DISPLAY_OFF : BTRC_POWER_EVENT_DISPLAY_ON);
	}
}

static ULONG CALLBACK powerNotified(PVOID context, ULONG type, PVOID setting) {
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)context;
	AcquireSRWLockExclusive(&powerLiveLock);
	if (powerIsLive(monitor)) {
		if (type == PBT_APMSUSPEND) {
			powerPush(monitor, BTRC_POWER_EVENT_SLEEP);
		} else if (type == PBT_APMRESUMEAUTOMATIC) {
			/* Every wake sends this; PBT_APMRESUMESUSPEND follows it only when a person caused the wake. */
			powerPush(monitor, BTRC_POWER_EVENT_WAKE);
		} else if (type == PBT_POWERSETTINGCHANGE && setting != NULL) {
			powerSettingChanged(monitor, (const POWERBROADCAST_SETTING *)setting);
		}
	}
	ReleaseSRWLockExclusive(&powerLiveLock);
	return ERROR_SUCCESS;
}

static void powerUnregister(BtrcPowerMonitor *monitor) {
	const PowerProfile *profile = powerProfile();
	for (int index = 0; index < POWER_SETTING_COUNT; index++) {
		if (monitor->settings[index] != NULL) (void)profile->unregisterSetting(monitor->settings[index]);
		monitor->settings[index] = NULL;
	}
	if (monitor->suspendResume != NULL) (void)profile->unregisterSuspendResume(monitor->suspendResume);
	monitor->suspendResume = NULL;
	AcquireSRWLockExclusive(&powerLiveLock);
	for (BtrcPowerMonitor **link = &powerLive; *link != NULL; link = &(*link)->next) {
		if (*link == monitor) {
			*link = monitor->next;
			break;
		}
	}
	ReleaseSRWLockExclusive(&powerLiveLock);
}

BtrcPowerMonitor *btrcPowerMonitorStart(char **error) {
	if (error != NULL) *error = NULL;
	const PowerProfile *profile = powerProfile();
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)calloc(1u, sizeof(*monitor));
	if (monitor == NULL) {
		powerFail(error, "out of memory");
		return NULL;
	}
	btrcPowerQueueInit(&monitor->queue);
	monitor->lidClosed = -1;
	monitor->displayOff = -1;
	monitor->reportsLid = btrcPowerMonitorReports(BTRC_POWER_EVENT_LID_CLOSED);
	monitor->reportsDisplay = btrcPowerMonitorReports(BTRC_POWER_EVENT_DISPLAY_OFF);
	powerRead(&monitor->source, &monitor->percent);
	AcquireSRWLockExclusive(&powerLiveLock);
	monitor->next = powerLive;
	powerLive = monitor;
	ReleaseSRWLockExclusive(&powerLiveLock);

	/* The system copies the subscription while it registers. */
	PowerNotifySubscription subscription;
	subscription.callback = powerNotified;
	subscription.context = monitor;
	DWORD status = ERROR_SUCCESS;
	const char *failed = NULL;
	if (powerHasSuspendResume()) {
		status = profile->registerSuspendResume(POWER_NOTIFY_CALLBACK, (HANDLE)&subscription, &monitor->suspendResume);
		if (status != ERROR_SUCCESS) failed = "PowerRegisterSuspendResumeNotification";
	}
	if (failed == NULL && powerHasSettings()) {
		const GUID *wanted[POWER_SETTING_COUNT] = {&powerSettingSource, &powerSettingCharge, NULL, NULL};
		if (monitor->reportsLid) wanted[2] = &powerSettingLid;
		if (monitor->reportsDisplay) wanted[3] = &powerSettingDisplay;
		for (int index = 0; index < POWER_SETTING_COUNT && failed == NULL; index++) {
			if (wanted[index] == NULL) continue;
			status = profile->registerSetting(wanted[index], POWER_NOTIFY_CALLBACK, (HANDLE)&subscription, &monitor->settings[index]);
			if (status != ERROR_SUCCESS) failed = "PowerSettingRegisterNotification";
		}
	}
	if (failed != NULL) {
		powerFailCode(error, failed, (unsigned long)status);
		powerUnregister(monitor);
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

void btrcPowerMonitorStop(BtrcPowerMonitor *monitor) {
	if (monitor == NULL) return;
	powerUnregister(monitor);
	btrcPowerQueueDestroy(&monitor->queue);
	free(monitor);
}
