#ifndef BTRC_STDLIB_INTEROP_CALLBACK_H
#define BTRC_STDLIB_INTEROP_CALLBACK_H

#include <pthread.h>
#include <sched.h>
#include <time.h>

static inline void btrcCallbackSleepMicros(unsigned int micros) {
	struct timespec delay;
	delay.tv_sec = (time_t)(micros / 1000000u);
	delay.tv_nsec = (long)((micros % 1000000u) * 1000u);
	nanosleep(&delay, NULL);
}

#endif
