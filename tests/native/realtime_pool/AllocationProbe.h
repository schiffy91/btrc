#ifndef BTRC_TEST_ALLOCATION_PROBE_H
#define BTRC_TEST_ALLOCATION_PROBE_H

/* Counts every call into the C allocator, by any thread, while armed. It
 * replaces malloc, calloc, realloc, free and the aligned forms, so it works only
 * where the program can replace them: glibc. Elsewhere it counts nothing and
 * reports that it is unavailable. */
int allocationProbeAvailable(void);
void allocationProbeArm(void);
long allocationProbeDisarm(void);

#endif
