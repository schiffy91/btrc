/* Library.System.Power in the browser: the Screen Wake Lock API for a display
 * WakeLock, and the Battery Status API for the monitor, the source and the
 * charge. A browser without one of them reports what it would bring as
 * unsupported. There is no system lock, and a page is not told about sleep,
 * wake, the display or a lid.
 *
 * Both APIs answer through promises, which settle only when the program has
 * returned to the browser's event loop, so nothing here can wait for them.
 *
 * What a held WakeLock means: the page asks the browser for a screen wake
 * lock now, and again each time the page is shown and each time another
 * WakeLock is taken, for as long as one is held. The browser gives its lock
 * up whenever the page is hidden, and it may refuse a request (the page is
 * not visible, a permissions policy forbids it, the device is saving power).
 * A refusal arrives after btrcWakeLockAcquire has returned, so it is not
 * reported: the lock stays held, has no effect, and is asked for again as
 * above.
 *
 * The battery: navigator.getBattery() is asked once, when the program loads.
 * Until the browser has answered, the source is unknown and the charge is -1.
 * A browser reports a machine without a battery as fully charged on external
 * power, and so does this.
 *
 * Events wait in a queue of the newest 64 per monitor, kept in JavaScript,
 * in the kind + 256 * (percent + 1) form btrcPowerMonitorNext unpacks. */
#include "../PowerNative.h"

#include <emscripten.h>
#include <stdlib.h>
#include <string.h>

/* The state every function below shares, made on first use. */
EM_JS(void, btrcJsPowerInit, (void), {
	if (globalThis.__btrcPower) return;
	var p = {
		holders: 0,       // WakeLocks held
		sentinel: null,   // the browser's lock while it is granted
		pending: false,   // a request is unanswered
		watching: false,  // the visibilitychange listener is installed
		battery: null,    // the BatteryManager once the browser has answered
		batteryAsked: false,
		batteryRefused: false,
		source: 0,
		percent: -1,
		monitors: Object.create(null),
		nextMonitor: 1
	};
	p.hasWakeLock = function () {
		if (typeof navigator === "undefined" || typeof document === "undefined") return false;
		if (!navigator.wakeLock || typeof navigator.wakeLock.request !== "function") return false;
		// Chromium tells ahead of time when a permissions policy forbids the lock.
		var policy = document.featurePolicy;
		if (policy && typeof policy.allowsFeature === "function" && !policy.allowsFeature("screen-wake-lock")) return false;
		return true;
	};
	p.want = function () {
		if (p.holders <= 0 || p.sentinel || p.pending || document.visibilityState !== "visible") return;
		p.pending = true;
		var asked;
		try {
			asked = navigator.wakeLock.request("screen");
		} catch (error) {
			p.pending = false;
			return;
		}
		asked.then(function (sentinel) {
			p.pending = false;
			if (p.holders <= 0) {
				sentinel.release();
				return;
			}
			p.sentinel = sentinel;
			// The browser releases it when the page is hidden.
			sentinel.addEventListener("release", function () {
				if (p.sentinel === sentinel) p.sentinel = null;
			});
		}, function () {
			p.pending = false;
		});
	};
	p.hasBattery = function () {
		return typeof navigator !== "undefined" && typeof navigator.getBattery === "function" && !p.batteryRefused;
	};
	p.read = function () {
		var battery = p.battery;
		if (!battery) return;
		p.source = battery.charging ? 1 : 2;
		var level = Number(battery.level);
		p.percent = level >= 0 && level <= 1 ? Math.round(level * 100) : -1;
	};
	p.push = function (kind) {
		for (var id in p.monitors) {
			var queue = p.monitors[id];
			if (queue.length >= 64) queue.shift();
			queue.push(kind + 256 * (p.percent + 1));
		}
	};
	p.changed = function () {
		var source = p.source;
		var percent = p.percent;
		p.read();
		if (p.source !== source) p.push(p.source === 2 ? 6 : 7);
		if (p.percent !== percent && p.percent >= 0) p.push(8);
	};
	p.askBattery = function () {
		if (p.batteryAsked || !p.hasBattery()) return;
		p.batteryAsked = true;
		var asked;
		try {
			asked = navigator.getBattery();
		} catch (error) {
			p.batteryRefused = true;
			return;
		}
		asked.then(function (battery) {
			p.battery = battery;
			p.read();
			battery.addEventListener("chargingchange", p.changed);
			battery.addEventListener("levelchange", p.changed);
		}, function () {
			p.batteryRefused = true;
		});
	};
	globalThis.__btrcPower = p;
})

EM_JS(void, btrcJsPowerAskBattery, (void), {
	globalThis.__btrcPower.askBattery();
})

EM_JS(int, btrcJsPowerHasWakeLock, (void), {
	return globalThis.__btrcPower.hasWakeLock() ? 1 : 0;
})

EM_JS(void, btrcJsPowerHold, (void), {
	var p = globalThis.__btrcPower;
	p.holders++;
	if (!p.watching) {
		p.watching = true;
		document.addEventListener("visibilitychange", p.want);
	}
	p.want();
})

EM_JS(void, btrcJsPowerDrop, (void), {
	var p = globalThis.__btrcPower;
	if (p.holders <= 0) return;
	p.holders--;
	if (p.holders > 0) return;
	var sentinel = p.sentinel;
	p.sentinel = null;
	if (sentinel) sentinel.release();
})

EM_JS(int, btrcJsPowerHasBattery, (void), {
	return globalThis.__btrcPower.hasBattery() ? 1 : 0;
})

EM_JS(int, btrcJsPowerSource, (void), {
	var p = globalThis.__btrcPower;
	p.read();
	return p.source;
})

EM_JS(int, btrcJsPowerPercent, (void), {
	var p = globalThis.__btrcPower;
	p.read();
	return p.percent;
})

EM_JS(int, btrcJsPowerMonitorOpen, (void), {
	var p = globalThis.__btrcPower;
	var id = p.nextMonitor++;
	p.monitors[id] = [];
	return id;
})

EM_JS(int, btrcJsPowerMonitorNext, (int id), {
	var queue = globalThis.__btrcPower.monitors[id];
	return queue && queue.length > 0 ? queue.shift() : -1;
})

EM_JS(void, btrcJsPowerMonitorClose, (int id), {
	delete globalThis.__btrcPower.monitors[id];
})

/* The battery is asked for as the program loads, so the answer is there by
 * the time a program that has been through the event loop wants it. */
__attribute__((constructor)) static void powerBegin(void) {
	btrcJsPowerInit();
	btrcJsPowerAskBattery();
}

static void powerFail(char **error, const char *text) {
	if (error == NULL) return;
	size_t length = strlen(text);
	char *copy = (char *)malloc(length + 1u);
	if (copy != NULL) memcpy(copy, text, length + 1u);
	*error = copy;
}

/* --- WakeLock --- */

struct BtrcWakeLock {
	int kind;
};

int btrcWakeLockSupported(int kind) {
	btrcJsPowerInit();
	return kind == BTRC_WAKE_LOCK_DISPLAY && btrcJsPowerHasWakeLock() != 0;
}

BtrcWakeLock *btrcWakeLockAcquire(int kind, const char *reason, char **error) {
	(void)reason; /* a browser shows no list of who holds the screen on */
	if (error != NULL) *error = NULL;
	if (!btrcWakeLockSupported(kind)) {
		powerFail(error, kind == BTRC_WAKE_LOCK_DISPLAY ? "the browser has no Screen Wake Lock API for this page" : "a browser has no such kind of wake lock");
		return NULL;
	}
	BtrcWakeLock *lock = (BtrcWakeLock *)calloc(1u, sizeof(*lock));
	if (lock == NULL) {
		powerFail(error, "out of memory");
		return NULL;
	}
	lock->kind = kind;
	btrcJsPowerHold();
	return lock;
}

void btrcWakeLockRelease(BtrcWakeLock *lock) {
	if (lock == NULL) return;
	btrcJsPowerDrop();
	free(lock);
}

/* --- Power source --- */

int btrcPowerSourceNow(void) {
	btrcJsPowerInit();
	btrcJsPowerAskBattery();
	return btrcJsPowerSource();
}

int btrcPowerBatteryPercentNow(void) {
	btrcJsPowerInit();
	btrcJsPowerAskBattery();
	return btrcJsPowerPercent();
}

/* --- Monitor --- */

int btrcPowerMonitorReports(int kind) {
	if (kind != BTRC_POWER_EVENT_ON_BATTERY && kind != BTRC_POWER_EVENT_ON_EXTERNAL_POWER && kind != BTRC_POWER_EVENT_BATTERY_LEVEL) return 0;
	btrcJsPowerInit();
	return btrcJsPowerHasBattery();
}

struct BtrcPowerMonitor {
	int id;
};

BtrcPowerMonitor *btrcPowerMonitorStart(char **error) {
	if (error != NULL) *error = NULL;
	BtrcPowerMonitor *monitor = (BtrcPowerMonitor *)calloc(1u, sizeof(*monitor));
	if (monitor == NULL) {
		powerFail(error, "out of memory");
		return NULL;
	}
	btrcJsPowerInit();
	btrcJsPowerAskBattery();
	monitor->id = btrcJsPowerMonitorOpen();
	return monitor;
}

int btrcPowerMonitorNext(BtrcPowerMonitor *monitor, int *kind, int *batteryPercent) {
	if (monitor == NULL) return 0;
	int packed = btrcJsPowerMonitorNext(monitor->id);
	if (packed < 0) return 0;
	if (kind != NULL) *kind = packed % 256;
	if (batteryPercent != NULL) *batteryPercent = packed / 256 - 1;
	return 1;
}

void btrcPowerMonitorStop(BtrcPowerMonitor *monitor) {
	if (monitor == NULL) return;
	btrcJsPowerMonitorClose(monitor->id);
	free(monitor);
}
