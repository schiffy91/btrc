#import "../SharedFrameIOSurface.h"
#import "AppKitSharedFrame.h"
#import <AVFoundation/AVFoundation.h>
#import <IOSurface/IOSurface.h>
#include <bsm/libbsm.h>
#include <dispatch/dispatch.h>
#include <mach/mach.h>
#include <objc/message.h>
#include <servers/bootstrap.h>
#include <unistd.h>

typedef struct {
	mach_msg_header_t header;
	mach_msg_body_t body;
	mach_msg_port_descriptor_t surface;
} SharedFrameMessage;

/* Take one message from the port without waiting. False means the queue was
 * empty. A message that is not a frame from the producer leaves *surface NULL. */
static bool receiveMessage(mach_port_t port, pid_t producer, IOSurfaceRef *surface) {
	*surface = NULL;
	union {
		SharedFrameMessage frame;
		uint8_t bytes[sizeof(SharedFrameMessage) + sizeof(mach_msg_audit_trailer_t)];
	} message = {0};
	mach_msg_header_t *header = &message.frame.header;
	mach_msg_option_t options = MACH_RCV_MSG | MACH_RCV_TIMEOUT |
		MACH_RCV_TRAILER_TYPE(MACH_MSG_TRAILER_FORMAT_0) | MACH_RCV_TRAILER_ELEMENTS(MACH_RCV_TRAILER_AUDIT);
	if (mach_msg(header, options, 0, sizeof(message), port, 0, MACH_PORT_NULL) != MACH_MSG_SUCCESS) { return false; }
	if (header->msgh_size == sizeof(SharedFrameMessage) && header->msgh_id == 1 &&
		(header->msgh_bits & MACH_MSGH_BITS_COMPLEX) && message.frame.body.msgh_descriptor_count == 1 &&
		message.frame.surface.type == MACH_MSG_PORT_DESCRIPTOR && message.frame.surface.disposition == MACH_MSG_TYPE_PORT_SEND) {
		const mach_msg_audit_trailer_t *trailer = (const void *)(message.bytes + sizeof(SharedFrameMessage));
		if (trailer->msgh_trailer_type == MACH_MSG_TRAILER_FORMAT_0 &&
			trailer->msgh_trailer_size >= sizeof(*trailer) && audit_token_to_pid(trailer->msgh_audit) == producer &&
			audit_token_to_euid(trailer->msgh_audit) == geteuid()) {
			*surface = IOSurfaceLookupFromMachPort(message.frame.surface.name);
		}
	}
	mach_msg_destroy(header);
	return true;
}

static IOSurfaceRef receiveFrame(mach_port_t port, pid_t producer) {
	IOSurfaceRef surface = NULL;
	while (receiveMessage(port, producer, &surface) && !surface) { }
	return surface;
}

/* Frames held for a target that has been told about them and not shown yet. */
enum { ANNOUNCED_FRAME_LIMIT = 2 };

static CMSampleBufferRef createSample(IOSurfaceRef surface) {
	if (!btrcSharedFrameIOSurface(surface)) { return NULL; }
	CVPixelBufferRef pixels = NULL;
	CMVideoFormatDescriptionRef format = NULL;
	CMSampleBufferRef sample = NULL;
	CMSampleTimingInfo timing = { kCMTimeInvalid, CMClockGetTime(CMClockGetHostTimeClock()), kCMTimeInvalid };
	if (CVPixelBufferCreateWithIOSurface(NULL, surface, NULL, &pixels) == kCVReturnSuccess &&
		CMVideoFormatDescriptionCreateForImageBuffer(NULL, pixels, &format) == noErr &&
		CMSampleBufferCreateReadyWithImageBuffer(NULL, pixels, format, &timing, &sample) == noErr) {
		CFArrayRef attachments = CMSampleBufferGetSampleAttachmentsArray(sample, true);
		CFDictionarySetValue((CFMutableDictionaryRef)CFArrayGetValueAtIndex(attachments, 0),
			kCMSampleAttachmentKey_DisplayImmediately, kCFBooleanTrue);
	}
	if (format) { CFRelease(format); }
	if (pixels) { CFRelease(pixels); }
	return sample;
}

@implementation BTRCSharedFrameHost {
	mach_port_t _port;
	pid_t _producer;
	AVSampleBufferDisplayLayer *_display;
	int _width;
	int _height;
	dispatch_source_t _source;
	BOOL _sourceSuspended;
	BOOL *_sourceOwnsPort;
	BOOL _announcing;
	CMSampleBufferRef _waiting;
	BOOL _requesting;
	IOSurfaceRef _held[ANNOUNCED_FRAME_LIMIT];
	int _heldCount;
	int _announcements;
}

+ (instancetype)makeView {
	#if __has_feature(objc_arc)
	return [self new];
#else
	return [[self new] autorelease];
#endif
}

/* While it watches, the source owns the receive right: a cancelled source may
 * still be registered with the kernel, so its cancel handler is the one place
 * the right can be released. Stopping the watch alone takes the right back. */
- (void)watchPort {
	if (_source || !_port || !_announcing) { return; }
	mach_port_t port = _port;
	dispatch_source_t source = dispatch_source_create(DISPATCH_SOURCE_TYPE_MACH_RECV, port, 0, dispatch_get_main_queue());
	if (!source) { return; }
#if __has_feature(objc_arc)
	__weak BTRCSharedFrameHost *host = self;
#else
	__block BTRCSharedFrameHost *host = self;
#endif
	dispatch_source_set_event_handler(source, ^{ [host receivePublished:source]; });
	BOOL *ownsPort = malloc(sizeof *ownsPort);
	if (!ownsPort) {
#if !__has_feature(objc_arc)
		dispatch_release(source);
#endif
		return;
	}
	*ownsPort = YES;
	dispatch_source_set_cancel_handler(source, ^{
		if (*ownsPort) { mach_port_mod_refs(mach_task_self(), port, MACH_PORT_RIGHT_RECEIVE, -1); }
		free(ownsPort);
	});
	_sourceOwnsPort = ownsPort;
	_source = source;
	_sourceSuspended = NO;
	dispatch_resume(source);
}

/* Stop watching. The port stays open only when the caller keeps listening. */
- (void)unwatchPort:(BOOL)keepPort {
	dispatch_source_t source = _source;
	if (!source) { return; }
	_source = NULL;
	if (keepPort) { *_sourceOwnsPort = NO; }
	_sourceOwnsPort = NULL;
	if (_sourceSuspended) { dispatch_resume(source); _sourceSuspended = NO; }
	dispatch_source_cancel(source);
#if !__has_feature(objc_arc)
	dispatch_release(source);
#endif
}

/* Main queue. Move published frames from the port into the held slots and
 * tell the target once for each. A full hold stops the source, so the port's
 * own two-message queue fills and the producer's send times out. */
- (void)receivePublished:(dispatch_source_t)source {
	if (source != _source) { return; }
	int accepted = 0;
	while (_heldCount < ANNOUNCED_FRAME_LIMIT) {
		IOSurfaceRef surface = NULL;
		if (!receiveMessage(_port, _producer, &surface)) { break; }
		if (!surface) { continue; }
		if (!btrcSharedFrameIOSurface(surface)) { CFRelease(surface); continue; }
		_held[_heldCount++] = surface;
		accepted++;
	}
	if (_heldCount == ANNOUNCED_FRAME_LIMIT && !_sourceSuspended) { dispatch_suspend(source); _sourceSuspended = YES; }
	_announcements += accepted;
	id target = _target;
	SEL action = _action;
	if (accepted && target && action) { ((void (*)(id, SEL, id))objc_msgSend)(target, action, self); }
}

- (void)setAnnouncing:(BOOL)announcing {
	if (_announcing == announcing) { return; }
	_announcing = announcing;
	if (announcing) { [self watchPort]; }
	else { [self unwatchPort:YES]; _announcements = 0; }
}

- (BOOL)takeAnnouncement {
	if (_announcements <= 0) { return NO; }
	_announcements--;
	return YES;
}

- (NSString *)listenToProcess:(int)pid {
	if (pid <= 0) { return nil; }
	NSString *name = [@"org.btrc.frame." stringByAppendingString:NSUUID.UUID.UUIDString];
	mach_port_t port = MACH_PORT_NULL;
	if (bootstrap_check_in(bootstrap_port, name.UTF8String, &port) != KERN_SUCCESS) { return nil; }
	mach_port_limits_t limits = { .mpl_qlimit = 2 };
	if (mach_port_set_attributes(mach_task_self(), port, MACH_PORT_LIMITS_INFO,
		(mach_port_info_t)&limits, MACH_PORT_LIMITS_INFO_COUNT) != KERN_SUCCESS) {
		mach_port_mod_refs(mach_task_self(), port, MACH_PORT_RIGHT_RECEIVE, -1);
		return nil;
	}
	AVSampleBufferDisplayLayer *layer = [AVSampleBufferDisplayLayer layer];
	layer.videoGravity = AVLayerVideoGravityResizeAspect;
	layer.autoresizingMask = kCALayerWidthSizable | kCALayerHeightSizable;
	[self disconnect];
	self.wantsLayer = YES;
	layer.frame = self.bounds;
	[self.layer addSublayer:layer];
	_display = layer;
	_port = port;
	_producer = pid;
	[self watchPort];
	return name;
}

/* The renderer's queue, by the name the running system gives it. */
- (id<AVQueuedSampleBufferRendering>)renderer {
	if (@available(macOS 14.0, *)) { return _display.sampleBufferRenderer; }
	return _display;
}

- (BOOL)rendererNeedsFlush {
	if (@available(macOS 14.0, *)) {
		AVSampleBufferVideoRenderer *renderer = _display.sampleBufferRenderer;
		return renderer.requiresFlushToResumeDecoding || renderer.status == AVQueuedSampleBufferRenderingStatusFailed;
	}
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
	return _display.requiresFlushToResumeDecoding || _display.status == AVQueuedSampleBufferRenderingStatusFailed;
#pragma clang diagnostic pop
}

/* Main queue, when the renderer has room again: show the frame that waited. */
- (void)showWaiting {
	id<AVQueuedSampleBufferRendering> renderer = [self renderer];
	if (_waiting && renderer.readyForMoreMediaData) {
		[renderer enqueueSampleBuffer:_waiting];
		CFRelease(_waiting);
		_waiting = NULL;
	}
	if (!_waiting && _requesting) { [renderer stopRequestingMediaData]; _requesting = NO; }
}

/* The renderer takes a few frames per turn of the run loop. A frame it has
 * no room for waits in one slot, where a newer frame replaces it, and is
 * shown as soon as there is room: a burst always ends on its last frame. */
- (BOOL)show:(CMSampleBufferRef)sample {
	if (!_display) { return NO; }
	id<AVQueuedSampleBufferRendering> renderer = [self renderer];
	if ([self rendererNeedsFlush]) { [renderer flush]; }
	if (!_waiting && renderer.readyForMoreMediaData) { [renderer enqueueSampleBuffer:sample]; return YES; }
	if (_waiting) { CFRelease(_waiting); }
	_waiting = (CMSampleBufferRef)CFRetain(sample);
	if (!_requesting) {
		_requesting = YES;
#if __has_feature(objc_arc)
		__weak BTRCSharedFrameHost *host = self;
#else
		__block BTRCSharedFrameHost *host = self;
#endif
		[renderer requestMediaDataWhenReadyOnQueue:dispatch_get_main_queue() usingBlock:^{ [host showWaiting]; }];
	}
	return YES;
}

- (BOOL)presentPending {
	if (!_port) { return NO; }
	IOSurfaceRef surface = NULL;
	if (_heldCount > 0) {
		surface = _held[0];
		_heldCount--;
		for (int i = 0; i < _heldCount; i++) { _held[i] = _held[i + 1]; }
		if (_sourceSuspended && _source) { _sourceSuspended = NO; dispatch_resume(_source); }
	} else if (!_source) {
		surface = receiveFrame(_port, _producer);
	}
	if (!surface) { return NO; }
	BOOL accepted = NO;
	CMSampleBufferRef sample = createSample(surface);
	if (sample) {
		accepted = [self show:sample];
		CFRelease(sample);
	}
	if (accepted) { _width = (int)IOSurfaceGetWidth(surface); _height = (int)IOSurfaceGetHeight(surface); }
	CFRelease(surface);
	return accepted;
}

- (int)frameWidth { return _width; }
- (int)frameHeight { return _height; }

- (void)disconnect {
	if (_source) { [self unwatchPort:NO]; }
	else if (_port) { mach_port_mod_refs(mach_task_self(), _port, MACH_PORT_RIGHT_RECEIVE, -1); }
	_port = MACH_PORT_NULL;
	while (_heldCount > 0) { CFRelease(_held[--_heldCount]); }
	_announcements = 0;
	if (_requesting) { [[self renderer] stopRequestingMediaData]; _requesting = NO; }
	if (_waiting) { CFRelease(_waiting); _waiting = NULL; }
	[_display removeFromSuperlayer];
	_display = nil;
	_width = _height = 0;
}

- (void)dealloc {
	_target = nil;
	[self disconnect];
#if !__has_feature(objc_arc)
	[super dealloc];
#endif
}
@end
