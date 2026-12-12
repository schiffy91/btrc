/* The worker pool on macOS and iOS.
 *
 * Each worker takes the Mach time-constraint policy CoreAudio gives its own IO
 * thread, sized to the pool's period: computation is three quarters of the
 * period and the constraint is the whole period. Idle workers sleep in
 * os_sync_wait_on_address (macOS 14.4 and iOS 17.4 or later, looked up at run
 * time) or, before those, on a Mach semaphore.
 *
 * Apple silicon schedules threads that share an audio deadline together only
 * when they are in the device IO thread's os_workgroup. On macOS the pool can
 * join the workgroup of a CoreAudio device; on both systems it can make its own
 * audio work interval, which the thread that calls the runs joins and brackets
 * each period with. Workers join a new workgroup the next time they are idle.
 * A replaced workgroup is released only when the pool closes, because a worker
 * may still be joining it. */

#include "../Native/WorkerPool.h"
#include "../Native/WorkerPoolPlatform.h"

#include <TargetConditionals.h>
#include <dlfcn.h>
#include <errno.h>
#include <limits.h>
#include <mach/mach.h>
#include <mach/mach_time.h>
#include <mach/semaphore.h>
#include <mach/thread_policy.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/sysctl.h>
#include <time.h>

#include <AudioToolbox/AudioWorkInterval.h>
#include <os/workgroup.h>
#if TARGET_OS_OSX
#include <CoreAudio/CoreAudio.h>
#endif

#define RETIRED_WORKGROUPS 16

typedef int (*AddressWait)(void *address, uint64_t value, size_t size, uint32_t flags, uint32_t clock, uint64_t timeout);
typedef int (*AddressWake)(void *address, size_t size, uint32_t flags);

/* What one worker joined. */
typedef struct WorkerJoin {
    os_workgroup_t workgroup;
    os_workgroup_join_token_s token;
    int generation;
} WorkerJoin;

struct BtrcRealtimePlatform {
    int workers;
    long long periodNanoseconds;
    uint64_t periodTicks;
    pthread_t *threads;
    int *started;
    WorkerJoin *joins;
    semaphore_t semaphore;
    int hasSemaphore;
    AddressWait addressWait;
    AddressWake addressWake;
    AddressWake addressWakeAll;
    _Atomic(os_workgroup_t) workgroup;
    _Atomic int workgroupGeneration;
    int workgroupKind;
    os_workgroup_t retired[RETIRED_WORKGROUPS];
    int retiredCount;
    /* The interval the calling thread joined, and its token. */
    os_workgroup_t intervalJoined;
    os_workgroup_join_token_s intervalToken;
};

long long btrcRealtimePlatformNow(void) { return (long long)clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

void btrcRealtimePlatformSleep(long long nanoseconds) {
    if (nanoseconds <= 0) { return; }
    struct timespec nap = {(time_t)(nanoseconds / 1000000000LL), (long)(nanoseconds % 1000000000LL)};
    while (nanosleep(&nap, &nap) != 0 && errno == EINTR) {}
}

static uint64_t nanosecondsToTicks(long long nanoseconds) {
    mach_timebase_info_data_t timebase;
    if (mach_timebase_info(&timebase) != KERN_SUCCESS || timebase.numer == 0u) { return 0u; }
    return (uint64_t)((double)nanoseconds * (double)timebase.denom / (double)timebase.numer);
}

int btrcRealtimePlatformPromoteCurrent(long long periodNanoseconds) {
    long long period = periodNanoseconds > 0 ? periodNanoseconds : 2666667LL;
    if (period < 500000LL) { period = 500000LL; }
    if (period > 50000000LL) { period = 50000000LL; }
    long long computation = period - period / 4;
    thread_time_constraint_policy_data_t policy;
    policy.period = (uint32_t)nanosecondsToTicks(period);
    policy.computation = (uint32_t)nanosecondsToTicks(computation);
    policy.constraint = (uint32_t)nanosecondsToTicks(period);
    policy.preemptible = 1;
    if (policy.period == 0u) { return 0; }
    mach_port_t thread = pthread_mach_thread_np(pthread_self());
    kern_return_t result =
        thread_policy_set(thread, THREAD_TIME_CONSTRAINT_POLICY, (thread_policy_t)&policy, THREAD_TIME_CONSTRAINT_POLICY_COUNT);
    return result == KERN_SUCCESS ? 1 : 0;
}

int btrcRealtimePlatformPerformanceCores(void) {
    int count = 0;
    size_t length = sizeof count;
    if (sysctlbyname("hw.perflevel0.physicalcpu", &count, &length, NULL, 0) == 0 && count > 0) { return count; }
    length = sizeof count;
    if (sysctlbyname("hw.physicalcpu", &count, &length, NULL, 0) == 0 && count > 0) { return count; }
    return 1;
}

BtrcRealtimePlatform *btrcRealtimePlatformOpen(int workers, long long periodNanoseconds) {
    BtrcRealtimePlatform *platform = calloc(1, sizeof *platform);
    if (platform == NULL) { return NULL; }
    size_t slots = workers > 0 ? (size_t)workers : 1u;
    platform->threads = calloc(slots, sizeof(pthread_t));
    platform->started = calloc(slots, sizeof(int));
    platform->joins = calloc(slots, sizeof(WorkerJoin));
    if (platform->threads == NULL || platform->started == NULL || platform->joins == NULL) {
        btrcRealtimePlatformClose(platform);
        return NULL;
    }
    platform->workers = workers;
    platform->periodNanoseconds = periodNanoseconds;
    platform->periodTicks = nanosecondsToTicks(periodNanoseconds);
    atomic_init(&platform->workgroup, (os_workgroup_t)NULL);
    atomic_init(&platform->workgroupGeneration, 0);
    /* dlsym returns an object pointer; ISO C has no cast from it to a function
     * pointer, so the bits are copied. */
    void *wait = dlsym(RTLD_DEFAULT, "os_sync_wait_on_address_with_timeout");
    void *wake = dlsym(RTLD_DEFAULT, "os_sync_wake_by_address_any");
    void *wakeAll = dlsym(RTLD_DEFAULT, "os_sync_wake_by_address_all");
    if (wait != NULL && wake != NULL && wakeAll != NULL) {
        memcpy(&platform->addressWait, &wait, sizeof platform->addressWait);
        memcpy(&platform->addressWake, &wake, sizeof platform->addressWake);
        memcpy(&platform->addressWakeAll, &wakeAll, sizeof platform->addressWakeAll);
    } else if (semaphore_create(mach_task_self(), &platform->semaphore, SYNC_POLICY_FIFO, 0) == KERN_SUCCESS) {
        platform->hasSemaphore = 1;
    } else {
        btrcRealtimePlatformClose(platform);
        return NULL;
    }
    return platform;
}

void btrcRealtimePlatformClose(BtrcRealtimePlatform *platform) {
    if (platform == NULL) { return; }
    btrcRealtimePlatformClearWorkgroup(platform);
    for (int i = 0; i < platform->retiredCount && i < RETIRED_WORKGROUPS; i++) {
        if (platform->retired[i] != NULL) { os_release(platform->retired[i]); }
    }
    if (platform->hasSemaphore) { semaphore_destroy(mach_task_self(), platform->semaphore); }
    free(platform->threads);
    free(platform->started);
    free(platform->joins);
    free(platform);
}

int btrcRealtimePlatformStart(BtrcRealtimePlatform *platform, int index, void *(*entry)(void *), void *argument) {
    if (index < 1 || index > platform->workers) { return -1; }
    if (pthread_create(&platform->threads[index - 1], NULL, entry, argument) != 0) { return -1; }
    platform->started[index - 1] = 1;
    return 0;
}

void btrcRealtimePlatformJoin(BtrcRealtimePlatform *platform, int index) {
    if (index < 1 || index > platform->workers || !platform->started[index - 1]) { return; }
    pthread_join(platform->threads[index - 1], NULL);
    platform->started[index - 1] = 0;
}

int btrcRealtimePlatformWorkerBegin(BtrcRealtimePlatform *platform, int index) {
    char name[32];
    snprintf(name, sizeof name, "btrc.realtime.%d", index);
    pthread_setname_np(name);
    return btrcRealtimePlatformPromoteCurrent(platform->periodNanoseconds);
}

static void leaveJoined(WorkerJoin *join) {
    if (join->workgroup != NULL) {
        os_workgroup_leave(join->workgroup, &join->token);
        os_release(join->workgroup);
        join->workgroup = NULL;
    }
}

void btrcRealtimePlatformWorkerEnd(BtrcRealtimePlatform *platform, int index) {
    leaveJoined(&platform->joins[index - 1]);
}

void btrcRealtimePlatformAfterStart(BtrcRealtimePlatform *platform, int workers, int *promoted) {
    (void)platform;
    (void)workers;
    (void)promoted;
}

void btrcRealtimePlatformWorkerIdle(BtrcRealtimePlatform *platform, int index) {
    WorkerJoin *join = &platform->joins[index - 1];
    int generation = atomic_load_explicit(&platform->workgroupGeneration, memory_order_acquire);
    if (generation == join->generation) { return; }
    leaveJoined(join);
    os_workgroup_t workgroup = atomic_load_explicit(&platform->workgroup, memory_order_acquire);
    if (workgroup != NULL) {
        os_retain(workgroup);
        if (os_workgroup_join(workgroup, &join->token) == 0) {
            join->workgroup = workgroup;
        } else {
            os_release(workgroup);
        }
    }
    join->generation = generation;
}

void btrcRealtimePlatformWait(BtrcRealtimePlatform *platform, _Atomic uint32_t *word, uint32_t expected, long long timeoutNanoseconds) {
    if (platform->addressWait != NULL) {
        platform->addressWait((void *)word, expected, sizeof(uint32_t), 0u, (uint32_t)OS_CLOCK_MACH_ABSOLUTE_TIME, (uint64_t)timeoutNanoseconds);
        return;
    }
    if (atomic_load_explicit(word, memory_order_acquire) != expected) { return; }
    mach_timespec_t limit = {(unsigned int)(timeoutNanoseconds / 1000000000LL), (clock_res_t)(timeoutNanoseconds % 1000000000LL)};
    semaphore_timedwait(platform->semaphore, limit);
}

void btrcRealtimePlatformWorkerYield(BtrcRealtimePlatform *platform, long long now) {
    (void)platform;
    (void)now;
}

int btrcRealtimePlatformWorkerRealtime(BtrcRealtimePlatform *platform) {
    (void)platform;
    return 1;
}

void btrcRealtimePlatformWake(BtrcRealtimePlatform *platform, _Atomic uint32_t *word, int count) {
    if (platform->addressWait != NULL) {
        if (count >= platform->workers) {
            platform->addressWakeAll((void *)word, sizeof(uint32_t), 0u);
        } else {
            for (int i = 0; i < count; i++) { platform->addressWake((void *)word, sizeof(uint32_t), 0u); }
        }
        return;
    }
    int signals = count < platform->workers ? count : platform->workers;
    for (int i = 0; i < signals; i++) { semaphore_signal(platform->semaphore); }
}

/* Publishes a new workgroup; the old one is kept until the pool closes. */
static void replaceWorkgroup(BtrcRealtimePlatform *platform, os_workgroup_t workgroup, int kind) {
    os_workgroup_t old = atomic_exchange_explicit(&platform->workgroup, workgroup, memory_order_acq_rel);
    if (old != NULL) {
        int at = platform->retiredCount % RETIRED_WORKGROUPS;
        if (platform->retiredCount >= RETIRED_WORKGROUPS && platform->retired[at] != NULL) { os_release(platform->retired[at]); }
        platform->retired[at] = old;
        platform->retiredCount++;
    }
    platform->workgroupKind = workgroup != NULL ? kind : BTRC_REALTIME_WORKGROUP_NONE;
    atomic_fetch_add_explicit(&platform->workgroupGeneration, 1, memory_order_acq_rel);
}

#if TARGET_OS_OSX
/* The duplex aggregate the stdlib's CoreAudio backend makes for this process
 * (its UID starts with "org.btrc.private.coreaudio."). Aggregates it makes are
 * private, so only this process's are listed. */
static AudioObjectID privateDuplexDevice(void) {
    AudioObjectPropertyAddress list = {kAudioHardwarePropertyDevices, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
    UInt32 bytes = 0u;
    if (AudioObjectGetPropertyDataSize(kAudioObjectSystemObject, &list, 0, NULL, &bytes) != noErr || bytes == 0u) {
        return kAudioObjectUnknown;
    }
    AudioObjectID devices[256];
    if (bytes > (UInt32)sizeof devices) { bytes = (UInt32)sizeof devices; }
    if (AudioObjectGetPropertyData(kAudioObjectSystemObject, &list, 0, NULL, &bytes, devices) != noErr) { return kAudioObjectUnknown; }
    UInt32 count = bytes / (UInt32)sizeof(AudioObjectID);
    for (UInt32 i = 0; i < count; i++) {
        AudioObjectPropertyAddress uidAddress = {kAudioDevicePropertyDeviceUID, kAudioObjectPropertyScopeGlobal, kAudioObjectPropertyElementMain};
        CFStringRef uid = NULL;
        UInt32 size = (UInt32)sizeof uid;
        if (AudioObjectGetPropertyData(devices[i], &uidAddress, 0, NULL, &size, &uid) != noErr || uid == NULL) { continue; }
        char text[160];
        int match = CFStringGetCString(uid, text, (CFIndex)sizeof text, kCFStringEncodingUTF8) &&
                    strncmp(text, "org.btrc.private.coreaudio.", 27) == 0;
        CFRelease(uid);
        if (match) { return devices[i]; }
    }
    return kAudioObjectUnknown;
}
#endif

int btrcRealtimePlatformUseDevice(BtrcRealtimePlatform *platform, const char *deviceId) {
#if TARGET_OS_OSX
    AudioObjectID device = privateDuplexDevice();
    UInt32 size = (UInt32)sizeof device;
    if (device == kAudioObjectUnknown && deviceId != NULL && deviceId[0] != '\0') {
        CFStringRef uid = CFStringCreateWithCString(kCFAllocatorDefault, deviceId, kCFStringEncodingUTF8);
        if (uid != NULL) {
            AudioObjectPropertyAddress translate = {kAudioHardwarePropertyTranslateUIDToDevice, kAudioObjectPropertyScopeGlobal,
                                                    kAudioObjectPropertyElementMain};
            if (AudioObjectGetPropertyData(kAudioObjectSystemObject, &translate, (UInt32)sizeof uid, &uid, &size, &device) != noErr) {
                device = kAudioObjectUnknown;
            }
            CFRelease(uid);
        }
    }
    if (device == kAudioObjectUnknown) {
        AudioObjectPropertyAddress defaultOutput = {kAudioHardwarePropertyDefaultOutputDevice, kAudioObjectPropertyScopeGlobal,
                                                    kAudioObjectPropertyElementMain};
        size = (UInt32)sizeof device;
        if (AudioObjectGetPropertyData(kAudioObjectSystemObject, &defaultOutput, 0, NULL, &size, &device) != noErr) {
            device = kAudioObjectUnknown;
        }
    }
    os_workgroup_t workgroup = NULL;
    if (device != kAudioObjectUnknown) {
        AudioObjectPropertyAddress address = {kAudioDevicePropertyIOThreadOSWorkgroup, kAudioObjectPropertyScopeGlobal,
                                              kAudioObjectPropertyElementMain};
        size = (UInt32)sizeof workgroup;
        if (AudioObjectGetPropertyData(device, &address, 0, NULL, &size, &workgroup) != noErr) { workgroup = NULL; }
    }
    replaceWorkgroup(platform, workgroup, BTRC_REALTIME_WORKGROUP_DEVICE);
    return workgroup != NULL ? 1 : 0;
#else
    (void)platform;
    (void)deviceId;
    return 0;
#endif
}

int btrcRealtimePlatformUseInterval(BtrcRealtimePlatform *platform) {
    os_workgroup_interval_t interval = AudioWorkIntervalCreate("btrc.realtime", OS_CLOCK_MACH_ABSOLUTE_TIME, NULL);
    if (interval == NULL) { return 0; }
    if (platform->intervalJoined != NULL) {
        os_workgroup_leave(platform->intervalJoined, &platform->intervalToken);
        platform->intervalJoined = NULL;
    }
    replaceWorkgroup(platform, interval, BTRC_REALTIME_WORKGROUP_INTERVAL);
    if (os_workgroup_join(interval, &platform->intervalToken) == 0) { platform->intervalJoined = interval; }
    return 1;
}

void btrcRealtimePlatformClearWorkgroup(BtrcRealtimePlatform *platform) {
    if (platform->intervalJoined != NULL) {
        os_workgroup_leave(platform->intervalJoined, &platform->intervalToken);
        platform->intervalJoined = NULL;
    }
    if (atomic_load_explicit(&platform->workgroup, memory_order_acquire) != NULL) {
        replaceWorkgroup(platform, NULL, BTRC_REALTIME_WORKGROUP_NONE);
    }
}

int btrcRealtimePlatformWorkgroupKind(BtrcRealtimePlatform *platform) { return platform->workgroupKind; }

void btrcRealtimePlatformPeriodBegin(BtrcRealtimePlatform *platform, long long now) {
    (void)now;
    if (platform->workgroupKind != BTRC_REALTIME_WORKGROUP_INTERVAL || platform->periodTicks == 0u) { return; }
    os_workgroup_t workgroup = atomic_load_explicit(&platform->workgroup, memory_order_relaxed);
    if (workgroup == NULL) { return; }
    uint64_t start = mach_absolute_time();
    (void)os_workgroup_interval_start((os_workgroup_interval_t)workgroup, start, start + platform->periodTicks, NULL);
}

void btrcRealtimePlatformPeriodEnd(BtrcRealtimePlatform *platform, long long now) {
    (void)now;
    if (platform->workgroupKind != BTRC_REALTIME_WORKGROUP_INTERVAL) { return; }
    os_workgroup_t workgroup = atomic_load_explicit(&platform->workgroup, memory_order_relaxed);
    if (workgroup != NULL) { (void)os_workgroup_interval_finish((os_workgroup_interval_t)workgroup, NULL); }
}
