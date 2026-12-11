/* Drives a PowerNative.h backend from the command line for
 * tests/unit/python/test_power.py.
 *
 *   hold KIND REASON   takes a wake lock (KIND 0 display, 1 system), prints
 *                      "held", waits for a line on stdin, releases it, prints
 *                      "released", waits for another line
 *   state              prints "source N", "percent N" and one "reports K N"
 *                      line per event kind, then starts and stops a monitor
 *                      and prints "monitor ok"
 *   queue              checks the event queue keeps the newest events in
 *                      order and prints "queue ok"
 */
#include "PowerNative.h"
#include "PowerQueue.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static void waitForLine(void) {
	char line[16];
	if (fgets(line, sizeof(line), stdin) == NULL) line[0] = 0;
}

static int hold(int kind, const char *reason) {
	char *error = NULL;
	BtrcWakeLock *lock = btrcWakeLockAcquire(kind, reason, &error);
	if (lock == NULL) {
		fprintf(stderr, "%s\n", error != NULL ? error : "no reason given");
		free(error);
		return 1;
	}
	puts("held");
	fflush(stdout);
	waitForLine();
	btrcWakeLockRelease(lock);
	puts("released");
	fflush(stdout);
	waitForLine();
	return 0;
}

static int state(void) {
	printf("source %d\npercent %d\n", btrcPowerSourceNow(), btrcPowerBatteryPercentNow());
	for (int kind = 0; kind < BTRC_POWER_EVENT_COUNT; kind++) printf("reports %d %d\n", kind, btrcPowerMonitorReports(kind));
	printf("reports %d %d\n", BTRC_POWER_EVENT_COUNT, btrcPowerMonitorReports(BTRC_POWER_EVENT_COUNT));
	for (int round = 0; round < 3; round++) {
		char *error = NULL;
		BtrcPowerMonitor *monitor = btrcPowerMonitorStart(&error);
		if (monitor == NULL) {
			fprintf(stderr, "%s\n", error != NULL ? error : "no reason given");
			free(error);
			return 1;
		}
		int kind = -1;
		int percent = -1;
		/* Nothing has happened to the machine's power, so nothing is queued. */
		if (round == 0 && btrcPowerMonitorNext(monitor, &kind, &percent) != 0) printf("early event %d %d\n", kind, percent);
		btrcPowerMonitorStop(monitor);
	}
	btrcPowerMonitorStop(NULL);
	btrcWakeLockRelease(NULL);
	puts("monitor ok");
	return 0;
}

static int queue(void) {
	BtrcPowerQueue events;
	btrcPowerQueueInit(&events);
	int kind = -1;
	int percent = -1;
	if (btrcPowerQueuePop(&events, &kind, &percent) != 0) return 1;
	int pushed = BTRC_POWER_QUEUE_SIZE + 6;
	for (int index = 0; index < pushed; index++) btrcPowerQueuePush(&events, index % BTRC_POWER_EVENT_COUNT, index);
	/* The six oldest were dropped; the rest come out in the order they went in. */
	for (int index = 6; index < pushed; index++) {
		if (btrcPowerQueuePop(&events, &kind, &percent) != 1 || kind != index % BTRC_POWER_EVENT_COUNT || percent != index) {
			fprintf(stderr, "event %d came out as kind %d percent %d\n", index, kind, percent);
			return 1;
		}
	}
	if (btrcPowerQueuePop(&events, &kind, &percent) != 0) return 1;
	btrcPowerQueueDestroy(&events);
	puts("queue ok");
	return 0;
}

int main(int argc, char **argv) {
	if (argc == 4 && strcmp(argv[1], "hold") == 0) return hold(atoi(argv[2]), argv[3]);
	if (argc == 2 && strcmp(argv[1], "state") == 0) return state();
	if (argc == 2 && strcmp(argv[1], "queue") == 0) return queue();
	return 2;
}
