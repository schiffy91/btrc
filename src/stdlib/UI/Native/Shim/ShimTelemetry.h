#ifndef BTRC_SHIM_TELEMETRY_H
#define BTRC_SHIM_TELEMETRY_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __APPLE__
#include <TargetConditionals.h>
#endif

typedef struct BtrcShimTelemetryBuffer BtrcShimTelemetryBuffer;
typedef void (*BtrcShimDriverWakeCallback)(void);
typedef void (*BtrcShimPostedFn)(void* context);
typedef bool (*BtrcShimWakeFn)(void);
typedef double (*BtrcShimRefreshHzFn)(void);
typedef void (*BtrcShimUiDestroyFn)(void*);

/* Portable UI-thread posted work queue across all Shim backends (Linux/Wayland,
 * Windows/Win32, iOS/UIKit, Android). Safe to call btrcShimPost from any thread;
 * ShimApplication drains queued work on the UI thread via btrcShimDrainPosted. */
bool btrcShimPost(BtrcShimPostedFn fn, void* context);
int btrcShimDrainPosted(int maxItems);
int btrcShimPendingPostedCount(void);
void btrcShimTelemetrySetWakeFn(BtrcShimWakeFn wakeFn);
void btrcShimTelemetrySetRefreshHzFn(BtrcShimRefreshHzFn refreshFn);

/* Main-thread @ui class destructor affinity trampoline for ShimApplication. */
void btrcShimUiDestroyDispatch(BtrcShimUiDestroyFn destroyFn, void* obj);

/* Game-dev telemetry engine: 5 ms background watchdog pinging the UI thread
 * via btrcShimPost, >100 ms hitch stack sampling, 2,048-frame GPU pacing and
 * execution ring buffers, live display refresh and input coalescing metrics,
 * and OS memory/CPU pressure. Zero overhead until started. */
bool btrcShimTelemetryStart(void);
void btrcShimTelemetryStop(void);
bool btrcShimTelemetryIsRunning(void);
void btrcShimTelemetryReset(void);
void btrcShimTelemetryRecordInputEvent(uint64_t count);
void btrcShimTelemetryUpdateDisplayRefresh(double hz);
BtrcShimTelemetryBuffer* btrcShimTelemetrySnapshotJson(void);
bool btrcShimTelemetryWriteSnapshot(const char* path);
const char* btrcShimTelemetryBufferText(const BtrcShimTelemetryBuffer* buffer);
void btrcShimTelemetryBufferRelease(BtrcShimTelemetryBuffer* buffer);

double btrcShimTelemetryMaxHitchMs(void);
uint64_t btrcShimTelemetryHitches16Ms(void);
uint64_t btrcShimTelemetryHitches33Ms(void);
uint64_t btrcShimTelemetryHitches100Ms(void);
uint64_t btrcShimTelemetryHitches500Ms(void);
uint64_t btrcShimTelemetryFrameCount(void);
uint64_t btrcShimTelemetryGpuErrorCount(void);
uint64_t btrcShimTelemetryInputEventsReceived(void);
double btrcShimTelemetryDisplayRefreshHz(void);
double btrcShimTelemetryPhysFootprintMb(void);
double btrcShimTelemetryGpuAllocatedMb(void);
int btrcShimTelemetryProcessId(void);

/* Exported GPU pacing/memory hooks compatible with Wave G1's BtrcGpuTelemetryHooks. */
void btrcShimTelemetryRecordGpuAcquire(uint64_t waitNs, int retried);
void btrcShimTelemetryRecordGpuPresent(double presentedTimeSec);
void btrcShimTelemetryRecordGpuExecution(double gpuExecMs, int hadError);
void btrcShimTelemetryRecordGpuError(uint64_t count);
void btrcShimTelemetryRecordGpuMemory(uint64_t allocatedBytes);

/* Live in-process app-driver socket server supporting both AF_UNIX paths and
 * tcp://host:port loopback endpoints across Linux, Windows, iOS, and Android. */
bool btrcShimDriverStart(const char* address, BtrcShimDriverWakeCallback wakeCallback);
void btrcShimDriverStop(void);
bool btrcShimDriverIsRunning(void);
BtrcShimTelemetryBuffer* btrcShimDriverBoundAddress(void);
BtrcShimTelemetryBuffer* btrcShimDriverTakePendingRequest(void);
void btrcShimDriverCompleteResponse(const char* jsonResponse);
void btrcShimDriverCompleteScreenshotResponse(
	int requestId,
	bool hasRequestId,
	const char* path,
	const unsigned char* rgba,
	int width,
	int height
);
double btrcShimDriverMonotonicSeconds(void);

#endif
