#import <AppKit/AppKit.h>
#import <CoreVideo/CoreVideo.h>
#import <QuartzCore/QuartzCore.h>
#import <objc/runtime.h>
#include <math.h>
#include <stdatomic.h>
#include <stdbool.h>
#include <stdint.h>
#include "AppKit.h"

#if __has_feature(objc_arc)
#define BTRC_DL_RELEASE(obj) ((void)(obj))
#define BTRC_DL_RETAIN(obj) (obj)
#define BTRC_DL_RETAIN_STMT(obj) ((void)(obj))
#define BTRC_DL_BRIDGE_TO_VOID(obj) ((__bridge void *)(obj))
#define BTRC_DL_BRIDGE_FROM_VOID(type, ptr) ((__bridge type)(ptr))
#else
#define BTRC_DL_RELEASE(obj) do { if ((obj) != nil) { [(obj) release]; } } while (0)
#define BTRC_DL_RETAIN(obj) ([(obj) retain])
#define BTRC_DL_RETAIN_STMT(obj) do { if ((obj) != nil) { [(obj) retain]; } } while (0)
#define BTRC_DL_BRIDGE_TO_VOID(obj) ((void *)(obj))
#define BTRC_DL_BRIDGE_FROM_VOID(type, ptr) ((type)(ptr))
#endif

static const void *kBtrcDisplayLinkKey = &kBtrcDisplayLinkKey;

@interface BtrcDisplayLinkDriver : NSObject {
@public
	NSWindow *_window;
	NSString *_wakeNotification;
	BOOL _active;
	id _caLink;
	CVDisplayLinkRef _cvLink;
	_Atomic bool _cvStopped;
	BOOL _hasPendingFrame;
	unsigned long long _pendingTimestampNs;
	unsigned long long _pendingTargetTimestampNs;
	int _pendingRefreshMhz;
	double _pendingScale;
	unsigned long long _takenTimestampNs;
	unsigned long long _takenTargetTimestampNs;
	int _takenRefreshMhz;
	double _takenScale;
	unsigned long long _takenSequence;
	unsigned long long _sequence;
}
- (void)startForWindow:(NSWindow *)window wakeNotification:(NSString *)wake;
- (void)stop;
- (void)refreshScreen;
- (BOOL)takeFrame;
@end

#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
static CVReturn btrcCVDisplayLinkCallback(
	CVDisplayLinkRef link,
	const CVTimeStamp *inNow,
	const CVTimeStamp *inOutputTime,
	CVOptionFlags flagsIn,
	CVOptionFlags *flagsOut,
	void *displayLinkContext
) {
	(void)link;
	(void)flagsIn;
	(void)flagsOut;
	BtrcDisplayLinkDriver *driver = BTRC_DL_BRIDGE_FROM_VOID(BtrcDisplayLinkDriver *, displayLinkContext);
	if (driver == NULL || atomic_load(&driver->_cvStopped)) {
		return kCVReturnSuccess;
	}
	double nowSec = CACurrentMediaTime();
	double periodSec = 1.0 / 60.0;
	if (inOutputTime != NULL && inNow != NULL && inOutputTime->hostTime > inNow->hostTime) {
		double hostDt = (double)(inOutputTime->hostTime - inNow->hostTime) / (double)CVGetHostClockFrequency();
		if (hostDt >= 0.002 && hostDt <= 0.1) {
			periodSec = hostDt;
		}
	} else if (inNow != NULL && inNow->videoTimeScale > 0 && inNow->videoRefreshPeriod > 0) {
		double videoDt = (double)inNow->videoRefreshPeriod / (double)inNow->videoTimeScale;
		if (videoDt >= 0.002 && videoDt <= 0.1) {
			periodSec = videoDt;
		}
	}
	BTRC_DL_RETAIN_STMT(driver);
	dispatch_async(dispatch_get_main_queue(), ^{
		if (driver->_active && !atomic_load(&driver->_cvStopped) && driver->_window != nil) {
			int screenMhz = [driver->_window btrcRefreshRateMillihertz];
			int refreshMhz = screenMhz > 0 ? screenMhz : (int)llround(1000.0 / periodSec);
			if (refreshMhz <= 0) { refreshMhz = 60000; }
			unsigned long long tsNs = nowSec > 0.0 ? (unsigned long long)(nowSec * 1000000000.0) : 0ULL;
			unsigned long long periodNs = (unsigned long long)(periodSec * 1000000000.0);
			if (periodNs == 0ULL) { periodNs = 1000000000000ULL / (unsigned long long)refreshMhz; }
			double scale = [driver->_window backingScaleFactor];
			if (!(scale > 0.0)) { scale = 1.0; }
			driver->_pendingTimestampNs = tsNs;
			driver->_pendingTargetTimestampNs = tsNs + periodNs;
			driver->_pendingRefreshMhz = refreshMhz;
			driver->_pendingScale = scale;
			driver->_sequence += 1ULL;
			driver->_hasPendingFrame = YES;
			if (driver->_wakeNotification != nil && driver->_wakeNotification.length > 0) {
				[[NSNotificationCenter defaultCenter] postNotificationName:driver->_wakeNotification object:nil];
			}
		}
		BTRC_DL_RELEASE(driver);
	});
	return kCVReturnSuccess;
}
#pragma clang diagnostic pop

@implementation BtrcDisplayLinkDriver

- (instancetype)init {
	self = [super init];
	if (self != nil) {
		atomic_init(&_cvStopped, true);
	}
	return self;
}

- (void)stopNativeLink {
	if (_caLink != nil) {
#if defined(__MAC_14_0) && __MAC_OS_X_VERSION_MAX_ALLOWED >= __MAC_14_0
		if (@available(macOS 14.0, *)) {
			[(CADisplayLink *)_caLink invalidate];
		}
#endif
		BTRC_DL_RELEASE(_caLink);
		_caLink = nil;
	}
	if (_cvLink != NULL) {
		atomic_store(&_cvStopped, true);
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
		CVDisplayLinkStop(_cvLink);
		CVDisplayLinkRelease(_cvLink);
#pragma clang diagnostic pop
		_cvLink = NULL;
	}
}

- (void)startNativeLinkForWindow:(NSWindow *)window {
	[self stopNativeLink];
	if (window == nil) { return; }
#if defined(__MAC_14_0) && __MAC_OS_X_VERSION_MAX_ALLOWED >= __MAC_14_0
	if (@available(macOS 14.0, *)) {
		CADisplayLink *link = nil;
		NSView *view = window.contentView;
		if (view != nil && window.screen != nil) {
			link = [view displayLinkWithTarget:self selector:@selector(onCADisplayLink:)];
		}
		if (link == nil) {
			link = [window displayLinkWithTarget:self selector:@selector(onCADisplayLink:)];
		}
		if (link == nil && [NSScreen mainScreen] != nil) {
			link = [[NSScreen mainScreen] displayLinkWithTarget:self selector:@selector(onCADisplayLink:)];
		}
		if (link != nil) {
			int maxMhz = [window btrcRefreshRateMillihertz];
			if (maxMhz >= 60000) {
				float maxHz = (float)maxMhz / 1000.0f;
				link.preferredFrameRateRange = CAFrameRateRangeMake(fminf(60.0f, maxHz), maxHz, maxHz);
			}
			[link addToRunLoop:[NSRunLoop mainRunLoop] forMode:NSRunLoopCommonModes];
			_caLink = BTRC_DL_RETAIN(link);
			return;
		}
	}
#endif
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
	CVDisplayLinkRef cv = NULL;
	if (CVDisplayLinkCreateWithActiveCGDisplays(&cv) == kCVReturnSuccess && cv != NULL) {
		long long did = [window btrcDisplayId];
		if (did > 0) {
			CVDisplayLinkSetCurrentCGDisplay(cv, (CGDirectDisplayID)did);
		}
		atomic_store(&_cvStopped, false);
		CVDisplayLinkSetOutputCallback(cv, btrcCVDisplayLinkCallback, BTRC_DL_BRIDGE_TO_VOID(self));
		if (CVDisplayLinkStart(cv) == kCVReturnSuccess) {
			_cvLink = cv;
		} else {
			atomic_store(&_cvStopped, true);
			CVDisplayLinkRelease(cv);
		}
	}
#pragma clang diagnostic pop
}

- (void)startForWindow:(NSWindow *)window wakeNotification:(NSString *)wake {
	_window = window;
	if (_wakeNotification != wake) {
		NSString *copy = wake != nil ? [wake copy] : nil;
		BTRC_DL_RELEASE(_wakeNotification);
		_wakeNotification = copy;
	}
	if (_active && (_caLink != nil || _cvLink != NULL)) {
		return;
	}
	_active = YES;
	[self startNativeLinkForWindow:window];
}

- (void)refreshScreen {
	if (!_active || _window == nil) { return; }
	[self startNativeLinkForWindow:_window];
}

- (void)stop {
	_active = NO;
	_hasPendingFrame = NO;
	[self stopNativeLink];
	_window = nil;
}

#if defined(__MAC_14_0) && __MAC_OS_X_VERSION_MAX_ALLOWED >= __MAC_14_0
- (void)onCADisplayLink:(CADisplayLink *)link API_AVAILABLE(macos(14.0)) {
	if (!_active || _window == nil) { return; }
	CFTimeInterval ts = link.timestamp;
	CFTimeInterval targetTs = link.targetTimestamp;
	if (!(ts > 0.0)) { ts = CACurrentMediaTime(); }
	int screenMhz = [_window btrcRefreshRateMillihertz];
	int refreshMhz = screenMhz;
	double dt = targetTs - ts;
	if (dt >= 0.002 && dt <= 0.1) {
		int measuredMhz = (int)llround(1000.0 / dt);
		if (measuredMhz >= 10000 && measuredMhz <= 500000) {
			refreshMhz = measuredMhz;
		}
	}
	if (refreshMhz <= 0) { refreshMhz = 60000; }
	unsigned long long tsNs = ts > 0.0 ? (unsigned long long)(ts * 1000000000.0) : 0ULL;
	unsigned long long targetNs = targetTs > ts
		? (unsigned long long)(targetTs * 1000000000.0)
		: (tsNs + (1000000000000ULL / (unsigned long long)refreshMhz));
	double scale = [_window backingScaleFactor];
	if (!(scale > 0.0)) { scale = 1.0; }
	_pendingTimestampNs = tsNs;
	_pendingTargetTimestampNs = targetNs;
	_pendingRefreshMhz = refreshMhz;
	_pendingScale = scale;
	_sequence += 1ULL;
	_hasPendingFrame = YES;
	if (_wakeNotification != nil && _wakeNotification.length > 0) {
		[[NSNotificationCenter defaultCenter] postNotificationName:_wakeNotification object:nil];
	}
}
#endif

- (BOOL)takeFrame {
	if (!_hasPendingFrame) { return NO; }
	_hasPendingFrame = NO;
	_takenTimestampNs = _pendingTimestampNs;
	_takenTargetTimestampNs = _pendingTargetTimestampNs;
	_takenRefreshMhz = _pendingRefreshMhz;
	_takenScale = _pendingScale;
	_takenSequence = _sequence;
	return YES;
}

#if !__has_feature(objc_arc)
- (void)dealloc {
	[self stop];
	BTRC_DL_RELEASE(_wakeNotification);
	_wakeNotification = nil;
	[super dealloc];
}
#endif

@end

static BtrcDisplayLinkDriver *btrcDisplayLinkForWindow(NSWindow *window, BOOL create) {
	if (window == nil) { return nil; }
	BtrcDisplayLinkDriver *driver = objc_getAssociatedObject(window, kBtrcDisplayLinkKey);
	if (driver == nil && create) {
		driver = [[BtrcDisplayLinkDriver alloc] init];
		objc_setAssociatedObject(window, kBtrcDisplayLinkKey, driver, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
		BTRC_DL_RELEASE(driver);
	}
	return driver;
}

@implementation NSWindow (BtrcDisplayLink)

- (void)btrcSetDisplayFrameActive:(BOOL)active wakeNotification:(NSString *)notificationName {
	if (!active) {
		BtrcDisplayLinkDriver *driver = btrcDisplayLinkForWindow(self, NO);
		if (driver != nil) {
			[driver stop];
		}
		return;
	}
	BtrcDisplayLinkDriver *driver = btrcDisplayLinkForWindow(self, YES);
	if (driver != nil) {
		[driver startForWindow:self wakeNotification:notificationName];
	}
}

- (void)btrcRefreshDisplayFrameScreen {
	BtrcDisplayLinkDriver *driver = btrcDisplayLinkForWindow(self, NO);
	if (driver != nil) {
		[driver refreshScreen];
	}
}

- (BOOL)btrcTakeDisplayFrame {
	BtrcDisplayLinkDriver *driver = btrcDisplayLinkForWindow(self, NO);
	return driver != nil && [driver takeFrame];
}

- (unsigned long long)btrcDisplayFrameTimestampNs {
	BtrcDisplayLinkDriver *driver = btrcDisplayLinkForWindow(self, NO);
	return driver != nil ? driver->_takenTimestampNs : 0ULL;
}

- (unsigned long long)btrcDisplayFrameTargetTimestampNs {
	BtrcDisplayLinkDriver *driver = btrcDisplayLinkForWindow(self, NO);
	return driver != nil ? driver->_takenTargetTimestampNs : 0ULL;
}

- (int)btrcDisplayFrameRefreshRateMillihertz {
	BtrcDisplayLinkDriver *driver = btrcDisplayLinkForWindow(self, NO);
	return driver != nil ? driver->_takenRefreshMhz : 0;
}

- (double)btrcDisplayFrameDisplayScale {
	BtrcDisplayLinkDriver *driver = btrcDisplayLinkForWindow(self, NO);
	return driver != nil ? driver->_takenScale : 1.0;
}

- (unsigned long long)btrcDisplayFrameSequence {
	BtrcDisplayLinkDriver *driver = btrcDisplayLinkForWindow(self, NO);
	return driver != nil ? driver->_takenSequence : 0ULL;
}

@end
