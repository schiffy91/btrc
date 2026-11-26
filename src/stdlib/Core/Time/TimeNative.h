#ifndef BTRC_CORE_TIME_NATIVE_H
#define BTRC_CORE_TIME_NATIVE_H
#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <time.h>

typedef struct {
    int year;
    int month;
    int day;
    int hour;
    int minute;
    int second;
    bool ok;
} BtrcCivilTime;

static inline BtrcCivilTime btrcCoreTimeNowLocal(void) {
    BtrcCivilTime out = {0, 0, 0, 0, 0, 0, false};
    time_t t = time(NULL);
    struct tm local;
    struct tm *tm = localtime_r(&t, &local);
    if (!tm) {
        return out;
    }
    out.year = tm->tm_year + 1900;
    out.month = tm->tm_mon + 1;
    out.day = tm->tm_mday;
    out.hour = tm->tm_hour;
    out.minute = tm->tm_min;
    out.second = tm->tm_sec;
    out.ok = true;
    return out;
}

static inline BtrcCivilTime btrcCoreTimeNowUtc(void) {
    BtrcCivilTime out = {0, 0, 0, 0, 0, 0, false};
    time_t t = time(NULL);
    struct tm utc;
    struct tm *tm = gmtime_r(&t, &utc);
    if (!tm) {
        return out;
    }
    out.year = tm->tm_year + 1900;
    out.month = tm->tm_mon + 1;
    out.day = tm->tm_mday;
    out.hour = tm->tm_hour;
    out.minute = tm->tm_min;
    out.second = tm->tm_sec;
    out.ok = true;
    return out;
}

static inline long long btrcCoreMonotonicMilliseconds(void) {
    struct timespec now;
    now.tv_sec = (time_t)0;
    now.tv_nsec = 0L;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 || now.tv_sec < (time_t)0) {
        return -1LL;
    }
    if (now.tv_nsec < 0L || now.tv_nsec >= 1000000000L) {
        return -1LL;
    }
    uintmax_t seconds = (uintmax_t)now.tv_sec;
    if (seconds > (uintmax_t)(LLONG_MAX / 1000LL)) {
        return LLONG_MAX;
    }
    long long milliseconds = (long long)seconds * 1000LL;
    long long fraction = (long long)now.tv_nsec / 1000000LL;
    return milliseconds > LLONG_MAX - fraction ? LLONG_MAX : milliseconds + fraction;
}

static inline long long btrcCoreMonotonicNanoseconds(void) {
    struct timespec now;
    now.tv_sec = (time_t)0;
    now.tv_nsec = 0L;
    if (clock_gettime(CLOCK_MONOTONIC, &now) != 0 || now.tv_sec < (time_t)0 ||
        now.tv_nsec < 0L || now.tv_nsec >= 1000000000L) {
        return -1LL;
    }
    if ((uintmax_t)now.tv_sec > (uintmax_t)(LLONG_MAX / 1000000000LL)) {
        return -1LL;
    }
    long long whole = (long long)now.tv_sec * 1000000000LL;
    if (whole > LLONG_MAX - (long long)now.tv_nsec) {
        return -1LL;
    }
    return whole + (long long)now.tv_nsec;
}

static inline void btrcCoreSleepSeconds(double seconds) {
    struct timespec req;
    req.tv_sec = (time_t)seconds;
    double frac = seconds - (double)((time_t)seconds);
    req.tv_nsec = (long)(frac * 1000000000.0);
    if (req.tv_nsec < 0L || req.tv_nsec >= 1000000000L) {
        return;
    }
    while (nanosleep(&req, &req) == -1 && errno == EINTR) {
    }
}

static inline void btrcCoreSleepMillis(int ms) {
    if (ms <= 0) {
        return;
    }
    struct timespec req;
    req.tv_sec = ms / 1000;
    req.tv_nsec = (long)(ms % 1000) * 1000000L;
    while (nanosleep(&req, &req) == -1 && errno == EINTR) {
    }
}

static inline long long btrcCoreTimeLongLongMax(void) { return LLONG_MAX; }
static inline int btrcCoreTimeIntMin(void) { return INT_MIN; }
static inline int btrcCoreTimeIntMax(void) { return INT_MAX; }
#endif
