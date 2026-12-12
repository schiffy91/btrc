#ifndef BTRC_REALTIME_KIT_H
#define BTRC_REALTIME_KIT_H

/* A minimal client of RealtimeKit (org.freedesktop.RealtimeKit1), the system
 * service that gives an unprivileged process's threads SCHED_FIFO when its
 * RLIMIT_RTPRIO is 0. It speaks D-Bus over the system bus socket directly.
 *
 * Promote asks for `priority` (capped at the service's MaxRealtimePriority) for
 * each thread id whose `promoted` entry is 0, and sets the entries it
 * promoted. Before asking it lowers the process's RLIMIT_RTTIME to the
 * service's RTTimeUSecMax when it is higher, as the service requires; that
 * limit cannot be raised again. Returns how many threads it promoted. */
int btrcRealtimeKitPromote(const int *threadIds, int count, int priority, int *promoted);

#endif
