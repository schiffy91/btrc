/* Library.System.Power on Android: the native half. SystemPower.java, beside
 * this file, is the other.
 *
 * Everything here needs the application's Context: the keep-screen-on flag
 * belongs to an activity's window, a partial wake lock comes from
 * PowerManager, and the battery and the screen are told through broadcasts.
 * Native code cannot reach a Context by itself, and a broadcast receiver has
 * to be a Java class. So the app packages SystemPower.java and its activity
 * calls dev.btrc.power.SystemPower.install(context), as it does for the
 * stdlib's other Java classes. Until then nothing is supported: no lock kind,
 * no event kind, an unknown source and an unknown charge.
 *
 * Installed, a display lock keeps the screen on while one of the app's
 * activities shows, and needs an activity to exist. A system lock is a partial
 * wake lock, which needs the WAKE_LOCK permission in the app's manifest; the
 * acquire fails with that reason when it is missing. The monitor reports the
 * display turning off and on (ACTION_SCREEN_OFF and ACTION_SCREEN_ON), the
 * power source (ACTION_POWER_DISCONNECTED and ACTION_POWER_CONNECTED) and the
 * charge (ACTION_BATTERY_CHANGED). Android does not tell an app when the
 * device suspends or wakes, and a lid has no broadcast.
 *
 * Java calls arrive on the main thread; the functions of PowerNative.h run on
 * whatever thread calls them and attach it to the VM for the call. */
#include "../PowerNative.h"
#include "../PowerQueue.h"

#include <jni.h>
#include <pthread.h>
#include <stdlib.h>
#include <string.h>

static void powerFail(char **error, const char *text) {
	if (error == NULL) return;
	size_t length = strlen(text);
	char *copy = (char *)malloc(length + 1u);
	if (copy != NULL) memcpy(copy, text, length + 1u);
	*error = copy;
}

/* --- SystemPower.java --- */

/* The static methods of SystemPower this file calls. */
enum {
	POWER_INSTALLED,
	POWER_CAN_HOLD_SCREEN,
	POWER_HOLD_SCREEN,
	POWER_DROP_SCREEN,
	POWER_HOLD_SYSTEM,
	POWER_DROP_SYSTEM,
	POWER_SOURCE,
	POWER_PERCENT,
	POWER_WATCH,
	POWER_UNWATCH,
	POWER_METHOD_COUNT
};

static const char *const powerMethodNames[POWER_METHOD_COUNT] = {"installed", "canHoldScreen", "holdScreen", "dropScreen", "holdSystem", "dropSystem", "source", "percent", "watch", "unwatch"};
static const char *const powerMethodTypes[POWER_METHOD_COUNT] = {"()Z", "()Z", "()Z", "()V", "([B[Ljava/lang/Object;)[B", "(Ljava/lang/Object;)V", "()I", "()I", "()Z", "()V"};

typedef struct {
	JavaVM *machine;
	jclass host; /* dev.btrc.power.SystemPower, a global reference; NULL until installed */
	jmethodID methods[POWER_METHOD_COUNT];
} PowerJava;

/* Guards powerJava and powerLive. It is never held across a call into Java. */
static pthread_mutex_t powerLock = PTHREAD_MUTEX_INITIALIZER;
static PowerJava powerJava;
static BtrcPowerMonitor *powerLive;

JNIEXPORT void JNICALL Java_dev_btrc_power_SystemPower_nativeInstall(JNIEnv *env, jclass type);
JNIEXPORT void JNICALL Java_dev_btrc_power_SystemPower_nativeEvent(JNIEnv *env, jclass type, jint kind, jint percent);

JNIEXPORT void JNICALL Java_dev_btrc_power_SystemPower_nativeInstall(JNIEnv *env, jclass type) {
	PowerJava found;
	memset(&found, 0, sizeof(found));
	/* A class that is not the one beside this file leaves the package uninstalled; the failed lookup's error stays Java's to throw. */
	for (int index = 0; index < POWER_METHOD_COUNT; index++) {
		found.methods[index] = (*env)->GetStaticMethodID(env, type, powerMethodNames[index], powerMethodTypes[index]);
		if (found.methods[index] == NULL) return;
	}
	if ((*env)->GetJavaVM(env, &found.machine) != JNI_OK) return;
	pthread_mutex_lock(&powerLock);
	if (powerJava.host == NULL) {
		found.host = (jclass)(*env)->NewGlobalRef(env, type);
		if (found.host != NULL) powerJava = found;
	}
	pthread_mutex_unlock(&powerLock);
}

typedef struct {
	PowerJava java;
	JNIEnv *env;
	int attached;
} PowerCall;

/* Readies the calling thread to call SystemPower. Returns 0 when it is not
 * installed or the thread cannot enter the VM; then there is nothing to leave. */
static int powerEnter(PowerCall *call) {
	memset(call, 0, sizeof(*call));
	pthread_mutex_lock(&powerLock);
	call->java = powerJava;
	pthread_mutex_unlock(&powerLock);
	if (call->java.host == NULL) return 0;
	JavaVM *machine = call->java.machine;
	jint status = (*machine)->GetEnv(machine, (void **)&call->env, JNI_VERSION_1_6);
	if (status == JNI_EDETACHED) {
		status = (*machine)->AttachCurrentThread(machine, &call->env, NULL);
		call->attached = status == JNI_OK;
	}
	if (status != JNI_OK || call->env == NULL) return 0;
	if ((*call->env)->PushLocalFrame(call->env, 8) != JNI_OK) {
		(*call->env)->ExceptionClear(call->env);
		if (call->attached) (void)(*machine)->DetachCurrentThread(machine);
		return 0;
	}
	return 1;
}

/* Ends a call. Returns 0 when Java threw, with the exception cleared. */
static int powerLeave(PowerCall *call) {
	JNIEnv *env = call->env;
	int clean = !(*env)->ExceptionCheck(env);
	if (!clean) (*env)->ExceptionClear(env);
	(void)(*env)->PopLocalFrame(env, NULL);
	if (call->attached) (void)(*call->java.machine)->DetachCurrentThread(call->java.machine);
	return clean;
}

/* A static method of SystemPower that takes nothing and answers a boolean; 0 when not installed. */
static int powerAsk(int method) {
	PowerCall call;
	if (!powerEnter(&call)) return 0;
	jboolean answer = (*call.env)->CallStaticBooleanMethod(call.env, call.java.host, call.java.methods[method]);
	return powerLeave(&call) && answer == JNI_TRUE;
}

/* A static method of SystemPower that takes nothing and answers an int; `otherwise` when not installed. */
static int powerNumber(int method, int otherwise) {
	PowerCall call;
	if (!powerEnter(&call)) return otherwise;
	jint answer = (*call.env)->CallStaticIntMethod(call.env, call.java.host, call.java.methods[method]);
	return powerLeave(&call) ? (int)answer : otherwise;
}

/* A static method of SystemPower that takes and answers nothing. */
static void powerTell(int method) {
	PowerCall call;
	if (!powerEnter(&call)) return;
	(*call.env)->CallStaticVoidMethod(call.env, call.java.host, call.java.methods[method]);
	(void)powerLeave(&call);
}

/* --- WakeLock --- */

struct BtrcWakeLock {
	int kind;
	jobject held; /* the PowerManager.WakeLock of a system lock, a global reference */
};

int btrcWakeLockSupported(int kind) {
	if (kind == BTRC_WAKE_LOCK_DISPLAY) return powerAsk(POWER_CAN_HOLD_SCREEN);
	if (kind == BTRC_WAKE_LOCK_SYSTEM) return powerAsk(POWER_INSTALLED);
	return 0;
}

/* Takes the partial wake lock. Returns its global reference, or NULL with `*error` set. */
static jobject powerHoldSystem(const char *reason, char **error) {
	PowerCall call;
	if (!powerEnter(&call)) {
		powerFail(error, "the app has not installed dev.btrc.power.SystemPower");
		return NULL;
	}
	JNIEnv *env = call.env;
	jobject held = NULL;
	char *problem = NULL;
	size_t length = strlen(reason);
	jclass objects = (*env)->FindClass(env, "java/lang/Object");
	jobjectArray result = objects != NULL ? (*env)->NewObjectArray(env, 1, objects, NULL) : NULL;
	jbyteArray text = result != NULL && length <= 0x7fffffffu ? (*env)->NewByteArray(env, (jsize)length) : NULL;
	if (text != NULL) {
		/* The reason crosses as UTF-8 bytes: JNI's own strings are a different encoding. */
		(*env)->SetByteArrayRegion(env, text, 0, (jsize)length, (const jbyte *)reason);
		jbyteArray refusal = (jbyteArray)(*env)->CallStaticObjectMethod(env, call.java.host, call.java.methods[POWER_HOLD_SYSTEM], text, result);
		if (!(*env)->ExceptionCheck(env)) {
			if (refusal != NULL) {
				jsize size = (*env)->GetArrayLength(env, refusal);
				problem = (char *)calloc((size_t)size + 1u, 1u);
				if (problem != NULL) (*env)->GetByteArrayRegion(env, refusal, 0, size, (jbyte *)problem);
			} else {
				jobject lock = (*env)->GetObjectArrayElement(env, result, 0);
				if (lock != NULL) held = (*env)->NewGlobalRef(env, lock);
			}
		}
	}
	int clean = powerLeave(&call);
	if (held == NULL && error != NULL) {
		if (problem != NULL) {
			*error = problem;
			problem = NULL;
		} else {
			powerFail(error, clean ? "PowerManager gave no wake lock" : "taking the wake lock threw in Java");
		}
	}
	free(problem);
	return held;
}

BtrcWakeLock *btrcWakeLockAcquire(int kind, const char *reason, char **error) {
	if (error != NULL) *error = NULL;
	if (kind != BTRC_WAKE_LOCK_DISPLAY && kind != BTRC_WAKE_LOCK_SYSTEM) {
		powerFail(error, "no such kind of wake lock");
		return NULL;
	}
	BtrcWakeLock *lock = (BtrcWakeLock *)calloc(1u, sizeof(*lock));
	if (lock == NULL) {
		powerFail(error, "out of memory");
		return NULL;
	}
	lock->kind = kind;
	if (kind == BTRC_WAKE_LOCK_DISPLAY) {
		if (!powerAsk(POWER_HOLD_SCREEN)) {
			powerFail(error, "the app has no activity to keep the screen on for, or has not installed dev.btrc.power.SystemPower");
			free(lock);
			return NULL;
		}
		return lock;
	}
	lock->held = powerHoldSystem(reason != NULL ? reason : "", error);
	if (lock->held == NULL) {
		free(lock);
		return NULL;
	}
	return lock;
}

void btrcWakeLockRelease(BtrcWakeLock *lock) {
	if (lock == NULL) return;
	if (lock->kind == BTRC_WAKE_LOCK_DISPLAY) {
		powerTell(POWER_DROP_SCREEN);
	} else {
		PowerCall call;
		if (powerEnter(&call)) {
			(*call.env)->CallStaticVoidMethod(call.env, call.java.host, call.java.methods[POWER_DROP_SYSTEM], lock->held);
			if ((*call.env)->ExceptionCheck(call.env)) (*call.env)->ExceptionClear(call.env);
			(*call.env)->DeleteGlobalRef(call.env, lock->held);
			(void)powerLeave(&call);
		}
	}
	free(lock);
}

/* --- Power source --- */

int btrcPowerSourceNow(void) {
	int source = powerNumber(POWER_SOURCE, BTRC_POWER_SOURCE_UNKNOWN);
	return source == BTRC_POWER_SOURCE_EXTERNAL || source == BTRC_POWER_SOURCE_BATTERY ? source : BTRC_POWER_SOURCE_UNKNOWN;
}

int btrcPowerBatteryPercentNow(void) {
	int percent = powerNumber(POWER_PERCENT, -1);
	return percent < 0 || percent > 100 ? -1 : percent;
}

/* --- Monitor --- */

int btrcPowerMonitorReports(int kind) {
	switch (kind) {
	case BTRC_POWER_EVENT_DISPLAY_OFF:
	case BTRC_POWER_EVENT_DISPLAY_ON:
	case BTRC_POWER_EVENT_ON_BATTERY:
	case BTRC_POWER_EVENT_ON_EXTERNAL_POWER:
	case BTRC_POWER_EVENT_BATTERY_LEVEL:
		return powerAsk(POWER_INSTALLED);
	default:
		return 0;
	}
}

struct BtrcPowerMonitor {
	BtrcPowerQueue queue;
	BtrcPowerMonitor *next; /* in powerLive */
	int watching;           /* SystemPower.watch() answered true */
};

/* The receiver's report, on the main thread. A broadcast that was on its way
 * when the last monitor stopped finds no monitor to tell. */
JNIEXPORT void JNICALL Java_dev_btrc_power_SystemPower_nativeEvent(JNIEnv *env, jclass type, jint kind, jint percent) {
	(void)env;
	(void)type;
	if (kind < 0 || kind >= BTRC_POWER_EVENT_COUNT) return;
	int charge = percent < 0 || percent > 100 ? -1 : (int)percent;
	pthread_mutex_lock(&powerLock);
	for (BtrcPowerMonitor *monitor = powerLive; monitor != NULL; monitor = monitor->next) btrcPowerQueuePush(&monitor->queue, (int)kind, charge);
	pthread_mutex_unlock(&powerLock);
}

BtrcPowerMonitor *btrcPowerMonitorStart(char **error) {
	if (error != NULL) *error = NULL;
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)calloc(1u, sizeof(*monitor));
	if (monitor == NULL) {
		powerFail(error, "out of memory");
		return NULL;
	}
	btrcPowerQueueInit(&monitor->queue);
	pthread_mutex_lock(&powerLock);
	monitor->next = powerLive;
	powerLive = monitor;
	pthread_mutex_unlock(&powerLock);
	monitor->watching = powerAsk(POWER_WATCH);
	return monitor;
}

int btrcPowerMonitorNext(BtrcPowerMonitor *monitor, int *kind, int *batteryPercent) {
	if (monitor == NULL) return 0;
	return btrcPowerQueuePop(&monitor->queue, kind, batteryPercent);
}

void btrcPowerMonitorStop(BtrcPowerMonitor *monitor) {
	if (monitor == NULL) return;
	if (monitor->watching) powerTell(POWER_UNWATCH);
	pthread_mutex_lock(&powerLock);
	for (BtrcPowerMonitor **link = &powerLive; *link != NULL; link = &(*link)->next) {
		if (*link == monitor) {
			*link = monitor->next;
			break;
		}
	}
	pthread_mutex_unlock(&powerLock);
	btrcPowerQueueDestroy(&monitor->queue);
	free(monitor);
}
