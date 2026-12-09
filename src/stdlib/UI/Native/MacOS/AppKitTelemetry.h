#ifndef BTRC_MACOS_APPKIT_TELEMETRY_H
#define BTRC_MACOS_APPKIT_TELEMETRY_H

#include <stdbool.h>
#include <stdint.h>

typedef struct BtrcTelemetryBuffer BtrcTelemetryBuffer;
typedef void (*BtrcDriverWakeCallback)(void);

/* Game-dev telemetry engine: background 5 ms pthread hitch watchdog with
 * main-thread stack sampling, Metal 2,048-frame pacing & GPU execution ring
 * buffer, dynamic display refresh & input coalescing metrics, and Mach/rusage
 * physical memory & CPU pressure. Zero overhead until started. */
bool btrcTelemetryStart(void);
void btrcTelemetryStop(void);
bool btrcTelemetryIsRunning(void);
void btrcTelemetryReset(void);
void btrcTelemetryRecordInputEvent(uint64_t count);
void btrcTelemetryUpdateDisplayRefresh(double hz);
BtrcTelemetryBuffer* btrcTelemetrySnapshotJson(void);
bool btrcTelemetryWriteSnapshot(const char* path);
const char* btrcTelemetryBufferText(const BtrcTelemetryBuffer* buffer);
void btrcTelemetryBufferRelease(BtrcTelemetryBuffer* buffer);

double btrcTelemetryMaxHitchMs(void);
uint64_t btrcTelemetryHitches16Ms(void);
uint64_t btrcTelemetryHitches33Ms(void);
uint64_t btrcTelemetryHitches100Ms(void);
uint64_t btrcTelemetryHitches500Ms(void);
uint64_t btrcTelemetryFrameCount(void);
uint64_t btrcTelemetryGpuErrorCount(void);
uint64_t btrcTelemetryInputEventsReceived(void);
double btrcTelemetryDisplayRefreshHz(void);
double btrcTelemetryPhysFootprintMb(void);
double btrcTelemetryGpuAllocatedMb(void);
int btrcTelemetryProcessId(void);

/* Live in-process Unix-domain socket app driver & native AppKit event
 * injection. Inactive with zero overhead until btrcDriverStart is called. */
bool btrcDriverStart(const char* socketPath, BtrcDriverWakeCallback wakeCallback);
void btrcDriverStop(void);
bool btrcDriverIsRunning(void);
BtrcTelemetryBuffer* btrcDriverTakePendingRequest(void);
void btrcDriverCompleteResponse(const char* jsonResponse);
void btrcDriverCompleteScreenshotResponse(
	int requestId,
	bool hasRequestId,
	const char* path,
	const unsigned char* rgba,
	int width,
	int height
);

BtrcTelemetryBuffer* btrcDriverInspectWindowsJson(void);

/* action: 0=moved, 1=pressed, 2=released, 5=dragged.
 * button: 1=primary, 2=secondary, 3=middle.
 * modifiers: 1=shift, 2=control, 4=alt, 8=command.
 * phase / momentumPhase: 0=none, 1=began, 2=changed, 3=ended, 4=cancelled,
 *   5=may_begin, 6=stationary.
 * touchPhase: 0=began, 1=moved, 2=stationary, 3=ended, 4=cancelled. */
bool btrcDriverInjectPointer(
	int windowIndex,
	int action,
	int button,
	double x,
	double y,
	int clickCount,
	unsigned int modifiers,
	double timestampSec
);
bool btrcDriverInjectScroll(
	int windowIndex,
	double x,
	double y,
	double deltaX,
	double deltaY,
	bool precise,
	int phase,
	int momentumPhase,
	unsigned int modifiers,
	double timestampSec
);
bool btrcDriverInjectMagnify(
	int windowIndex,
	double x,
	double y,
	double magnification,
	int phase,
	unsigned int modifiers,
	double timestampSec
);
bool btrcDriverInjectTwoFingerTouch(
	int windowIndex,
	double x,
	double y,
	int touchPhase,
	long long id1,
	double normX1,
	double normY1,
	long long id2,
	double normX2,
	double normY2,
	double surfaceWidth,
	double surfaceHeight,
	unsigned int modifiers,
	double timestampSec
);
bool btrcDriverInjectKey(
	int windowIndex,
	const char* keyName,
	unsigned int modifiers,
	const char* text
);
double btrcDriverMonotonicSeconds(void);

/* Main-queue @ui class destructor affinity trampoline for MacOSApplication. */
typedef void (*BtrcMacOSUiDestroyFn)(void*);
void btrcMacOSUiDestroyDispatch(BtrcMacOSUiDestroyFn destroyFn, void* obj);

#endif
