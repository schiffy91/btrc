#import "../SharedFrameIOSurface.h"
#import "../Shim/SharedFrame.h"
#import "SharedFrameXPC.h"
#import "UIKitShimPrivate.h"
#import <CoreImage/CoreImage.h>
#import <dispatch/dispatch.h>

/* Call the out-of-line dispatch_once. The SDK maps dispatch_once to an inline
 * wrapper ending in __builtin_assume(*predicate == ~0l), but on arm64
 * libdispatch can leave a quiescence generation in the predicate just after
 * the first call, so the assumption is false and clang 21's UBSan aborts.
 * The exported function has the same once-only semantics without it. */
#undef dispatch_once

/* Frames held for a handler that has been told about them and not shown yet. */
enum { BTRC_ANNOUNCED_FRAME_LIMIT = 2 };

/* One endpoint. Asked, it keeps the newest frame in `pending`. Announcing, it
 * keeps frames in arrival order in `held`, refuses the producer when that is
 * full, and counts each one it took. */
@interface BTRCFrameSession : NSObject
@property(nonatomic) pid_t producer;
@property(nonatomic, retain) IOSurface *pending;
@property(nonatomic, retain) NSMutableArray<IOSurface *> *held;
@property(nonatomic) BOOL announcing;
@property(nonatomic) unsigned int announcements;
@property(nonatomic) unsigned int window;
@property(nonatomic) unsigned int control;
@end

@implementation BTRCFrameSession
- (instancetype)init {
	if ((self = [super init])) { _held = [NSMutableArray new]; }
	return self;
}
- (void)dealloc {
	[_pending release];
	[_held release];
	[super dealloc];
}
@end

static void pushFrameWake(unsigned int window, unsigned int control) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_CONTROL_ACTIVATED;
	event.window = window;
	event.control = control;
	btrcUIKitPush(&event, NULL);
}

/* XPC delivers on its own queue. The application thread owns the controls.
 * No thread holds this lock while rendering or calling a remote reply. */
static NSMutableDictionary<NSString *, BTRCFrameSession *> *sessions(void) {
	static NSMutableDictionary *table;
	static dispatch_once_t once;
	dispatch_once(&once, ^{ table = [NSMutableDictionary new]; });
	return table;
}

@implementation BTRCSharedFrameService
- (void)deliverFrame:(IOSurface *)surface toEndpoint:(NSString *)address reply:(void (^)(BOOL))reply {
	NSXPCConnection *caller = NSXPCConnection.currentConnection;
	BOOL accepted = NO;
	unsigned int window = 0, control = 0;
	if (caller && address && surface) {
		@synchronized (sessions()) {
			BTRCFrameSession *session = [sessions() objectForKey:address];
			if (session && session.producer == caller.processIdentifier) {
				if (btrcSharedFrameIOSurface((__bridge IOSurfaceRef)surface)) {
					if (!session.announcing) {
						session.pending = surface;
						accepted = YES;
					} else if (session.held.count < BTRC_ANNOUNCED_FRAME_LIMIT) {
						[session.held addObject:surface];
						session.announcements++;
						window = session.window;
						control = session.control;
						accepted = YES;
					}
				}
			}
		}
	}
	/* The queue takes events from any thread. With no window the count waits. */
	if (window) { pushFrameWake(window, control); }
	reply(accepted);
}
@end

@interface BTRCFramePicture : UIImageView {
	char _endpoint[37];
}
@property(nonatomic, copy) NSString *address;
@property(nonatomic) int frameWidth;
@property(nonatomic) int frameHeight;
@property(nonatomic) unsigned int identifier;
@property(nonatomic) BOOL announcing;
@property(nonatomic) unsigned int window;
- (void)disconnect;
- (const char *)listen:(int)producerPid;
@end

@implementation BTRCFramePicture
- (const char *)listen:(int)producerPid {
	[self disconnect];
	if (producerPid <= 0) { return NULL; }
	NSString *address = NSUUID.UUID.UUIDString;
	if (![address getCString:_endpoint maxLength:sizeof(_endpoint) encoding:NSASCIIStringEncoding]) { return NULL; }
	BTRCFrameSession *session = [[BTRCFrameSession new] autorelease];
	session.producer = producerPid;
	session.announcing = _announcing;
	session.window = _window;
	session.control = _identifier;
	self.address = address;
	@synchronized (sessions()) { [sessions() setObject:session forKey:address]; }
	return _endpoint;
}
- (void)disconnect {
	if (_address) {
		@synchronized (sessions()) { [sessions() removeObjectForKey:_address]; }
		self.address = nil;
	}
	self.image = nil;
	_frameWidth = _frameHeight = 0;
}
- (void)dealloc {
	[self disconnect];
	[super dealloc];
}
@end

static BTRCFramePicture *picture(BtrcShimControl *control) {
	return (BTRCFramePicture *)btrcUIKitControl(control)->view;
}

const char *btrcShimFrameTransport(void) { return "iosurface-xpc"; }

BtrcShimControl *btrcShimFrameCreate(unsigned int identifier) {
	__block BtrcShimControl *control = NULL;
	btrcUIKitOnMain(^{
		BTRCFramePicture *view = [[[BTRCFramePicture alloc] initWithFrame:CGRectZero] autorelease];
		view.contentMode = UIViewContentModeScaleAspectFit;
		view.identifier = identifier;
		control = btrcUIKitControlAdopt(BTRC_UIKIT_PICTURE, identifier, view);
	});
	return control;
}

const char *btrcShimFrameListen(BtrcShimControl *control, int producerPid) {
	__block const char *result = NULL;
	btrcUIKitOnMain(^{ result = [picture(control) listen:producerPid]; });
	return result;
}

void btrcShimFrameDisconnect(BtrcShimControl *control) {
	btrcUIKitOnMain(^{ [picture(control) disconnect]; });
}

bool btrcShimFramePresent(BtrcShimControl *control) {
	__block bool accepted = false;
	btrcUIKitOnMain(^{
		BTRCFramePicture *view = picture(control);
		if (!view.address) { return; }
		IOSurface *surface;
		@synchronized (sessions()) {
			BTRCFrameSession *session = [sessions() objectForKey:view.address];
			if (session.held.count) {
				surface = [session.held[0] retain];
				[session.held removeObjectAtIndex:0];
			} else {
				surface = [session.pending retain];
				session.pending = nil;
			}
		}
		if (surface) {
			CIImage *image = [CIImage imageWithIOSurface:(IOSurfaceRef)surface];
			if (image) {
				view.image = [UIImage imageWithCIImage:image];
				view.frameWidth = (int)surface.width;
				view.frameHeight = (int)surface.height;
				accepted = YES;
			}
			[surface release];
		}
	});
	return accepted;
}

void btrcShimFrameAnnounce(BtrcShimControl *control, bool announcing, unsigned int window) {
	btrcUIKitOnMain(^{
		BTRCFramePicture *view = picture(control);
		view.announcing = announcing;
		view.window = announcing ? window : 0;
		if (!view.address) { return; }
		unsigned int waiting = 0;
		@synchronized (sessions()) {
			BTRCFrameSession *session = [sessions() objectForKey:view.address];
			session.announcing = announcing;
			session.window = view.window;
			if (!announcing) { session.announcements = 0; }
			waiting = session.announcements;
		}
		if (waiting && view.window) { pushFrameWake(view.window, view.identifier); }
	});
}

bool btrcShimFrameTakeAnnouncement(BtrcShimControl *control) {
	__block bool taken = false;
	btrcUIKitOnMain(^{
		BTRCFramePicture *view = picture(control);
		if (!view.address) { return; }
		@synchronized (sessions()) {
			BTRCFrameSession *session = [sessions() objectForKey:view.address];
			if (session.announcements) { session.announcements--; taken = true; }
		}
	});
	return taken;
}

int btrcShimFrameWidth(BtrcShimControl *control) {
	__block int width;
	btrcUIKitOnMain(^{ width = picture(control).frameWidth; });
	return width;
}

int btrcShimFrameHeight(BtrcShimControl *control) {
	__block int height;
	btrcUIKitOnMain(^{ height = picture(control).frameHeight; });
	return height;
}
