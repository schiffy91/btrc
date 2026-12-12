#ifndef BTRC_REALTIME_WORKER_POOL_PLATFORM_H
#define BTRC_REALTIME_WORKER_POOL_PLATFORM_H

/* What each platform's file supplies to WorkerPool.c. One BtrcRealtimePlatform
 * belongs to one pool and holds its threads, its wait state and its workgroup.
 * Hooks marked realtime are called on the audio path and must not allocate,
 * lock or block; wake and wait are the only system calls there. */

#include <stdatomic.h>
#include <stdint.h>

typedef struct BtrcRealtimePlatform BtrcRealtimePlatform;

/* Control thread. Open returns null when it cannot allocate. */
BtrcRealtimePlatform *btrcRealtimePlatformOpen(int workers, long long periodNanoseconds);
void btrcRealtimePlatformClose(BtrcRealtimePlatform *platform);

/* Control thread: starts worker `index` (1 to workers) running `entry(argument)`;
 * returns 0 when the thread started. Join waits for it to return. */
int btrcRealtimePlatformStart(BtrcRealtimePlatform *platform, int index, void *(*entry)(void *), void *argument);
void btrcRealtimePlatformJoin(BtrcRealtimePlatform *platform, int index);

/* Worker thread, first and last: Begin names the thread and asks for realtime
 * scheduling for the pool's period (1 when the system granted it). */
int btrcRealtimePlatformWorkerBegin(BtrcRealtimePlatform *platform, int index);
void btrcRealtimePlatformWorkerEnd(BtrcRealtimePlatform *platform, int index);

/* Control thread, once every worker has begun: whatever the platform does for
 * the workers from outside (RealtimeKit on Linux, a performance hint session on
 * Android). `promoted[index - 1]` is 1 for each worker that is realtime and is
 * set for the ones this call promotes. */
void btrcRealtimePlatformAfterStart(BtrcRealtimePlatform *platform, int workers, int *promoted);

/* Worker thread, while idle and outside a run: joins the pool's workgroup if it
 * changed, and lets the platform do idle work (Android reports durations). */
void btrcRealtimePlatformWorkerIdle(BtrcRealtimePlatform *platform, int index);

/* Sleeps while `*word == expected`, at most `timeoutNanoseconds`; a spurious
 * return is allowed. Wake wakes up to `count` waiters (realtime). */
void btrcRealtimePlatformWait(BtrcRealtimePlatform *platform, _Atomic uint32_t *word, uint32_t expected, long long timeoutNanoseconds);
void btrcRealtimePlatformWake(BtrcRealtimePlatform *platform, _Atomic uint32_t *word, int count);

/* Worker thread, realtime, called at least every few dozen tasks or spins with
 * the current time: blocks for a moment when the thread has run too long
 * without sleeping for the system's realtime CPU-time limit (Linux's
 * RLIMIT_RTTIME). Elsewhere it does nothing. */
void btrcRealtimePlatformWorkerYield(BtrcRealtimePlatform *platform, long long now);

/* Worker thread, while idle: 0 once the system has taken the thread's realtime
 * scheduling away (Linux demotes a worker that overran RLIMIT_RTTIME's soft
 * limit), else 1. */
int btrcRealtimePlatformWorkerRealtime(BtrcRealtimePlatform *platform);

/* Control thread sleep, for polling. */
void btrcRealtimePlatformSleep(long long nanoseconds);

/* Workgroups, control thread. UseDevice returns 1 when the device has one;
 * UseInterval makes a work interval and the calling thread joins it. */
int btrcRealtimePlatformUseDevice(BtrcRealtimePlatform *platform, const char *deviceId);
int btrcRealtimePlatformUseInterval(BtrcRealtimePlatform *platform);
void btrcRealtimePlatformClearWorkgroup(BtrcRealtimePlatform *platform);
int btrcRealtimePlatformWorkgroupKind(BtrcRealtimePlatform *platform);

/* Realtime: one device period starts and ends. */
void btrcRealtimePlatformPeriodBegin(BtrcRealtimePlatform *platform, long long now);
void btrcRealtimePlatformPeriodEnd(BtrcRealtimePlatform *platform, long long now);

/* Any thread. Now is monotonic and realtime-safe. */
long long btrcRealtimePlatformNow(void);
int btrcRealtimePlatformPromoteCurrent(long long periodNanoseconds);
int btrcRealtimePlatformPerformanceCores(void);

#endif
