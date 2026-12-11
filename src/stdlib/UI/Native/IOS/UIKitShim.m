/* The UIKit side of the shim provider, for iOS and iPadOS; ../Shim/Shim.h is
 * the contract.
 *
 * UIKit owns the process: btrcUIKitMain is the program's entry (an app links
 * with -e _btrcUIKitMain), enters UIApplicationMain on the main thread and
 * never returns. The program's own main runs on a thread of its own. Each
 * function of the contract does its work on the main thread and returns when
 * that is done; what a person does comes back as events pushed onto the
 * queue below, which the program polls. No callback enters BTRC.
 *
 * A window is a UIWindow of the scene the program's windows live in, and
 * the scene gives it the whole of itself: the last window shown is the one
 * on the screen. Its content keeps clear of the bars and the sensor housing
 * (the safe area), and is a whole number of points each way. */
#import "UIKitShimPrivate.h"
#include "../Shim/ShimInjectUtil.h"

#import <CoreText/CoreText.h>
#import <GameController/GameController.h>
#import <QuartzCore/CAMetalLayer.h>
#import <QuartzCore/QuartzCore.h>
#import <UniformTypeIdentifiers/UniformTypeIdentifiers.h>
#include <math.h>
#include <pthread.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

enum { BTRC_UIKIT_QUEUE = 16384, BTRC_UIKIT_SCENE_SECONDS = 30 };
static const CFTimeInterval BTRC_UIKIT_SCENE_ARRIVAL_SECONDS = 1.0;
/* How long the system has to grant a pointer lock before the request is
 * answered as refused: UIKit says when a lock changes, never that it will not
 * come. */
static const CFTimeInterval BTRC_UIKIT_LOCK_GRANT_SECONDS = 1.0;
/* How long after the system takes a lock away the shim waits to see whether
 * the scene stopped being the active one, which is the reason it reports. */
static const CFTimeInterval BTRC_UIKIT_LOCK_REASON_SECONDS = 0.1;

struct BtrcShimFolderDialog {
	pthread_mutex_t lock;
	int state;
	char* path;
	id delegate;
	UIViewController* picker;
};

struct BtrcShimFileDialog {
	pthread_mutex_t lock;
	int state;
	char** paths;
	int pathCount;
	id delegate;
	UIViewController* picker;
};

static pthread_mutex_t btrcUIKitScopedLock = PTHREAD_MUTEX_INITIALIZER;
static NSMutableArray<NSURL*>* btrcUIKitScopedURLs;
static bool btrcUIKitScopedCleanupRegistered;

static void btrcUIKitReleaseSecurityScopes(void) {
	pthread_mutex_lock(&btrcUIKitScopedLock);
	for (NSURL* url in btrcUIKitScopedURLs) {
		[url stopAccessingSecurityScopedResource];
	}
	[btrcUIKitScopedURLs release];
	btrcUIKitScopedURLs = nil;
	pthread_mutex_unlock(&btrcUIKitScopedLock);
}

static void btrcUIKitAcquireSecurityScope(NSURL* url) {
	if (url == nil) { return; }
	pthread_mutex_lock(&btrcUIKitScopedLock);
	if (btrcUIKitScopedURLs == nil) {
		btrcUIKitScopedURLs = [[NSMutableArray alloc] init];
	}
	if (!btrcUIKitScopedCleanupRegistered) {
		btrcUIKitScopedCleanupRegistered = true;
		atexit(btrcUIKitReleaseSecurityScopes);
	}
	BOOL alreadyHeld = NO;
	for (NSURL* held in btrcUIKitScopedURLs) {
		if ([held.path isEqualToString:url.path]) {
			alreadyHeld = YES;
			break;
		}
	}
	if (!alreadyHeld && [url startAccessingSecurityScopedResource]) {
		[btrcUIKitScopedURLs addObject:url];
	}
	pthread_mutex_unlock(&btrcUIKitScopedLock);
}

static struct {
	BtrcShimEvent events[BTRC_UIKIT_QUEUE];
	char* texts[BTRC_UIKIT_QUEUE];
	unsigned int head;
	unsigned int count;
	pthread_mutex_t lock;
	pthread_cond_t arrived;
	char* handed;
	unsigned long serial;
} btrcUIKitQueue = {.lock = PTHREAD_MUTEX_INITIALIZER, .arrived = PTHREAD_COND_INITIALIZER};

/* Whether a scene has connected for the program's windows; the scene itself
 * is the main thread's. */
static struct {
	pthread_mutex_t lock;
	pthread_cond_t changed;
	bool connected;
} btrcUIKitSession = {.lock = PTHREAD_MUTEX_INITIALIZER, .changed = PTHREAD_COND_INITIALIZER};

static pthread_t btrcUIKitThread;
static bool btrcUIKitRunning;
static bool btrcUIKitStarted;
static char btrcUIKitFailure[160];
static int btrcUIKitArgumentCount;
static char** btrcUIKitArguments;
static char btrcUIKitOutput[1024];
static volatile unsigned int btrcUIKitModifiers;
static BtrcShimLiveResizeFn btrcUIKitLiveResize;
static int btrcUIKitCursorKind = BTRC_SHIM_CURSOR_DEFAULT;
static BOOL btrcUIKitEdrEnabled = NO;
/* The layer's frames are extended linear (btrcShimWindowSetColorSpace). The
 * Metal driver then owns the layer's color space and its extended range. */
static BOOL btrcUIKitExtendedSpace = NO;

/* The main thread's. */
static UIWindowScene* btrcUIKitScene;
static BOOL btrcUIKitActive;
/* When the scene last became the one a person is using (CACurrentMediaTime). */
static CFTimeInterval btrcUIKitActiveSince;
static BOOL btrcUIKitDark = YES;
static BOOL btrcUIKitWantsSecondScene;
static BOOL btrcUIKitAwaitsSecondScene;
static NSMutableArray<BtrcUIKitWindow*>* btrcUIKitWindows;
static NSMutableArray<BtrcUIKitWindow*>* btrcUIKitShown;
static unsigned int btrcUIKitNextWindow = 1u;

void btrcUIKitFail(const char* message) { snprintf(btrcUIKitFailure, sizeof btrcUIKitFailure, "%s", message); }

const char* btrcShimError(void) { return btrcUIKitFailure; }

void btrcUIKitOnMain(void (^work)(void)) {
	if (pthread_main_np() != 0) { work(); return; }
	dispatch_sync(dispatch_get_main_queue(), work);
}

NSString* btrcUIKitString(const char* text) {
	NSString* string = text == NULL ? nil : [[NSString alloc] initWithUTF8String:text];
	return string != nil ? string : [[NSString alloc] init];
}

/* The queue. */

bool btrcUIKitPush(const BtrcShimEvent* event, const char* text) {
	bool queued = false;
	pthread_mutex_lock(&btrcUIKitQueue.lock);
	if (btrcUIKitQueue.count < BTRC_UIKIT_QUEUE) {
		unsigned int slot = (btrcUIKitQueue.head + btrcUIKitQueue.count) % BTRC_UIKIT_QUEUE;
		btrcUIKitQueue.events[slot] = *event;
		if (btrcUIKitQueue.events[slot].timestampNs == 0ULL) { btrcUIKitQueue.events[slot].timestampNs = btrcShimTicksNS(); }
		btrcUIKitQueue.events[slot].text = NULL;
		btrcUIKitQueue.texts[slot] = text == NULL ? NULL : strdup(text);
		btrcUIKitQueue.count++;
		queued = true;
	}
	btrcUIKitQueue.serial++;
	pthread_cond_broadcast(&btrcUIKitQueue.arrived);
	pthread_mutex_unlock(&btrcUIKitQueue.lock);
	return queued;
}

void btrcUIKitPushWindow(BtrcUIKitWindow* window, unsigned int type) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = type;
	event.window = window->identifier;
	btrcUIKitPush(&event, NULL);
}

void btrcUIKitPushControl(BtrcUIKitControl* control, unsigned int type, int data, double value, NSString* text) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = type;
	event.window = control->window == nil ? 0u : control->window->identifier;
	event.control = control->identifier;
	event.data1 = data;
	event.value = value;
	btrcUIKitPush(&event, text == nil ? NULL : text.UTF8String);
}

static int btrcUIKitPop(BtrcShimEvent* out) {
	int popped = 0;
	free(btrcUIKitQueue.handed);
	btrcUIKitQueue.handed = NULL;
	if (btrcUIKitQueue.count > 0u) {
		unsigned int slot = btrcUIKitQueue.head;
		*out = btrcUIKitQueue.events[slot];
		btrcUIKitQueue.handed = btrcUIKitQueue.texts[slot];
		btrcUIKitQueue.texts[slot] = NULL;
		out->text = btrcUIKitQueue.handed;
		btrcUIKitQueue.head = (btrcUIKitQueue.head + 1u) % BTRC_UIKIT_QUEUE;
		btrcUIKitQueue.count--;
		popped = 1;
	}
	return popped;
}

/* The main thread runs by itself: there is nothing to let run before looking. */
int btrcShimPollEvent(BtrcShimEvent* out) {
	pthread_mutex_lock(&btrcUIKitQueue.lock);
	int popped = btrcUIKitPop(out);
	pthread_mutex_unlock(&btrcUIKitQueue.lock);
	return popped;
}

static struct timespec btrcUIKitDeadline(int milliseconds) {
	struct timespec deadline;
	clock_gettime(CLOCK_REALTIME, &deadline);
	deadline.tv_sec += milliseconds / 1000;
	deadline.tv_nsec += (long)(milliseconds % 1000) * 1000000L;
	if (deadline.tv_nsec >= 1000000000L) { deadline.tv_sec++; deadline.tv_nsec -= 1000000000L; }
	return deadline;
}

int btrcShimWaitEvent(BtrcShimEvent* out, int timeoutMilliseconds) {
	pthread_mutex_lock(&btrcUIKitQueue.lock);
	if (btrcUIKitQueue.count == 0u) {
		if (timeoutMilliseconds < 0) { pthread_cond_wait(&btrcUIKitQueue.arrived, &btrcUIKitQueue.lock); }
		else if (timeoutMilliseconds > 0) {
			struct timespec deadline = btrcUIKitDeadline(timeoutMilliseconds);
			pthread_cond_timedwait(&btrcUIKitQueue.arrived, &btrcUIKitQueue.lock, &deadline);
		}
	}
	int popped = btrcUIKitPop(out);
	pthread_mutex_unlock(&btrcUIKitQueue.lock);
	return popped;
}

bool btrcShimPushWake(void) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_USER;
	return btrcUIKitPush(&event, NULL);
}

/* Keys. UIKey's codes are the keyboard page's usages. */

static unsigned int btrcUIKitKey(UIKeyboardHIDUsage usage) {
	switch (usage) {
	case UIKeyboardHIDUsageKeyboardEscape: return BTRC_SHIM_KEY_ESCAPE;
	case UIKeyboardHIDUsageKeyboardReturnOrEnter: return BTRC_SHIM_KEY_RETURN;
	case UIKeyboardHIDUsageKeypadEnter: return BTRC_SHIM_KEY_KP_ENTER;
	case UIKeyboardHIDUsageKeyboardSpacebar: return BTRC_SHIM_KEY_SPACE;
	case UIKeyboardHIDUsageKeyboardLeftArrow: return BTRC_SHIM_KEY_LEFT;
	case UIKeyboardHIDUsageKeyboardRightArrow: return BTRC_SHIM_KEY_RIGHT;
	case UIKeyboardHIDUsageKeyboardUpArrow: return BTRC_SHIM_KEY_UP;
	case UIKeyboardHIDUsageKeyboardDownArrow: return BTRC_SHIM_KEY_DOWN;
	case UIKeyboardHIDUsageKeyboardTab: return BTRC_SHIM_KEY_TAB;
	case UIKeyboardHIDUsageKeyboardDeleteOrBackspace: return BTRC_SHIM_KEY_BACKSPACE;
	case UIKeyboardHIDUsageKeyboardDeleteForward: return BTRC_SHIM_KEY_DELETE;
	case UIKeyboardHIDUsageKeyboardPageUp: return BTRC_SHIM_KEY_PAGE_UP;
	case UIKeyboardHIDUsageKeyboardPageDown: return BTRC_SHIM_KEY_PAGE_DOWN;
	case UIKeyboardHIDUsageKeyboardF10: return BTRC_SHIM_KEY_F10;
	case UIKeyboardHIDUsageKeyboardApplication: return BTRC_SHIM_KEY_MENU;
	case UIKeyboardHIDUsageKeyboardHome: return BTRC_SHIM_KEY_HOME;
	case UIKeyboardHIDUsageKeyboardEnd: return BTRC_SHIM_KEY_END;
	case UIKeyboardHIDUsageKeyboardLeftShift: return BTRC_SHIM_KEY_LSHIFT;
	case UIKeyboardHIDUsageKeyboardRightShift: return BTRC_SHIM_KEY_RSHIFT;
	case UIKeyboardHIDUsageKeyboardLeftAlt: return BTRC_SHIM_KEY_LALT;
	case UIKeyboardHIDUsageKeyboardRightAlt: return BTRC_SHIM_KEY_RALT;
	case UIKeyboardHIDUsageKeyboardA: return BTRC_SHIM_KEY_A;
	case UIKeyboardHIDUsageKeyboardC: return BTRC_SHIM_KEY_C;
	case UIKeyboardHIDUsageKeyboardV: return BTRC_SHIM_KEY_V;
	default: return BTRC_SHIM_KEY_UNKNOWN;
	}
}

/* Printable keys as their unshifted character; Shim.h's named codes. */
static unsigned int btrcUIKitScancode(UIKeyboardHIDUsage usage) {
	if (usage >= UIKeyboardHIDUsageKeyboard1 && usage <= UIKeyboardHIDUsageKeyboard9) { return '1' + (unsigned int)(usage - UIKeyboardHIDUsageKeyboard1); }
	if (usage >= UIKeyboardHIDUsageKeyboardA && usage <= UIKeyboardHIDUsageKeyboardZ) { return (unsigned int)'a' + (unsigned int)(usage - UIKeyboardHIDUsageKeyboardA); }
	switch (usage) {
	case UIKeyboardHIDUsageKeyboardHyphen: return '-';
	case UIKeyboardHIDUsageKeyboardEqualSign: return '=';
	case UIKeyboardHIDUsageKeyboardComma: return ',';
	case UIKeyboardHIDUsageKeyboardPeriod: return '.';
	case UIKeyboardHIDUsageKeyboardSlash: return '/';
	case UIKeyboardHIDUsageKeyboardBackslash: return '\\';
	case UIKeyboardHIDUsageKeyboard0: return '0';
	case UIKeyboardHIDUsageKeyboardOpenBracket: return BTRC_SHIM_SCANCODE_LEFTBRACKET;
	case UIKeyboardHIDUsageKeyboardCloseBracket: return BTRC_SHIM_SCANCODE_RIGHTBRACKET;
	case UIKeyboardHIDUsageKeyboardDeleteOrBackspace: return BTRC_SHIM_SCANCODE_BACKSPACE;
	case UIKeyboardHIDUsageKeyboardLeftArrow: return BTRC_SHIM_SCANCODE_LEFT;
	case UIKeyboardHIDUsageKeyboardEnd: return BTRC_SHIM_SCANCODE_END;
	default: return 0u;
	}
}

static unsigned int btrcUIKitModifierBits(UIKeyModifierFlags flags) {
	return ((flags & UIKeyModifierShift) != 0 ? BTRC_SHIM_MOD_SHIFT : 0u) | ((flags & UIKeyModifierControl) != 0 ? BTRC_SHIM_MOD_CTRL : 0u) | ((flags & UIKeyModifierAlternate) != 0 ? BTRC_SHIM_MOD_ALT : 0u) |
		((flags & UIKeyModifierCommand) != 0 ? BTRC_SHIM_MOD_GUI : 0u);
}

unsigned int btrcShimModState(void) { return btrcUIKitModifiers; }

/* Windows. */

static BtrcUIKitWindow* btrcUIKitTop(void) { return btrcUIKitShown.lastObject; }

/* How many times a window has been put on show. */
static int btrcUIKitShows;

/* The alert on show, and what the program's thread waits on for it. */
static UIAlertController* btrcUIKitAlert;
static dispatch_semaphore_t btrcUIKitAlertDismissed;

static void btrcUIKitAlertFinished(void) {
	if (btrcUIKitAlert == nil) { return; }
	[btrcUIKitAlert release];
	btrcUIKitAlert = nil;
	dispatch_semaphore_signal(btrcUIKitAlertDismissed);
}

/* YES when the key was the alert's: Return and Escape dismiss it. */
static BOOL btrcUIKitAlertKeyDown(unsigned int key) {
	if (btrcUIKitAlert == nil) { return NO; }
	if (key != BTRC_SHIM_KEY_RETURN && key != BTRC_SHIM_KEY_KP_ENTER && key != BTRC_SHIM_KEY_ESCAPE) { return NO; }
	if (!btrcUIKitAlert.beingDismissed) { [btrcUIKitAlert dismissViewControllerAnimated:YES completion:^{ btrcUIKitAlertFinished(); }]; }
	return YES;
}

static BOOL btrcUIKitPointerAttached = NO;

static void btrcUIKitPushPointer(BtrcUIKitWindow* window, unsigned int type, CGPoint at, unsigned int button, unsigned int clicks, int down, unsigned int modifiers, unsigned int directTouch) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = type;
	event.window = window->identifier;
	event.x = (float)at.x;
	event.y = (float)at.y;
	event.button = button;
	event.clicks = clicks;
	event.down = down;
	event.modifiers = modifiers;
	event.timestampNs = btrcShimTicksNS();
	event.pointerDirectTouch = directTouch;
	btrcUIKitPush(&event, NULL);
}

/* The view a window's drawn content is presented on: a CAMetalLayer in the
 * view's first subview, beneath the controls' slots, which are the subviews
 * after it. The layer is its own and no view's backing layer, because the
 * program's thread configures and presents it, and UIKit lets only the main
 * thread touch a layer a view answers for. */
#if defined(__IPHONE_13_4)
@interface BtrcUIKitPointerDelegate : NSObject <UIPointerInteractionDelegate>
@end

static UIBezierPath* btrcUIKitCrosshairPath(void) {
	UIBezierPath* path = [UIBezierPath bezierPathWithRect:CGRectMake(-8.0, -1.0, 16.0, 2.0)];
	[path appendPath:[UIBezierPath bezierPathWithRect:CGRectMake(-1.0, -8.0, 2.0, 16.0)]];
	return path;
}

static UIBezierPath* btrcUIKitResizePath(BOOL horizontal, BOOL diagonal, BOOL flip) {
	UIBezierPath* path = [UIBezierPath bezierPath];
	if (diagonal) {
		CGFloat s = flip ? -1.0 : 1.0;
		[path moveToPoint:CGPointMake(-7.0, -7.0 * s)];
		[path addLineToPoint:CGPointMake(7.0, 7.0 * s)];
		[path addLineToPoint:CGPointMake(2.0, 7.0 * s)];
		[path addLineToPoint:CGPointMake(7.0, 2.0 * s)];
		[path moveToPoint:CGPointMake(-7.0, -7.0 * s)];
		[path addLineToPoint:CGPointMake(-2.0, -7.0 * s)];
		[path addLineToPoint:CGPointMake(-7.0, -2.0 * s)];
	} else if (horizontal) {
		[path moveToPoint:CGPointMake(-9.0, 0.0)];
		[path addLineToPoint:CGPointMake(-5.0, -4.0)];
		[path addLineToPoint:CGPointMake(-5.0, -1.5)];
		[path addLineToPoint:CGPointMake(5.0, -1.5)];
		[path addLineToPoint:CGPointMake(5.0, -4.0)];
		[path addLineToPoint:CGPointMake(9.0, 0.0)];
		[path addLineToPoint:CGPointMake(5.0, 4.0)];
		[path addLineToPoint:CGPointMake(5.0, 1.5)];
		[path addLineToPoint:CGPointMake(-5.0, 1.5)];
		[path addLineToPoint:CGPointMake(-5.0, 4.0)];
		[path closePath];
	} else {
		[path moveToPoint:CGPointMake(0.0, -9.0)];
		[path addLineToPoint:CGPointMake(-4.0, -5.0)];
		[path addLineToPoint:CGPointMake(-1.5, -5.0)];
		[path addLineToPoint:CGPointMake(-1.5, 5.0)];
		[path addLineToPoint:CGPointMake(-4.0, 5.0)];
		[path addLineToPoint:CGPointMake(0.0, 9.0)];
		[path addLineToPoint:CGPointMake(4.0, 5.0)];
		[path addLineToPoint:CGPointMake(1.5, 5.0)];
		[path addLineToPoint:CGPointMake(1.5, -5.0)];
		[path addLineToPoint:CGPointMake(4.0, -5.0)];
		[path closePath];
	}
	return path;
}

@implementation BtrcUIKitPointerDelegate
- (UIPointerStyle *)pointerInteraction:(UIPointerInteraction *)interaction styleForRegion:(UIPointerRegion *)region API_AVAILABLE(ios(13.4)) {
	(void)interaction;
	(void)region;
	switch (btrcUIKitCursorKind) {
	case BTRC_SHIM_CURSOR_TEXT:
		return [UIPointerStyle styleWithShape:[UIPointerShape beamWithPreferredLength:18.0 axis:UIAxisVertical] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_POINTER:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithRoundedRect:CGRectMake(-10.0, -10.0, 20.0, 20.0) cornerRadius:10.0] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_CROSSHAIR:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithPath:btrcUIKitCrosshairPath()] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_RESIZE_EW:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithPath:btrcUIKitResizePath(YES, NO, NO)] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_RESIZE_NS:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithPath:btrcUIKitResizePath(NO, NO, NO)] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_OPEN_HAND:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithRoundedRect:CGRectMake(-11.0, -11.0, 22.0, 22.0) cornerRadius:11.0] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_CLOSED_HAND:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithRoundedRect:CGRectMake(-7.0, -7.0, 14.0, 14.0) cornerRadius:7.0] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_RESIZE_NWSE:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithPath:btrcUIKitResizePath(NO, YES, NO)] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_RESIZE_NESW:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithPath:btrcUIKitResizePath(NO, YES, YES)] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_COPY:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithPath:btrcUIKitCrosshairPath()] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_MOVE:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithRoundedRect:CGRectMake(-10.0, -10.0, 20.0, 20.0) cornerRadius:10.0] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_NOT_ALLOWED:
		return [UIPointerStyle styleWithShape:[UIPointerShape shapeWithRoundedRect:CGRectMake(-8.0, -8.0, 16.0, 16.0) cornerRadius:8.0] constrainedAxes:UIAxisNeither];
	case BTRC_SHIM_CURSOR_NONE:
		return [UIPointerStyle hiddenPointerStyle];
	default:
		return [UIPointerStyle systemPointerStyle];
	}
}
@end
static BtrcUIKitPointerDelegate *btrcUIKitPointerDelegate = nil;
#endif

@interface BtrcUIKitContentView : UIView {
@public
	CAMetalLayer* metal;
	UIView* surface;
#if defined(__IPHONE_13_4)
	UIPointerInteraction* pointerInteraction;
#endif
}
@end

@implementation BtrcUIKitContentView
- (instancetype)initWithFrame:(CGRect)frame {
	self = [super initWithFrame:frame];
	if (self == nil) { return nil; }
	surface = [[UIView alloc] initWithFrame:self.bounds];
	surface.userInteractionEnabled = NO;
	metal = [[CAMetalLayer alloc] init];
	metal.opaque = YES;
	metal.frame = surface.bounds;
	/* It follows the view at once: nothing of it animates. */
	metal.actions = @{@"bounds" : NSNull.null, @"position" : NSNull.null, @"contents" : NSNull.null, @"contentsScale" : NSNull.null, @"hidden" : NSNull.null};
	[surface.layer addSublayer:metal];
	[self addSubview:surface];
#if defined(__IPHONE_13_4)
	if (@available(iOS 13.4, *)) {
		if (btrcUIKitPointerDelegate == nil) {
			btrcUIKitPointerDelegate = [[BtrcUIKitPointerDelegate alloc] init];
		}
		pointerInteraction = [[UIPointerInteraction alloc] initWithDelegate:btrcUIKitPointerDelegate];
		[self addInteraction:pointerInteraction];
	}
#endif
	return self;
}

- (void)dealloc {
#if defined(__IPHONE_13_4)
	if (pointerInteraction != nil) {
		[self removeInteraction:pointerInteraction];
		[pointerInteraction release];
	}
#endif
	[metal removeFromSuperlayer];
	[metal release];
	[surface release];
	[super dealloc];
}

- (void)layoutSubviews {
	[super layoutSubviews];
	if (!CGRectEqualToRect(surface.frame, self.bounds)) { surface.frame = self.bounds; }
	if (!CGRectEqualToRect(metal.frame, surface.bounds)) { metal.frame = surface.bounds; }
}
@end

/* A window's root: it fills the scene, keeps the content inside the safe
 * area, and hears the keyboard's close request. UIKit asks it what the
 * window's modes want of the system. */
@interface BtrcUIKitRootController : UIViewController {
@public
	BtrcUIKitWindow* owner;
	/* BTRC_SHIM_WINDOW_MODE_FULL_SCREEN is on: no status bar, and the home
	 * indicator hides itself. */
	BOOL fullScreen;
	/* The window asks for the pointer lock, or has it. */
	BOOL lockWanted;
}
@end

@interface BtrcUIKitSheetController : UIViewController <UIAdaptivePresentationControllerDelegate> {
@public
	BtrcUIKitWindow* owner;
}
@end

/* The UIWindow itself: what a person does reaches the program's queue before
 * any view acts on it. */
@interface BtrcUIKitNativeWindow : UIWindow <UIGestureRecognizerDelegate> {
@public
	BtrcUIKitWindow* owner;
	/* The finger or button a press began with; compared, never used. */
	UITouch* primary;
	BOOL pressed;
	unsigned int primaryButton;
	NSMutableSet<NSNumber*>* held;
	/* The keys the controls took, whose release is theirs too. */
	NSMutableSet<NSNumber*>* taken;
	/* Each finger's touch number, by the UITouch it is while it lasts. */
	NSMutableDictionary<NSValue*, NSNumber*>* touchNumbers;
	long long nextTouch;
	unsigned long hoverGeneration;
	/* How far the wheel's gesture under way has turned, of which every report is the whole. */
	CGPoint turned;
	/* A bit for each button the program has been told is down (1u << button). */
	unsigned int buttons;
}
- (void)button:(unsigned int)button down:(BOOL)down at:(CGPoint)at clicks:(unsigned int)clicks modifiers:(unsigned int)modifiers direct:(unsigned int)direct;
- (void)releaseMouseButtons;
- (BOOL)observePresses:(UIPressesEvent*)event;
- (void)observeHover:(UIHoverGestureRecognizer*)hover;
- (void)observeScroll:(UIPanGestureRecognizer*)scroll;
- (void)observePinch:(UIPinchGestureRecognizer*)pinch;
@end

/* The pointer lock, of which the scene has one. The main thread's.
 *
 * A window asks by having its root controller prefer the lock; the system
 * grants it or not, and says so only when the scene's UIPointerLockState
 * changes. While the lock is on, the mouse's own movement comes from
 * GameController's GCMouse. */
/* The window that asked for the lock or has it; not retained. */
static BtrcUIKitWindow* btrcUIKitLockOwner;
/* The last BTRC_SHIM_EVENT_WINDOW_MODE_CHANGED for the lock said on. */
static BOOL btrcUIKitLockOn;
/* What the scene's UIPointerLockState last said. */
static BOOL btrcUIKitLockHeld;
/* Counts every request and every end, so a block that waited knows whether
 * the request it waited for is still the one under way. */
static unsigned long btrcUIKitLockAsk;

static BOOL btrcUIKitLocked(BtrcUIKitWindow* window) { return window != nil && btrcUIKitLockOn && btrcUIKitLockOwner == window; }
static BOOL btrcUIKitMouseTellsButtons(void);
static void btrcUIKitLockEnd(int reason, BOOL report);
static void btrcUIKitFocusLost(BtrcUIKitWindow* window);

static void btrcUIKitPushMode(BtrcUIKitWindow* window, int mode, BOOL on, int reason) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_WINDOW_MODE_CHANGED;
	event.window = window->identifier;
	event.data1 = mode;
	event.data2 = reason;
	event.down = on ? 1 : 0;
	btrcUIKitPush(&event, NULL);
}

@implementation BtrcUIKitWindow
- (instancetype)initWithTitle:(NSString*)name width:(int)width height:(int)height {
	self = [super init];
	if (self == nil) { return nil; }
	identifier = btrcUIKitNextWindow++;
	title = [name copy];
	askedWidth = width;
	askedHeight = height;
	placed = [[NSMutableArray alloc] init];
	BtrcUIKitNativeWindow* window = [[BtrcUIKitNativeWindow alloc] initWithWindowScene:btrcUIKitScene];
	window->owner = self;
	window->held = [[NSMutableSet alloc] init];
	window->taken = [[NSMutableSet alloc] init];
	window->touchNumbers = [[NSMutableDictionary alloc] init];
	window->nextTouch = 1;
	native = window;
	BtrcUIKitRootController* root = [[BtrcUIKitRootController alloc] init];
	root->owner = self;
	window.rootViewController = root;
	[root release];
	window.overrideUserInterfaceStyle = btrcUIKitDark ? UIUserInterfaceStyleDark : UIUserInterfaceStyleLight;
	content = [[BtrcUIKitContentView alloc] initWithFrame:CGRectMake(0.0, 0.0, (CGFloat)width, (CGFloat)height)];
	((BtrcUIKitContentView*)content)->metal.contentsScale = btrcUIKitScene.screen.scale;
	[root.view addSubview:content];
	UIHoverGestureRecognizer* hover = [[UIHoverGestureRecognizer alloc] initWithTarget:window action:@selector(observeHover:)];
	[content addGestureRecognizer:hover];
	[hover release];
	/* A wheel and a trackpad's two fingers, never a finger on the screen. */
	UIPanGestureRecognizer* scroll = [[UIPanGestureRecognizer alloc] initWithTarget:window action:@selector(observeScroll:)];
	scroll.allowedScrollTypesMask = UIScrollTypeMaskAll;
	scroll.allowedTouchTypes = @[];
	scroll.cancelsTouchesInView = NO;
	scroll.delegate = window;
	[content addGestureRecognizer:scroll];
	[scroll release];
	/* Indirect trackpad pinch runs simultaneously alongside scroll without cancelling touches. */
	UIPinchGestureRecognizer* pinch = [[UIPinchGestureRecognizer alloc] initWithTarget:window action:@selector(observePinch:)];
	pinch.allowedTouchTypes = @[@(UITouchTypeIndirect), @(UITouchTypeIndirectPointer)];
	pinch.cancelsTouchesInView = NO;
	pinch.delegate = window;
	[content addGestureRecognizer:pinch];
	[pinch release];
	return self;
}

- (void)dealloc {
	[title release];
	[placed release];
	[sheetController release];
	[content release];
	[native release];
	free(placing);
	free(rectangles);
	[super dealloc];
}

/* One request a press of Command-W, whichever of UIKit's two ways of hearing
 * the key reaches here first. */
- (void)closeRequested {
	CFTimeInterval now = CACurrentMediaTime();
	if (now - closeAsked < 0.25) { return; }
	closeAsked = now;
	btrcUIKitPushWindow(self, BTRC_SHIM_EVENT_WINDOW_CLOSE_REQUESTED);
}

/* The content is the safe area's whole points, once the window has been
 * shown; a new size is the program's to hear of. */
- (void)settle {
	if (!sized) { return; }
	UIView* root = sheetController != nil ? sheetController.view : native.rootViewController.view;
	CGRect safe = root.safeAreaLayoutGuide.layoutFrame;
	CGRect frame = CGRectMake(safe.origin.x, safe.origin.y, floor(safe.size.width), floor(safe.size.height));
	if (frame.size.width <= 0.0 || frame.size.height <= 0.0) { return; }
	CGFloat scale = (sheetController != nil ? sheetController.traitCollection.displayScale : native.traitCollection.displayScale);
	CAMetalLayer* metal = ((BtrcUIKitContentView*)content)->metal;
	BOOL changed = !CGSizeEqualToSize(content.frame.size, frame.size) || (scale > 0.0 && metal.contentsScale != scale);
	if (scale > 0.0) { metal.contentsScale = scale; }
	if (!CGRectEqualToRect(content.frame, frame)) {
		content.frame = frame;
		[content layoutIfNeeded];
	}
	if (changed || !announced) {
		announced = YES;
		btrcUIKitPushWindow(self, BTRC_SHIM_EVENT_WINDOW_RESIZED);
		btrcUIKitPushWindow(self, BTRC_SHIM_EVENT_WINDOW_PIXEL_SIZE_CHANGED);
		btrcUIKitPushWindow(self, BTRC_SHIM_EVENT_WINDOW_EXPOSED);
	}
}
@end

static UIColor* btrcUIKitWindowBackground(BtrcUIKitWindow* window, UITraitCollection* traits) {
	BOOL dark = btrcUIKitDark;
	if (window != nil) {
		if (window->hasCustomAppearance) {
			dark = window->customDark;
		} else if (window->native.overrideUserInterfaceStyle == UIUserInterfaceStyleUnspecified) {
			dark = traits.userInterfaceStyle == UIUserInterfaceStyleDark;
		}
	}
	return dark ? [UIColor colorWithRed:0.118 green:0.118 blue:0.129 alpha:1.0] : [UIColor colorWithRed:0.933 green:0.933 blue:0.941 alpha:1.0];
}

static NSArray<UIKeyCommand*>* btrcUIKitBuildKeyCommands(void) {
	NSMutableArray<UIKeyCommand*>* commands = [NSMutableArray array];
	UIKeyCommand* close = [UIKeyCommand keyCommandWithInput:@"w" modifierFlags:UIKeyModifierCommand action:@selector(btrcCloseRequested:)];
	close.wantsPriorityOverSystemBehavior = YES;
	close.discoverabilityTitle = @"Close Window";
	[commands addObject:close];
	NSArray<UIKeyCommand*>* menuCommands = btrcUIKitMenuKeyCommands();
	if (menuCommands.count > 0u) {
		[commands addObjectsFromArray:menuCommands];
	}
	return commands;
}

@implementation BtrcUIKitRootController
- (void)loadView {
	UIView* view = [[UIView alloc] initWithFrame:CGRectZero];
	self.view = view;
	[view release];
}

- (void)viewDidLayoutSubviews {
	[super viewDidLayoutSubviews];
	self.view.backgroundColor = btrcUIKitWindowBackground(owner, self.traitCollection);
	[owner settle];
}

- (void)viewSafeAreaInsetsDidChange {
	[super viewSafeAreaInsetsDidChange];
	[self.view setNeedsLayout];
}

- (void)viewWillTransitionToSize:(CGSize)size withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator {
	[super viewWillTransitionToSize:size withTransitionCoordinator:coordinator];
	BtrcUIKitWindow* win = owner;
	if (win == nil) { return; }
	btrcUIKitPushWindow(win, BTRC_SHIM_EVENT_WINDOW_LIVE_RESIZE_START);
	if (coordinator != nil) {
		[coordinator animateAlongsideTransition:nil completion:^(id<UIViewControllerTransitionCoordinatorContext> context) {
			(void)context;
			btrcUIKitPushWindow(win, BTRC_SHIM_EVENT_WINDOW_LIVE_RESIZE_END);
		}];
	} else {
		btrcUIKitPushWindow(win, BTRC_SHIM_EVENT_WINDOW_LIVE_RESIZE_END);
	}
}

/* Command-W and menu bar shortcuts are listed here for hardware keyboards on
 * iPhone and iPad alike. */
- (NSArray<UIKeyCommand*>*)keyCommands {
	return btrcUIKitBuildKeyCommands();
}

- (void)btrcCloseRequested:(id)sender {
	(void)sender;
	if (owner != nil) { [owner closeRequested]; }
}

- (void)btrcChooseMenuCommand:(UIKeyCommand*)command {
	btrcUIKitMenuCommand(command);
}

- (BOOL)prefersStatusBarHidden { return fullScreen; }

- (BOOL)prefersHomeIndicatorAutoHidden { return fullScreen; }

- (UIRectEdge)preferredScreenEdgesDeferringSystemGestures { return fullScreen ? (UIRectEdgeTop | UIRectEdgeLeft | UIRectEdgeRight) : UIRectEdgeNone; }

- (BOOL)prefersPointerLocked { return lockWanted; }
@end

@implementation BtrcUIKitSheetController
- (void)loadView {
	UIView* view = [[UIView alloc] initWithFrame:CGRectZero];
	self.view = view;
	[view release];
}

- (void)viewDidLayoutSubviews {
	[super viewDidLayoutSubviews];
	self.view.backgroundColor = btrcUIKitWindowBackground(owner, self.traitCollection);
	[owner settle];
}

- (void)viewSafeAreaInsetsDidChange {
	[super viewSafeAreaInsetsDidChange];
	[self.view setNeedsLayout];
}

- (NSArray<UIKeyCommand*>*)keyCommands {
	return btrcUIKitBuildKeyCommands();
}

- (void)btrcCloseRequested:(id)sender {
	(void)sender;
	if (owner != nil) { [owner closeRequested]; }
}

- (void)btrcChooseMenuCommand:(UIKeyCommand*)command {
	btrcUIKitMenuCommand(command);
}

- (void)presentationControllerDidDismiss:(UIPresentationController*)presentationController {
	(void)presentationController;
	BtrcUIKitWindow* window = owner;
	if (window == nil) { return; }
	owner = nil;
	BOOL top = btrcUIKitTop() == window;
	btrcUIKitControlsLeave(window);
	[window->content removeFromSuperview];
	[window->native.rootViewController.view addSubview:window->content];
	UIViewController* oldSheet = window->sheetController;
	window->sheetController = nil;
	window->sheetParent = nil;
	[oldSheet release];
	[btrcUIKitShown removeObject:window];
	if (top) { btrcUIKitFocusLost(window); }
	btrcUIKitPushWindow(window, BTRC_SHIM_EVENT_WINDOW_CLOSE_REQUESTED);
	btrcUIKitPushWindow(window, BTRC_SHIM_EVENT_WINDOW_HIDDEN);
	BtrcUIKitWindow* next = btrcUIKitTop();
	if (top && next != nil && btrcUIKitActive) { btrcUIKitPushWindow(next, BTRC_SHIM_EVENT_WINDOW_FOCUS_GAINED); }
}
@end

@implementation BtrcUIKitNativeWindow
- (void)dealloc {
	[held release];
	[taken release];
	[touchNumbers release];
	[super dealloc];
}

/* Points are in content coordinates. UIKit identifies pointer and indirect touches separately. */
- (void)pushTouchFrame:(UIEvent*)event {
	NSArray<UITouch*>* touches = event.allTouches.allObjects;
	NSUInteger count = touches.count;
	NSUInteger index = 0;
	for (UITouch* touch in touches) {
		NSValue* key = [NSValue valueWithNonretainedObject:touch];
		NSNumber* number = touchNumbers[key];
		if (number == nil) {
			number = @(nextTouch++);
			touchNumbers[key] = number;
		}
		unsigned int phase = BTRC_SHIM_TOUCH_STATIONARY;
		switch (touch.phase) {
		case UITouchPhaseBegan: phase = BTRC_SHIM_TOUCH_BEGAN; break;
		case UITouchPhaseMoved: phase = BTRC_SHIM_TOUCH_MOVED; break;
		case UITouchPhaseEnded: phase = BTRC_SHIM_TOUCH_ENDED; break;
		case UITouchPhaseCancelled: phase = BTRC_SHIM_TOUCH_CANCELLED; break;
		default: break;
		}
		if (phase == BTRC_SHIM_TOUCH_ENDED || phase == BTRC_SHIM_TOUCH_CANCELLED) { [touchNumbers removeObjectForKey:key]; }
		CGPoint at = [touch locationInView:owner->content];
		BtrcShimEvent frame;
		memset(&frame, 0, sizeof frame);
		frame.type = BTRC_SHIM_EVENT_TOUCH;
		frame.window = owner->identifier;
		frame.x = (float)at.x;
		frame.y = (float)at.y;
		frame.modifiers = btrcUIKitModifierBits(event.modifierFlags);
		frame.touchId = number.longLongValue;
		frame.touchPhase = phase;
		bool indirect = touch.type == UITouchTypeIndirect || touch.type == UITouchTypeIndirectPointer;
		if (indirect) { btrcUIKitPointerAttached = YES; }
		frame.touchKind = indirect ? BTRC_SHIM_TOUCH_INDIRECT : BTRC_SHIM_TOUCH_DIRECT;
		CGSize surface = owner->content.bounds.size;
		frame.touchWidth = surface.width; frame.touchHeight = surface.height;
		frame.touchX = surface.width > 0 ? at.x / surface.width : 0;
		frame.touchY = surface.height > 0 ? at.y / surface.height : 0;
		frame.touchTime = touch.timestamp;
		frame.touchRemaining = (unsigned int)(count - ++index);
		btrcUIKitPush(&frame, NULL);
	}
}

- (void)leave {
	if (owner != nil && owner->pointerInside) {
		owner->pointerInside = NO;
		btrcUIKitPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_MOUSE_LEAVE);
	}
}

/* Where the pointer or the finger is now; NO when that is outside the content. */
- (BOOL)pointAt:(CGPoint)at {
	hoverGeneration++;
	if (!CGRectContainsPoint(owner->content.bounds, at)) {
		[self leave];
		return NO;
	}
	if (!owner->pointerInside) {
		owner->pointerInside = YES;
		btrcUIKitPushWindow(owner, BTRC_SHIM_EVENT_WINDOW_MOUSE_ENTER);
	}
	owner->pointer = at;
	return YES;
}

/* A button went down or up. While the pointer is locked the mouse tells of
 * its own buttons and a press that began before the lock is UIKit's to end,
 * so two sources may tell of one change: the program hears of it once. */
- (void)button:(unsigned int)button down:(BOOL)down at:(CGPoint)at clicks:(unsigned int)clicks modifiers:(unsigned int)modifiers direct:(unsigned int)direct {
	unsigned int bit = 1u << button;
	BOOL told = (buttons & bit) != 0u;
	if (told ? down : !down) { return; }
	buttons = down ? (buttons | bit) : (buttons & ~bit);
	btrcUIKitPushPointer(owner, down ? BTRC_SHIM_EVENT_MOUSE_BUTTON_DOWN : BTRC_SHIM_EVENT_MOUSE_BUTTON_UP, at, button, clicks, down ? 1 : 0, modifiers, direct);
}

/* The lock is over and the mouse tells of its buttons no more: those it left
 * down are let go, but for the one a touch of UIKit's still holds. */
- (void)releaseMouseButtons {
	if (owner == nil) { return; }
	for (unsigned int button = 1u; button <= 3u; button++) {
		if (pressed && primaryButton == button) { continue; }
		[self button:button down:NO at:owner->pointer clicks:1u modifiers:btrcUIKitModifiers direct:0u];
	}
}

- (void)observeTouches:(UIEvent*)event {
	unsigned int modifiers = btrcUIKitModifierBits(event.modifierFlags);
	[self pushTouchFrame:event];
	/* BTRC_SHIM_EVENT_MOUSE_MOTION is not sent while the pointer is locked. */
	BOOL locked = btrcUIKitLocked(owner);
	for (UITouch* touch in event.allTouches) {
		if (touch.phase == UITouchPhaseBegan && primary == nil) { primary = touch; }
		if (touch != primary) { continue; }
		unsigned int directTouch = (touch.type == UITouchTypeDirect) ? 1u : 0u;
		if (!directTouch) { btrcUIKitPointerAttached = YES; }
		/* A locked pointer presses where it was held, whatever UIKit says of it. */
		BOOL heldPointer = locked && touch.type == UITouchTypeIndirectPointer;
		CGPoint at = heldPointer ? owner->pointer : [touch locationInView:owner->content];
		BOOL within = heldPointer || [self pointAt:at];
		switch (touch.phase) {
		case UITouchPhaseBegan:
			btrcUIKitControlsTouchDown();
			/* The locked mouse tells of its own buttons (btrcUIKitMouseButton). */
			if (heldPointer && btrcUIKitMouseTellsButtons()) { break; }
			if (within) {
				unsigned int button = 1u;
#if defined(__IPHONE_13_4)
				if (@available(iOS 13.4, *)) {
					if ((event.buttonMask & UIEventButtonMaskSecondary) != 0) { button = 3u; }
				}
#endif
				primaryButton = button;
				pressed = YES;
				if (!locked) { btrcUIKitPushPointer(owner, BTRC_SHIM_EVENT_MOUSE_MOTION, at, 0u, 0u, 0, modifiers, directTouch); }
				[self button:button down:YES at:at clicks:(unsigned int)touch.tapCount modifiers:modifiers direct:directTouch];
			}
			break;
		case UITouchPhaseMoved:
			if (within && !locked) { btrcUIKitPushPointer(owner, BTRC_SHIM_EVENT_MOUSE_MOTION, at, 0u, 0u, 0, modifiers, directTouch); }
			break;
		case UITouchPhaseEnded:
		case UITouchPhaseCancelled:
			/* A press that began in the content ends wherever the finger lifts. */
			if (pressed) { [self button:(primaryButton != 0u ? primaryButton : 1u) down:NO at:at clicks:(unsigned int)touch.tapCount modifiers:modifiers direct:directTouch]; }
			pressed = NO;
			primaryButton = 0u;
			primary = nil;
			break;
		default:
			break;
		}
	}
}

/* Every key down is the window's first; then the controls', which may keep
 * it from UIKit. YES when they did. */
- (BOOL)observePresses:(UIPressesEvent*)event {
	BOOL kept = NO;
	for (UIPress* press in event.allPresses) {
		UIKey* key = press.key;
		if (key == nil) { continue; }
		NSNumber* code = @(key.keyCode);
		BOOL down = press.phase == UIPressPhaseBegan && ![held containsObject:code];
		BOOL up = (press.phase == UIPressPhaseEnded || press.phase == UIPressPhaseCancelled) && [held containsObject:code];
		if (!down && !up) {
			if ([taken containsObject:code]) { kept = YES; }
			continue;
		}
		unsigned int modifiers = btrcUIKitModifierBits(key.modifierFlags);
		btrcUIKitModifiers = modifiers;
		BtrcShimEvent pushed;
		memset(&pushed, 0, sizeof pushed);
		pushed.type = down ? BTRC_SHIM_EVENT_KEY_DOWN : BTRC_SHIM_EVENT_KEY_UP;
		pushed.window = owner->identifier;
		pushed.scancode = btrcUIKitScancode(key.keyCode);
		if (key.keyCode != 0) { pushed.physicalSet = BTRC_SHIM_PHYSICAL_USB_KEYBOARD; pushed.physicalCode = (unsigned int)key.keyCode; }
		pushed.key = btrcUIKitKey(key.keyCode);
		pushed.modifiers = modifiers;
		pushed.down = down ? 1 : 0;
		btrcUIKitPush(&pushed, NULL);
		unsigned int scancode = pushed.scancode;
		if (down) {
			[held addObject:code];
			NSString* typed = key.characters;
			if (typed.length > 0 && [typed characterAtIndex:0] >= 0x20 && [typed characterAtIndex:0] != 0x7f && ![typed hasPrefix:@"UIKeyInput"] && (modifiers & (BTRC_SHIM_MOD_CTRL | BTRC_SHIM_MOD_GUI)) == 0u) {
				memset(&pushed, 0, sizeof pushed);
				pushed.type = BTRC_SHIM_EVENT_TEXT_INPUT;
				pushed.window = owner->identifier;
				btrcUIKitPush(&pushed, typed.UTF8String);
			}
			if (scancode == BTRC_SHIM_SCANCODE_W && modifiers == BTRC_SHIM_MOD_GUI) {
				[owner closeRequested];
				[taken addObject:code];
				kept = YES;
			} else if (btrcUIKitAlertKeyDown(btrcUIKitKey(key.keyCode)) || btrcUIKitControlsKeyDown(owner, btrcUIKitKey(key.keyCode))) {
				[taken addObject:code];
				kept = YES;
			}
		} else {
			[held removeObject:code];
			if ([taken containsObject:code]) {
				[taken removeObject:code];
				kept = YES;
			}
		}
	}
	return kept;
}

- (void)sendEvent:(UIEvent*)event {
	BOOL touching = owner != nil && event.type == UIEventTypeTouches;
	if (touching) { [self observeTouches:event]; }
	[super sendEvent:event];
	if (touching && primary == nil) { btrcUIKitControlsTouchUp(); }
}

/* A pointer over the content with no button down. A hover ends when the
 * pointer leaves, and also when its button goes down, which is not leaving:
 * the press that follows says so. */
- (void)observeHover:(UIHoverGestureRecognizer*)hover {
	if (owner == nil) { return; }
	btrcUIKitPointerAttached = YES;
	/* A locked pointer is held where it was: it neither moves nor leaves. */
	if (btrcUIKitLocked(owner)) { return; }
	if (hover.state == UIGestureRecognizerStateBegan || hover.state == UIGestureRecognizerStateChanged) {
		CGPoint at = [hover locationInView:owner->content];
		if ([self pointAt:at]) { btrcUIKitPushPointer(owner, BTRC_SHIM_EVENT_MOUSE_MOTION, at, 0u, 0u, 0, btrcUIKitModifierBits(hover.modifierFlags), 0u); }
		return;
	}
	if (hover.state == UIGestureRecognizerStateEnded || hover.state == UIGestureRecognizerStateCancelled) {
		unsigned long generation = ++hoverGeneration;
		BtrcUIKitNativeWindow* window = [self retain];
		dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 50 * (int64_t)NSEC_PER_MSEC), dispatch_get_main_queue(), ^{
			if (window->hoverGeneration == generation && !btrcUIKitLocked(window->owner)) { [window leave]; }
			[window release];
		});
	}
}

- (BOOL)gestureRecognizer:(UIGestureRecognizer*)gestureRecognizer shouldRecognizeSimultaneouslyWithGestureRecognizer:(UIGestureRecognizer*)otherGestureRecognizer {
	(void)gestureRecognizer;
	(void)otherGestureRecognizer;
	return YES;
}

/* A wheel's notches and a trackpad's fingers arrive as the points they would
 * move a document by: a notch is a gesture of its own, which begins with the
 * whole of it. */
- (void)observeScroll:(UIPanGestureRecognizer*)scroll {
	if (owner == nil || (scroll.state != UIGestureRecognizerStateBegan && scroll.state != UIGestureRecognizerStateChanged)) { return; }
	btrcUIKitPointerAttached = YES;
	CGPoint whole = [scroll translationInView:owner->content];
	if (scroll.state == UIGestureRecognizerStateBegan) { turned = CGPointZero; }
	CGPoint moved = CGPointMake(whole.x - turned.x, whole.y - turned.y);
	turned = whole;
	if (moved.x == 0.0 && moved.y == 0.0) { return; }
	/* The wheel turns where the pointer is, which may have rested there since before the
	 * window was: the gesture's own place has moved from it by all the gesture has turned. */
	CGPoint place = [scroll locationInView:owner->content];
	CGPoint at = CGPointMake(place.x - whole.x, place.y - whole.y);
	/* A locked pointer turns the wheel where it was held. */
	if (btrcUIKitLocked(owner)) { at = owner->pointer; }
	else if (![self pointAt:at]) { return; }
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_MOUSE_WHEEL;
	event.window = owner->identifier;
	event.x = (float)at.x;
	event.y = (float)at.y;
	event.wheelX = (float)moved.x;
	event.wheelY = (float)moved.y;
	event.modifiers = btrcUIKitModifierBits(scroll.modifierFlags);
	event.data1 = 1;
	btrcUIKitPush(&event, NULL);
}

- (void)observePinch:(UIPinchGestureRecognizer*)pinch {
	if (owner == nil) { return; }
	unsigned int phase = 0u;
	switch (pinch.state) {
	case UIGestureRecognizerStateBegan: phase = 1u; break;
	case UIGestureRecognizerStateChanged: phase = 2u; break;
	case UIGestureRecognizerStateEnded: phase = 3u; break;
	case UIGestureRecognizerStateCancelled: phase = 4u; break;
	default: return;
	}
	btrcUIKitPointerAttached = YES;
	CGPoint at = [pinch locationInView:owner->content];
	CGSize surface = owner->content.bounds.size;
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_TOUCH_GESTURE;
	event.window = owner->identifier;
	event.x = (float)at.x;
	event.y = (float)at.y;
	event.gestureKind = 2u;
	event.gesturePhase = phase;
	event.gestureFingers = 2u;
	event.gestureScale = (double)pinch.scale;
	event.touchWidth = surface.width;
	event.touchHeight = surface.height;
	event.touchTime = CACurrentMediaTime();
	event.modifiers = btrcUIKitModifierBits(pinch.modifierFlags);
	btrcUIKitPush(&event, NULL);
}
@end

UIViewController* btrcUIKitPresenter(BtrcUIKitWindow* window) {
	return window->sheetController != nil ? window->sheetController : window->native.rootViewController;
}

/* The locked mouse, through GameController. Its handlers run on the main
 * queue, which is a GCDevice's handlerQueue unless a program changes it, and
 * are set only while the lock is on. */

/* The distance is the mouse's own, which GCMouseInput.h says no sensitivity
 * setting touches, a count for a point. GameController's y grows upward and
 * the contract's downward. */
static void btrcUIKitMouseMoved(float deltaX, float deltaY) {
	BtrcUIKitWindow* window = btrcUIKitLockOwner;
	if (!btrcUIKitLocked(window) || !btrcUIKitLockHeld || (deltaX == 0.0f && deltaY == 0.0f)) { return; }
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_POINTER_MOTION_RELATIVE;
	event.window = window->identifier;
	event.x = deltaX;
	event.y = -deltaY;
	event.modifiers = btrcUIKitModifiers;
	event.timestampNs = btrcShimTicksNS();
	btrcUIKitPush(&event, NULL);
}

/* A button of the locked mouse, at the place the pointer is held. */
static void btrcUIKitMouseButton(unsigned int button, BOOL down) {
	BtrcUIKitWindow* window = btrcUIKitLockOwner;
	if (!btrcUIKitLocked(window)) { return; }
	[(BtrcUIKitNativeWindow*)window->native button:button down:down at:window->pointer clicks:1u modifiers:btrcUIKitModifiers direct:0u];
}

static void btrcUIKitMouseListen(GCMouse* mouse) API_AVAILABLE(ios(14.0)) {
	GCMouseInput* input = mouse.mouseInput;
	if (input == nil) { return; }
	input.mouseMovedHandler = ^(GCMouseInput* moved, float deltaX, float deltaY) {
		(void)moved;
		btrcUIKitMouseMoved(deltaX, deltaY);
	};
	input.leftButton.pressedChangedHandler = ^(GCControllerButtonInput* button, float value, BOOL down) {
		(void)button;
		(void)value;
		btrcUIKitMouseButton(1u, down);
	};
	input.middleButton.pressedChangedHandler = ^(GCControllerButtonInput* button, float value, BOOL down) {
		(void)button;
		(void)value;
		btrcUIKitMouseButton(2u, down);
	};
	input.rightButton.pressedChangedHandler = ^(GCControllerButtonInput* button, float value, BOOL down) {
		(void)button;
		(void)value;
		btrcUIKitMouseButton(3u, down);
	};
}

static void btrcUIKitMouseIgnore(GCMouse* mouse) API_AVAILABLE(ios(14.0)) {
	GCMouseInput* input = mouse.mouseInput;
	if (input == nil) { return; }
	input.mouseMovedHandler = nil;
	input.leftButton.pressedChangedHandler = nil;
	input.middleButton.pressedChangedHandler = nil;
	input.rightButton.pressedChangedHandler = nil;
}

/* Whether a mouse is there to tell of its own buttons while it is locked.
 * Then a press of the locked pointer that UIKit also delivers as a touch is
 * not a second press. */
static BOOL btrcUIKitMouseTellsButtons(void) {
	if (@available(iOS 14.0, *)) { return GCMouse.mice.count > 0u; }
	return NO;
}

static void btrcUIKitPreferLock(BtrcUIKitWindow* window, BOOL wanted) API_AVAILABLE(ios(14.0)) {
	BtrcUIKitRootController* root = (BtrcUIKitRootController*)window->native.rootViewController;
	if (root->lockWanted == wanted) { return; }
	root->lockWanted = wanted;
	[root setNeedsUpdateOfPrefersPointerLocked];
}

/* The system granted the lock the owner asked for. */
static void btrcUIKitLockGranted(void) API_AVAILABLE(ios(14.0)) {
	BtrcUIKitWindow* window = btrcUIKitLockOwner;
	if (window == nil || btrcUIKitLockOn) { return; }
	btrcUIKitLockOn = YES;
	for (GCMouse* mouse in GCMouse.mice) { btrcUIKitMouseListen(mouse); }
	btrcUIKitPushMode(window, BTRC_SHIM_WINDOW_MODE_POINTER_LOCK, YES, BTRC_SHIM_WINDOW_MODE_REQUESTED);
}

/* The owner's lock or its request for one is over, and stays over: the
 * window no longer prefers the lock, so the system does not give it back.
 * A request that was never granted is answered as refused, whatever ended
 * it; `report` is NO when the contract asks for no event. */
static void btrcUIKitLockEnd(int reason, BOOL report) {
	BtrcUIKitWindow* window = btrcUIKitLockOwner;
	if (window == nil) { return; }
	BOOL on = btrcUIKitLockOn;
	btrcUIKitLockOwner = nil;
	btrcUIKitLockOn = NO;
	btrcUIKitLockAsk++;
	if (@available(iOS 14.0, *)) {
		btrcUIKitPreferLock(window, NO);
		if (on) {
			for (GCMouse* mouse in GCMouse.mice) { btrcUIKitMouseIgnore(mouse); }
		}
	}
	if (!report) { return; }
	if (on) { [(BtrcUIKitNativeWindow*)window->native releaseMouseButtons]; }
	btrcUIKitPushMode(window, BTRC_SHIM_WINDOW_MODE_POINTER_LOCK, NO, on ? reason : BTRC_SHIM_WINDOW_MODE_REFUSED);
}

/* The scene's UIPointerLockState changed. A lock the system took away is
 * reported a moment later, as the scene's loss of the person's attention if
 * it lost that too and as the person's own doing otherwise: UIKit gives no
 * reason, and does not say which of the two it tells of first. */
static void btrcUIKitLockChanged(void) API_AVAILABLE(ios(14.0)) {
	UIPointerLockState* state = btrcUIKitScene.pointerLockState;
	btrcUIKitLockHeld = state != nil && state.locked;
	if (btrcUIKitLockOwner == nil) { return; }
	if (btrcUIKitLockHeld) { btrcUIKitLockGranted(); return; }
	if (!btrcUIKitLockOn) { return; }
	unsigned long asked = btrcUIKitLockAsk;
	dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(BTRC_UIKIT_LOCK_REASON_SECONDS * (double)NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
		if (btrcUIKitLockAsk != asked || btrcUIKitLockHeld) { return; }
		btrcUIKitLockEnd(btrcUIKitActive ? BTRC_SHIM_WINDOW_MODE_USER : BTRC_SHIM_WINDOW_MODE_FOCUS_LOST, YES);
	});
}

/* Ask the system for the lock, for the window on show in an active scene:
 * no other window's root controller is the one the system asks. The
 * preference "may or may not be honored" (UIViewController.h) and nothing
 * tells of one that is not, so a request not granted in
 * BTRC_UIKIT_LOCK_GRANT_SECONDS is withdrawn and answered as refused. */
static void btrcUIKitLockRequest(BtrcUIKitWindow* window) API_AVAILABLE(ios(14.0)) {
	if (btrcUIKitLockOwner == window) { return; }
	/* A sheet, an alert or a picker over the window is what the system asks instead. */
	UIPointerLockState* state = btrcUIKitScene.pointerLockState;
	if (state == nil || !btrcUIKitActive || btrcUIKitTop() != window || window->sheetController != nil || window->native.rootViewController.presentedViewController != nil) {
		btrcUIKitPushMode(window, BTRC_SHIM_WINDOW_MODE_POINTER_LOCK, NO, BTRC_SHIM_WINDOW_MODE_REFUSED);
		return;
	}
	btrcUIKitLockEnd(BTRC_SHIM_WINDOW_MODE_FOCUS_LOST, YES);
	btrcUIKitLockOwner = window;
	unsigned long asked = ++btrcUIKitLockAsk;
	btrcUIKitPreferLock(window, YES);
	dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(BTRC_UIKIT_LOCK_GRANT_SECONDS * (double)NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
		if (btrcUIKitLockAsk != asked || btrcUIKitLockOn) { return; }
		/* A lock the scene kept from a request just withdrawn changes nothing, and so tells nothing. */
		UIPointerLockState* now = btrcUIKitScene.pointerLockState;
		btrcUIKitLockHeld = now != nil && now.locked;
		if (btrcUIKitLockHeld) { btrcUIKitLockGranted(); return; }
		btrcUIKitLockEnd(BTRC_SHIM_WINDOW_MODE_REFUSED, YES);
	});
}

/* The window stopped being the one a person is using, which ends its lock. */
static void btrcUIKitFocusLost(BtrcUIKitWindow* window) {
	btrcUIKitPushWindow(window, BTRC_SHIM_EVENT_WINDOW_FOCUS_LOST);
	if (btrcUIKitLockOwner == window) { btrcUIKitLockEnd(BTRC_SHIM_WINDOW_MODE_FOCUS_LOST, YES); }
}

/* An alert or a picker is about to cover the window, and the system would
 * take the lock away for it with no reason given: it ends here, as the loss
 * of the person's attention it is. */
static void btrcUIKitLockYield(void) { btrcUIKitLockEnd(BTRC_SHIM_WINDOW_MODE_FOCUS_LOST, YES); }

/* Full screen. A window already has the whole of its scene, so the mode is
 * what the root controller asks of the system's bars: no status bar, and a
 * home indicator that hides itself until the screen is touched. The content
 * stays inside the safe area, which grows by what the bars gave up. Nothing
 * here makes a scene larger: a scene that is a window on an iPad's stage, or
 * one side of a split screen, keeps its size and its window controls, and
 * UIKit has no request that would give it the screen. No person can turn
 * the mode off through the system, so only requests change it. */
static void btrcUIKitFullScreenApply(BtrcUIKitRootController* root) {
	[root setNeedsStatusBarAppearanceUpdate];
	[root setNeedsUpdateOfHomeIndicatorAutoHidden];
	[root setNeedsUpdateOfScreenEdgesDeferringSystemGestures];
}

static void btrcUIKitFullScreenSet(BtrcUIKitWindow* window, BOOL on) {
	BtrcUIKitRootController* root = (BtrcUIKitRootController*)window->native.rootViewController;
	if (root->fullScreen == on) { return; }
	if (on && window->sheetController != nil) {
		/* A sheet is a card over another window: it has no bars of its own. */
		btrcUIKitPushMode(window, BTRC_SHIM_WINDOW_MODE_FULL_SCREEN, NO, BTRC_SHIM_WINDOW_MODE_REFUSED);
		return;
	}
	root->fullScreen = on;
	btrcUIKitFullScreenApply(root);
	btrcUIKitPushMode(window, BTRC_SHIM_WINDOW_MODE_FULL_SCREEN, on, BTRC_SHIM_WINDOW_MODE_REQUESTED);
}

/* The layer the driver surface is made on (UIKitSurface.c). */
void* btrcUIKitContentLayer(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block void* layer = NULL;
	btrcUIKitOnMain(^{ layer = ((BtrcUIKitContentView*)window->content)->metal; });
	return layer;
}

/* Put the windows on show in the scene, the last one shown in front. */
static void btrcUIKitArrange(void) {
	for (BtrcUIKitWindow* window in btrcUIKitWindows) {
		if (![btrcUIKitShown containsObject:window] || window->sheetController != nil) { window->native.hidden = YES; }
	}
	BtrcUIKitWindow* top = btrcUIKitTop();
	if (top == nil) { return; }
	if (top->sheetController != nil) {
		BtrcUIKitWindow* host = top->sheetParent;
		while (host != nil && host->sheetParent != nil) { host = host->sheetParent; }
		if (host != nil) { [host->native makeKeyAndVisible]; }
		[top->sheetController.view setNeedsLayout];
		[top->sheetController.view layoutIfNeeded];
		return;
	}
	[top->native makeKeyAndVisible];
	btrcUIKitFullScreenApply((BtrcUIKitRootController*)top->native.rootViewController);
	btrcUIKitScene.title = top->title;
	[top->native.rootViewController.view setNeedsLayout];
	[top->native layoutIfNeeded];
}

/* The scene the program's windows live in, and the session's delegates. */

static void btrcUIKitAdopt(UIWindowScene* scene) {
	/* A lock is one scene's. */
	btrcUIKitLockEnd(BTRC_SHIM_WINDOW_MODE_FOCUS_LOST, YES);
	btrcUIKitLockHeld = NO;
	[scene retain];
	[btrcUIKitScene release];
	btrcUIKitScene = scene;
	btrcUIKitActive = scene.activationState == UISceneActivationStateForegroundActive;
	btrcUIKitActiveSince = CACurrentMediaTime();
	if (btrcUIKitAwaitsSecondScene) {
		/* Whoever asked for a second scene can see that the program has one. */
		btrcUIKitAwaitsSecondScene = NO;
		fprintf(stderr, "btrc: the program's windows live in a second scene (%lu connected)\n", (unsigned long)UIApplication.sharedApplication.connectedScenes.count);
		fflush(stderr);
	}
	for (BtrcUIKitWindow* window in btrcUIKitWindows) { window->native.windowScene = scene; }
	btrcUIKitArrange();
	pthread_mutex_lock(&btrcUIKitSession.lock);
	btrcUIKitSession.connected = true;
	pthread_cond_broadcast(&btrcUIKitSession.changed);
	pthread_mutex_unlock(&btrcUIKitSession.lock);
}

@interface BtrcUIKitSceneDelegate : UIResponder <UIWindowSceneDelegate>
@end

@implementation BtrcUIKitSceneDelegate
- (void)scene:(UIScene*)scene willConnectToSession:(UISceneSession*)session options:(UISceneConnectionOptions*)options {
	(void)options;
	if (![scene isKindOfClass:UIWindowScene.class]) { return; }
	if (btrcUIKitWantsSecondScene && btrcUIKitScene == nil && UIApplication.sharedApplication.supportsMultipleScenes) {
		/* The program's windows are to live in a second scene: this one stays
		 * as the system made it, and the program waits for the next. */
		btrcUIKitWantsSecondScene = NO;
		btrcUIKitAwaitsSecondScene = YES;
		for (UISceneSession* stale in UIApplication.sharedApplication.openSessions) {
			if (stale != session) { [UIApplication.sharedApplication requestSceneSessionDestruction:stale options:nil errorHandler:nil]; }
		}
		[UIApplication.sharedApplication activateSceneSessionForRequest:[UISceneSessionActivationRequest request] errorHandler:^(NSError* error) {
			(void)error;
			/* No second scene is to be had: the program has this one. */
			btrcUIKitAwaitsSecondScene = NO;
			btrcUIKitAdopt((UIWindowScene*)scene);
		}];
		return;
	}
	if (btrcUIKitScene == nil || btrcUIKitShown.count == 0u) { btrcUIKitAdopt((UIWindowScene*)scene); }
}

/* The system took the scene away: the windows it showed are asked to close,
 * and live on in another scene if there is one. */
- (void)sceneDidDisconnect:(UIScene*)scene {
	if (scene != btrcUIKitScene) { return; }
	for (BtrcUIKitWindow* window in btrcUIKitShown) { btrcUIKitPushWindow(window, BTRC_SHIM_EVENT_WINDOW_CLOSE_REQUESTED); }
	UIWindowScene* next = nil;
	for (UIScene* other in UIApplication.sharedApplication.connectedScenes) {
		if (other != scene && [other isKindOfClass:UIWindowScene.class]) { next = (UIWindowScene*)other; break; }
	}
	if (next != nil) { btrcUIKitAdopt(next); }
}

- (void)sceneDidBecomeActive:(UIScene*)scene {
	if (scene != btrcUIKitScene || btrcUIKitActive) { return; }
	btrcUIKitActive = YES;
	btrcUIKitActiveSince = CACurrentMediaTime();
	BtrcUIKitWindow* top = btrcUIKitTop();
	if (top != nil) { btrcUIKitPushWindow(top, BTRC_SHIM_EVENT_WINDOW_FOCUS_GAINED); }
}

- (void)sceneWillResignActive:(UIScene*)scene {
	if (scene != btrcUIKitScene || !btrcUIKitActive) { return; }
	btrcUIKitActive = NO;
	BtrcUIKitWindow* top = btrcUIKitTop();
	if (top != nil) { btrcUIKitFocusLost(top); }
}
@end

/* The program's main, on a thread of its own. When it returns the process
 * ends with its result, which a test host finds beside what it printed. */
extern int main(int count, char** arguments);

static void* btrcUIKitProgram(void* unused) {
	(void)unused;
	int result = main(btrcUIKitArgumentCount, btrcUIKitArguments);
	fflush(stdout);
	fflush(stderr);
	if (btrcUIKitOutput[0] != '\0') {
		char partial[1100];
		char path[1100];
		snprintf(partial, sizeof partial, "%s/exit.partial", btrcUIKitOutput);
		snprintf(path, sizeof path, "%s/exit.txt", btrcUIKitOutput);
		FILE* status = fopen(partial, "w");
		if (status != NULL) {
			fprintf(status, "%d\n", result);
			fclose(status);
			rename(partial, path);
		}
	}
	exit(result);
}

/* The application itself: every key of a hardware keyboard is the window on
 * show's first, before the scene's key window or any view acts on it. */
@interface BtrcUIKitProcess : UIApplication
@end

@implementation BtrcUIKitProcess
/* A keyboard's keys come as presses events of a type of their own, so the
 * class is what tells them, and a press that is a key has its key. */
- (void)sendEvent:(UIEvent*)event {
	if ([event isKindOfClass:UIPressesEvent.class]) {
		BtrcUIKitWindow* top = btrcUIKitTop();
		if (top != nil && [(BtrcUIKitNativeWindow*)top->native observePresses:(UIPressesEvent*)event]) { return; }
	}
	[super sendEvent:event];
}
@end

@interface BtrcUIKitApplication : UIResponder <UIApplicationDelegate>
@end

@implementation BtrcUIKitApplication
- (void)buildMenuWithBuilder:(id<UIMenuBuilder>)builder {
	[super buildMenuWithBuilder:builder];
	btrcUIKitBuildMenus(builder);
}

- (void)btrcChooseMenuCommand:(UIKeyCommand *)command { btrcUIKitMenuCommand(command); }

- (BOOL)application:(UIApplication*)application didFinishLaunchingWithOptions:(NSDictionary<UIApplicationLaunchOptionsKey, id>*)options {
	(void)application;
	(void)options;
	btrcUIKitWindows = [[NSMutableArray alloc] init];
	btrcUIKitShown = [[NSMutableArray alloc] init];
	if (@available(iOS 14.0, *)) {
		/* The observers last as long as the process. */
		[NSNotificationCenter.defaultCenter addObserverForName:UIPointerLockStateDidChangeNotification object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification* note) {
			if (note.userInfo[UIPointerLockStateSceneUserInfoKey] == btrcUIKitScene) { btrcUIKitLockChanged(); }
		}];
		[NSNotificationCenter.defaultCenter addObserverForName:GCMouseDidConnectNotification object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification* note) {
			if (btrcUIKitLockOn && [note.object isKindOfClass:GCMouse.class]) { btrcUIKitMouseListen((GCMouse*)note.object); }
		}];
	}
	pthread_attr_t attributes;
	pthread_t program;
	pthread_attr_init(&attributes);
	pthread_attr_setstacksize(&attributes, 16u * 1024u * 1024u);
	btrcUIKitRunning = pthread_create(&program, &attributes, btrcUIKitProgram, NULL) == 0;
	pthread_attr_destroy(&attributes);
	if (btrcUIKitRunning) { pthread_detach(program); }
	return btrcUIKitRunning ? YES : NO;
}

- (UISceneConfiguration*)application:(UIApplication*)application configurationForConnectingSceneSession:(UISceneSession*)session options:(UISceneConnectionOptions*)options {
	(void)application;
	(void)options;
	UISceneConfiguration* configuration = [[[UISceneConfiguration alloc] initWithName:@"btrc" sessionRole:session.role] autorelease];
	configuration.delegateClass = BtrcUIKitSceneDelegate.class;
	return configuration;
}
@end

/* The entry of a BTRC program that is an app. BTRC_SHIM_OUTPUT names a
 * directory that receives what the program prints (stdout.txt, stderr.txt)
 * and, when its main returns, its result (exit.txt): an app has no terminal.
 * BTRC_SHIM_SCENE=second puts the program's windows in a second scene, where
 * the system has more than one to give. */
int btrcUIKitMain(int count, char** arguments) {
	const char* output = getenv("BTRC_SHIM_OUTPUT");
	if (output != NULL && output[0] != '\0' && strlen(output) < sizeof btrcUIKitOutput) {
		char path[1100];
		snprintf(btrcUIKitOutput, sizeof btrcUIKitOutput, "%s", output);
		snprintf(path, sizeof path, "%s/stdout.txt", output);
		if (freopen(path, "w", stdout) == NULL) { return 127; }
		snprintf(path, sizeof path, "%s/stderr.txt", output);
		if (freopen(path, "w", stderr) == NULL) { return 127; }
	}
	const char* scene = getenv("BTRC_SHIM_SCENE");
	btrcUIKitWantsSecondScene = scene != NULL && strcmp(scene, "second") == 0;
	btrcUIKitArgumentCount = count;
	btrcUIKitArguments = arguments;
	@autoreleasepool {
		return UIApplicationMain(count, arguments, NSStringFromClass(BtrcUIKitProcess.class), NSStringFromClass(BtrcUIKitApplication.class));
	}
}

static bool btrcUIKitAwaitScene(void) {
	struct timespec deadline = btrcUIKitDeadline(BTRC_UIKIT_SCENE_SECONDS * 1000);
	pthread_mutex_lock(&btrcUIKitSession.lock);
	while (!btrcUIKitSession.connected) {
		if (pthread_cond_timedwait(&btrcUIKitSession.changed, &btrcUIKitSession.lock, &deadline) != 0) { break; }
	}
	bool connected = btrcUIKitSession.connected;
	pthread_mutex_unlock(&btrcUIKitSession.lock);
	return connected;
}

bool btrcShimInit(void) {
	if (btrcUIKitStarted) { return pthread_equal(btrcUIKitThread, pthread_self()) != 0; }
	if (!btrcUIKitRunning || pthread_main_np() != 0) { btrcUIKitFail("the program was not started by btrcUIKitMain: an app links with -e _btrcUIKitMain"); return false; }
	btrcUIKitThread = pthread_self();
	btrcUIKitStarted = true;
	return true;
}

bool btrcShimIsMainThread(void) { return !btrcUIKitStarted || pthread_equal(btrcUIKitThread, pthread_self()) != 0; }

unsigned long long btrcShimTicksNS(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

void btrcShimSetLiveResizeCallback(BtrcShimLiveResizeFn callback) {
	btrcUIKitLiveResize = callback;
}

/* One setting for the whole application, live: UIKit redraws what is shown. */
void btrcShimSetDarkAppearance(bool dark) {
	if (!btrcUIKitRunning) { return; }
	btrcUIKitOnMain(^{
		btrcUIKitDark = dark ? YES : NO;
		for (BtrcUIKitWindow* window in btrcUIKitWindows) {
			if (window->hasCustomAppearance) { continue; }
			UIUserInterfaceStyle style = btrcUIKitDark ? UIUserInterfaceStyleDark : UIUserInterfaceStyleLight;
			window->native.overrideUserInterfaceStyle = style;
			if (window->sheetController != nil) {
				window->sheetController.overrideUserInterfaceStyle = style;
				[window->sheetController.view setNeedsLayout];
			}
			[window->native.rootViewController.view setNeedsLayout];
		}
	});
}

void btrcShimWindowSetDarkAppearance(BtrcShimWindow* handle, bool dark) {
	if (handle == NULL || !btrcUIKitRunning) { return; }
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		window->hasCustomAppearance = YES;
		window->customDark = dark ? YES : NO;
		UIUserInterfaceStyle style = dark ? UIUserInterfaceStyleDark : UIUserInterfaceStyleLight;
		window->native.overrideUserInterfaceStyle = style;
		if (window->sheetController != nil) {
			window->sheetController.overrideUserInterfaceStyle = style;
			[window->sheetController.view setNeedsLayout];
		}
		[window->native.rootViewController.view setNeedsLayout];
	});
}

void btrcShimWindowInheritAppearance(BtrcShimWindow* handle) {
	if (handle == NULL || !btrcUIKitRunning) { return; }
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		window->hasCustomAppearance = NO;
		window->native.overrideUserInterfaceStyle = UIUserInterfaceStyleUnspecified;
		if (window->sheetController != nil) {
			window->sheetController.overrideUserInterfaceStyle = UIUserInterfaceStyleUnspecified;
			[window->sheetController.view setNeedsLayout];
		}
		[window->native.rootViewController.view setNeedsLayout];
	});
}

BtrcShimWindow* btrcShimWindowCreate(const char* title, int width, int height) {
	if (!btrcUIKitAwaitScene()) { btrcUIKitFail("the system connected no scene for a window"); return NULL; }
	__block BtrcUIKitWindow* made = nil;
	NSString* name = btrcUIKitString(title);
	btrcUIKitOnMain(^{
		made = [[BtrcUIKitWindow alloc] initWithTitle:name width:width height:height];
		if (made != nil) { [btrcUIKitWindows addObject:made]; }
	});
	[name release];
	if (made == nil) { btrcUIKitFail("out of memory"); }
	return (BtrcShimWindow*)(void*)made;
}

static void btrcUIKitDismissSheet(BtrcUIKitWindow* window, BOOL animated) {
	if (window->sheetController == nil) { return; }
	BtrcUIKitSheetController* sheet = (BtrcUIKitSheetController*)window->sheetController;
	sheet->owner = nil;
	window->sheetController = nil;
	window->sheetParent = nil;
	if (sheet.presentingViewController != nil && !sheet.beingDismissed) {
		[sheet dismissViewControllerAnimated:animated completion:nil];
	}
	[window->content removeFromSuperview];
	[window->native.rootViewController.view addSubview:window->content];
	[sheet release];
}

static void btrcUIKitStopDisplayLinkOnMain(BtrcUIKitWindow* window) {
	if (window == nil) { return; }
	window->displayFrameActive = NO;
	if (window->displayLink != nil) {
		window->displayLink.paused = YES;
		[window->displayLink invalidate];
		[window->displayLink release];
		window->displayLink = nil;
	}
	if (window->displayLinkTarget != nil) {
		[window->displayLinkTarget release];
		window->displayLinkTarget = nil;
	}
}

void btrcShimWindowDestroy(BtrcShimWindow* handle) {
	if (handle == NULL) { return; }
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		/* Its modes end with it, and without events. */
		if (btrcUIKitLockOwner == window) { btrcUIKitLockEnd(BTRC_SHIM_WINDOW_MODE_REQUESTED, NO); }
		btrcUIKitStopDisplayLinkOnMain(window);
		btrcUIKitControlsLeave(window);
		btrcUIKitDismissSheet(window, NO);
		for (BtrcUIKitSlot* slot in window->placed) {
			if (slot->owner != nil) { slot->owner->window = nil; }
			[slot removeFromSuperview];
		}
		[window->placed removeAllObjects];
		[btrcUIKitShown removeObject:window];
		[btrcUIKitWindows removeObject:window];
		BtrcUIKitNativeWindow* native = (BtrcUIKitNativeWindow*)window->native;
		native->owner = nil;
		((BtrcUIKitRootController*)native.rootViewController)->owner = nil;
		native.hidden = YES;
		native.windowScene = nil;
		btrcUIKitArrange();
		[window release];
	});
}

unsigned int btrcShimWindowId(BtrcShimWindow* window) { return btrcUIKitWindow(window)->identifier; }

bool btrcShimWindowShow(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		if ([btrcUIKitShown containsObject:window]) { return; }
		BtrcUIKitWindow* before = btrcUIKitTop();
		if (before != nil) { btrcUIKitFocusLost(before); }
		window->sized = YES;
		btrcUIKitShows++;
		[btrcUIKitShown addObject:window];
		btrcUIKitArrange();
		btrcUIKitPushWindow(window, BTRC_SHIM_EVENT_WINDOW_SHOWN);
		if (btrcUIKitActive) { btrcUIKitPushWindow(window, BTRC_SHIM_EVENT_WINDOW_FOCUS_GAINED); }
	});
	return true;
}

bool btrcShimWindowPresentSheet(BtrcShimWindow* handle, BtrcShimWindow* parentHandle) {
	if (handle == NULL || parentHandle == NULL || handle == parentHandle) { return false; }
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	BtrcUIKitWindow* parent = btrcUIKitWindow(parentHandle);
	__block bool fellBack = false;
	btrcUIKitOnMain(^{
		if ([btrcUIKitShown containsObject:window]) { return; }
		if (![btrcUIKitShown containsObject:parent]) {
			fellBack = true;
			return;
		}
		UIViewController* presenter = btrcUIKitPresenter(parent);
		while (presenter.presentedViewController != nil) { presenter = presenter.presentedViewController; }
		BtrcUIKitWindow* before = btrcUIKitTop();
		if (before != nil) { btrcUIKitFocusLost(before); }
		/* The program made the window a sheet, which is not full screen. */
		btrcUIKitFullScreenSet(window, NO);
		BtrcUIKitSheetController* sheet = [[BtrcUIKitSheetController alloc] init];
		sheet->owner = window;
		sheet.modalPresentationStyle = UIModalPresentationFormSheet;
		CGFloat sw = window->askedWidth > 0 ? (CGFloat)window->askedWidth : 540.0;
		CGFloat sh = window->askedHeight > 0 ? (CGFloat)window->askedHeight : 420.0;
		sheet.preferredContentSize = CGSizeMake(sw, sh);
		sheet.overrideUserInterfaceStyle = window->native.overrideUserInterfaceStyle;
		[window->content removeFromSuperview];
		[sheet.view addSubview:window->content];
		window->sheetParent = parent;
		window->sheetController = sheet;
		window->sized = YES;
		window->announced = NO;
		btrcUIKitShows++;
		[btrcUIKitShown addObject:window];
		sheet.presentationController.delegate = sheet;
		[presenter presentViewController:sheet animated:YES completion:nil];
		btrcUIKitPushWindow(window, BTRC_SHIM_EVENT_WINDOW_SHOWN);
		if (btrcUIKitActive) { btrcUIKitPushWindow(window, BTRC_SHIM_EVENT_WINDOW_FOCUS_GAINED); }
	});
	if (fellBack) { return btrcShimWindowShow(handle); }
	return true;
}

bool btrcShimWindowHide(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		if (![btrcUIKitShown containsObject:window]) { return; }
		BOOL top = btrcUIKitTop() == window;
		btrcUIKitControlsLeave(window);
		if (window->sheetController != nil) {
			[window->sheetController.view endEditing:YES];
			btrcUIKitDismissSheet(window, YES);
		} else {
			[window->native endEditing:YES];
		}
		[btrcUIKitShown removeObject:window];
		btrcUIKitArrange();
		if (top) { btrcUIKitFocusLost(window); }
		btrcUIKitPushWindow(window, BTRC_SHIM_EVENT_WINDOW_HIDDEN);
		BtrcUIKitWindow* next = btrcUIKitTop();
		if (top && next != nil && btrcUIKitActive) { btrcUIKitPushWindow(next, BTRC_SHIM_EVENT_WINDOW_FOCUS_GAINED); }
	});
	return true;
}

bool btrcShimWindowIsHidden(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block bool shown = false;
	btrcUIKitOnMain(^{ shown = [btrcUIKitShown containsObject:window]; });
	return !shown;
}

bool btrcShimWindowIsMinimized(BtrcShimWindow* window) { (void)window; return false; }

void btrcShimWindowSetTitle(BtrcShimWindow* handle, const char* title) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	NSString* name = btrcUIKitString(title);
	btrcUIKitOnMain(^{
		[window->title release];
		window->title = [name copy];
		if (btrcUIKitTop() == window) { btrcUIKitScene.title = window->title; }
	});
	[name release];
}

/* The scene gives every window the whole of itself: a size asked for is the
 * window's until it is first shown, and no more. */
void btrcShimWindowSetSize(BtrcShimWindow* handle, int width, int height) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		window->askedWidth = width;
		window->askedHeight = height;
		if (!window->sized) {
			window->content.frame = CGRectMake(0.0, 0.0, (CGFloat)width, (CGFloat)height);
			[window->content layoutIfNeeded];
		}
	});
}

void btrcShimWindowSetMinimumSize(BtrcShimWindow* window, int width, int height) {
	(void)window;
	(void)width;
	(void)height;
}

/* {width, height} of the content in points, and its pixels to a point. */
static void btrcUIKitExtent(BtrcShimWindow* handle, double* width, double* height, double* scale) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		CGSize size = window->content.bounds.size;
		*width = window->sized && size.width > 0.0 ? size.width : (double)window->askedWidth;
		*height = window->sized && size.height > 0.0 ? size.height : (double)window->askedHeight;
		CGFloat pixels = ((BtrcUIKitContentView*)window->content)->metal.contentsScale;
		*scale = pixels > 0.0 ? pixels : 1.0;
	});
}

int btrcShimWindowWidth(BtrcShimWindow* window) {
	double width = 0.0, height = 0.0, scale = 1.0;
	btrcUIKitExtent(window, &width, &height, &scale);
	return (int)width;
}

int btrcShimWindowHeight(BtrcShimWindow* window) {
	double width = 0.0, height = 0.0, scale = 1.0;
	btrcUIKitExtent(window, &width, &height, &scale);
	return (int)height;
}

int btrcShimWindowPixelWidth(BtrcShimWindow* window) {
	double width = 0.0, height = 0.0, scale = 1.0;
	btrcUIKitExtent(window, &width, &height, &scale);
	return (int)(width * scale + 0.5);
}

int btrcShimWindowPixelHeight(BtrcShimWindow* window) {
	double width = 0.0, height = 0.0, scale = 1.0;
	btrcUIKitExtent(window, &width, &height, &scale);
	return (int)(height * scale + 0.5);
}

double btrcShimWindowPixelDensity(BtrcShimWindow* window) {
	double width = 0.0, height = 0.0, scale = 1.0;
	btrcUIKitExtent(window, &width, &height, &scale);
	return scale;
}


static UIScreen *btrcUIKitWindowScreen(BtrcUIKitWindow *window) {
	if (window != nil && window->native != nil && window->native.screen != nil) {
		return window->native.screen;
	}
	return [UIScreen mainScreen];
}

int btrcShimWindowRefreshRateMillihertz(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block int mhz = 60000;
	btrcUIKitOnMain(^{
		UIScreen *screen = btrcUIKitWindowScreen(window);
		if (screen != nil) {
			NSInteger fps = screen.maximumFramesPerSecond;
			if (fps > 0) { mhz = (int)(fps * 1000); }
		}
	});
	return mhz;
}

long long btrcShimWindowDisplayId(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block long long did = 0;
	btrcUIKitOnMain(^{
		UIScreen *screen = btrcUIKitWindowScreen(window);
		did = (long long)(uintptr_t)screen;
	});
	return did;
}

void btrcShimWindowSafeAreaInsets(BtrcShimWindow* handle, double* top, double* bottom, double* left, double* right) {
	__block UIEdgeInsets insets = UIEdgeInsetsZero;
	BtrcUIKitWindow* window = handle != NULL ? btrcUIKitWindow(handle) : nil;
	if (window != nil) {
		btrcUIKitOnMain(^{
			UIView* root = window->sheetController != nil ? window->sheetController.view : window->native.rootViewController.view;
			if (root != nil) { insets = root.safeAreaInsets; }
		});
	}
	if (top != NULL) { *top = (double)insets.top; }
	if (bottom != NULL) { *bottom = (double)insets.bottom; }
	if (left != NULL) { *left = (double)insets.left; }
	if (right != NULL) { *right = (double)insets.right; }
}

int btrcShimInputModality(void) {
	return btrcUIKitPointerAttached ? 2 : 1;
}

@interface BtrcUIKitDisplayLinkTarget : NSObject {
@public
	BtrcUIKitWindow* owner;
}
- (void)step:(CADisplayLink*)link;
@end

@implementation BtrcUIKitDisplayLinkTarget
- (void)step:(CADisplayLink*)link {
	BtrcUIKitWindow* window = self->owner;
	if (window == nil || !window->displayFrameActive) { return; }
	CFTimeInterval ts = link.timestamp;
	CFTimeInterval targetTs = link.targetTimestamp;
	if (!(ts > 0.0)) { ts = CACurrentMediaTime(); }
	UIScreen* screen = btrcUIKitWindowScreen(window);
	int refreshMhz = 60000;
	if (screen != nil && screen.maximumFramesPerSecond > 0) {
		refreshMhz = (int)(screen.maximumFramesPerSecond * 1000);
	}
	double dt = targetTs - ts;
	if (dt >= 0.002 && dt <= 0.1) {
		int measured = (int)llround(1000.0 / dt);
		if (measured >= 10000 && measured <= 500000) { refreshMhz = measured; }
	}
	unsigned long long tsNs = ts > 0.0 ? (unsigned long long)(ts * 1000000000.0) : 0ULL;
	unsigned long long targetNs = targetTs > ts
		? (unsigned long long)(targetTs * 1000000000.0)
		: (tsNs + (1000000000000ULL / (unsigned long long)(refreshMhz > 0 ? refreshMhz : 60000)));
	CGFloat scale = screen != nil ? screen.scale : 1.0;
	if (!(scale > 0.0)) { scale = 1.0; }
	window->displayFrameSeq += 1ULL;
	BtrcShimEvent ev;
	memset(&ev, 0, sizeof ev);
	ev.type = BTRC_SHIM_EVENT_DISPLAY_FRAME;
	ev.window = window->identifier;
	ev.frameTimestampNs = tsNs;
	ev.frameTargetTimestampNs = targetNs;
	ev.frameRefreshRateMillihertz = refreshMhz;
	ev.frameDisplayScale = (double)scale;
	ev.frameSequence = window->displayFrameSeq;
	(void)btrcUIKitPush(&ev, NULL);
}
@end

void btrcShimWindowSetDisplayFrameActive(BtrcShimWindow* handle, bool active) {
	if (handle == NULL) { return; }
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		if (!active) {
			btrcUIKitStopDisplayLinkOnMain(window);
			return;
		}
		window->displayFrameActive = YES;
		if (window->displayLink != nil) {
			window->displayLink.paused = NO;
			return;
		}
		BtrcUIKitDisplayLinkTarget* target = [[BtrcUIKitDisplayLinkTarget alloc] init];
		target->owner = window;
		CADisplayLink* link = [CADisplayLink displayLinkWithTarget:target selector:@selector(step:)];
		if (link == nil) {
			[target release];
			return;
		}
#if defined(__IPHONE_15_0)
		if (@available(iOS 15.0, *)) {
			UIScreen* screen = btrcUIKitWindowScreen(window);
			NSInteger maxFps = screen != nil && screen.maximumFramesPerSecond > 0 ? screen.maximumFramesPerSecond : 60;
			float maxRate = (float)maxFps;
			link.preferredFrameRateRange = CAFrameRateRangeMake(fminf(60.0f, maxRate), maxRate, maxRate);
		}
#endif
		[link addToRunLoop:[NSRunLoop mainRunLoop] forMode:NSRunLoopCommonModes];
		link.paused = NO;
		window->displayLinkTarget = target;
		window->displayLink = [link retain];
	});
}

void btrcShimWindowSetCursor(BtrcShimWindow* handle, int cursor) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		btrcUIKitCursorKind = cursor;
		if (window != nil) { window->cursorKind = cursor; }
#if defined(__IPHONE_13_4)
		if (@available(iOS 13.4, *)) {
			if (window != nil && [window->content isKindOfClass:[BtrcUIKitContentView class]]) {
				BtrcUIKitContentView* view = (BtrcUIKitContentView*)window->content;
				[view->pointerInteraction invalidate];
			}
		}
#else
		(void)window;
#endif
	});
}

/* Valid refusal (VR): UIKit UIPointerShape supports system shapes and Bezier paths, not arbitrary RGBA pixel bitmaps. */
bool btrcShimWindowSetPixelCursor(BtrcShimWindow* window, const unsigned char* rgba, int width, int height, int hotX, int hotY, double scale) {
	(void)window;
	(void)rgba;
	(void)width;
	(void)height;
	(void)hotX;
	(void)hotY;
	(void)scale;
	return false;
}

/* Window modes. iOS has no keyboard grab: the system keeps its own key
 * combinations and offers a program no way to have them. */
bool btrcShimWindowSupportsMode(BtrcShimWindow* handle, int mode) {
	(void)handle;
	if (mode == BTRC_SHIM_WINDOW_MODE_FULL_SCREEN) { return true; }
	if (mode != BTRC_SHIM_WINDOW_MODE_POINTER_LOCK || !btrcUIKitRunning) { return false; }
	__block bool supported = false;
	if (@available(iOS 14.0, *)) {
		btrcUIKitOnMain(^{ supported = btrcUIKitScene != nil && btrcUIKitScene.pointerLockState != nil; });
	}
	return supported;
}

void btrcShimWindowRequestMode(BtrcShimWindow* handle, int mode, bool on) {
	if (handle == NULL) { return; }
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		if (mode == BTRC_SHIM_WINDOW_MODE_FULL_SCREEN) {
			btrcUIKitFullScreenSet(window, on ? YES : NO);
			return;
		}
		if (mode == BTRC_SHIM_WINDOW_MODE_POINTER_LOCK) {
			if (!on) {
				/* A request not yet granted is withdrawn: the mode was off and stays off. */
				if (btrcUIKitLockOwner == window) { btrcUIKitLockEnd(BTRC_SHIM_WINDOW_MODE_REQUESTED, btrcUIKitLockOn); }
				return;
			}
			if (@available(iOS 14.0, *)) {
				btrcUIKitLockRequest(window);
				return;
			}
		}
		/* A mode this system does not have is off, and a request to turn it on is declined. */
		if (on && (mode == BTRC_SHIM_WINDOW_MODE_POINTER_LOCK || mode == BTRC_SHIM_WINDOW_MODE_KEYBOARD_GRAB)) { btrcUIKitPushMode(window, mode, NO, BTRC_SHIM_WINDOW_MODE_REFUSED); }
	});
}

bool btrcShimWindowModeActive(BtrcShimWindow* handle, int mode) {
	if (handle == NULL) { return false; }
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block bool active = false;
	btrcUIKitOnMain(^{
		if (mode == BTRC_SHIM_WINDOW_MODE_FULL_SCREEN) { active = ((BtrcUIKitRootController*)window->native.rootViewController)->fullScreen; }
		else if (mode == BTRC_SHIM_WINDOW_MODE_POINTER_LOCK) { active = btrcUIKitLocked(window); }
	});
	return active;
}

int btrcShimWindowConfirm(BtrcShimWindow* handle, const char* title, const char* message, const char* packedButtons, int count) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	NSString* heading = btrcUIKitString(title);
	NSString* body = btrcUIKitString(message);
	NSString* packed = btrcUIKitString(packedButtons);
	dispatch_semaphore_t dismissed = dispatch_semaphore_create(0);
	__block BOOL presented = NO;
	__block int chosen = -1;
	btrcUIKitOnMain(^{
		BtrcUIKitWindow* host = [btrcUIKitShown containsObject:window] ? window : btrcUIKitTop();
		if (host == nil || btrcUIKitAlert != nil) { return; }
		UIViewController* presenter = btrcUIKitPresenter(host);
		while (presenter.presentedViewController != nil) { presenter = presenter.presentedViewController; }
		UIAlertController* alert = [UIAlertController alertControllerWithTitle:heading message:body preferredStyle:UIAlertControllerStyleAlert];
		NSArray<NSString*>* labels = (count > 0 && packed.length > 0) ? [packed componentsSeparatedByString:@"\x1f"] : @[@"OK"];
		NSUInteger limit = count > 0 ? (NSUInteger)count : 1u;
		if (limit > labels.count) { limit = labels.count; }
		for (NSUInteger i = 0; i < limit; i++) {
			int idx = (int)i;
			UIAlertAction* act = [UIAlertAction actionWithTitle:labels[i] style:UIAlertActionStyleDefault handler:^(UIAlertAction* action) {
				(void)action;
				chosen = idx;
				btrcUIKitAlertFinished();
			}];
			[alert addAction:act];
			if (i == 0) { alert.preferredAction = act; }
		}
		btrcUIKitAlert = [alert retain];
		btrcUIKitAlertDismissed = dismissed;
		btrcUIKitLockYield();
		[presenter presentViewController:alert animated:YES completion:nil];
		presented = YES;
	});
	if (presented) { dispatch_semaphore_wait(dismissed, DISPATCH_TIME_FOREVER); }
	dispatch_release(dismissed);
	[heading release];
	[body release];
	[packed release];
	return chosen;
}

char* btrcShimWindowPrompt(BtrcShimWindow* handle, const char* title, const char* message, const char* defaultValue, const char* placeholder, const char* confirmLabel, const char* cancelLabel) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	NSString* heading = btrcUIKitString(title);
	NSString* body = btrcUIKitString(message);
	NSString* defVal = btrcUIKitString(defaultValue);
	NSString* phVal = btrcUIKitString(placeholder);
	NSString* okTitle = (confirmLabel != NULL && confirmLabel[0] != '\0') ? btrcUIKitString(confirmLabel) : btrcUIKitString("OK");
	NSString* cancelTitle = (cancelLabel != NULL && cancelLabel[0] != '\0') ? btrcUIKitString(cancelLabel) : btrcUIKitString("Cancel");
	dispatch_semaphore_t dismissed = dispatch_semaphore_create(0);
	__block BOOL presented = NO;
	__block char* result = NULL;
	btrcUIKitOnMain(^{
		BtrcUIKitWindow* host = [btrcUIKitShown containsObject:window] ? window : btrcUIKitTop();
		if (host == nil || btrcUIKitAlert != nil) { return; }
		UIViewController* presenter = btrcUIKitPresenter(host);
		while (presenter.presentedViewController != nil) { presenter = presenter.presentedViewController; }
		UIAlertController* alert = [UIAlertController alertControllerWithTitle:heading message:body preferredStyle:UIAlertControllerStyleAlert];
		[alert addTextFieldWithConfigurationHandler:^(UITextField* field) {
			field.text = defVal;
			if (phVal.length > 0) { field.placeholder = phVal; }
		}];
		UIAlertAction* cancelAct = [UIAlertAction actionWithTitle:cancelTitle style:UIAlertActionStyleCancel handler:^(UIAlertAction* action) {
			(void)action;
			btrcUIKitAlertFinished();
		}];
		UIAlertAction* okAct = [UIAlertAction actionWithTitle:okTitle style:UIAlertActionStyleDefault handler:^(UIAlertAction* action) {
			(void)action;
			UITextField* field = alert.textFields.firstObject;
			const char* utf = (field != nil && field.text != nil) ? field.text.UTF8String : "";
			if (utf != NULL) {
				size_t len = strlen(utf);
				result = malloc(len + 1u);
				if (result != NULL) { memcpy(result, utf, len + 1u); }
			}
			btrcUIKitAlertFinished();
		}];
		[alert addAction:cancelAct];
		[alert addAction:okAct];
		alert.preferredAction = okAct;
		btrcUIKitAlert = [alert retain];
		btrcUIKitAlertDismissed = dismissed;
		btrcUIKitLockYield();
		[presenter presentViewController:alert animated:YES completion:nil];
		presented = YES;
	});
	if (presented) { dispatch_semaphore_wait(dismissed, DISPATCH_TIME_FOREVER); }
	dispatch_release(dismissed);
	[heading release];
	[body release];
	[defVal release];
	[phVal release];
	[okTitle release];
	[cancelTitle release];
	return result;
}

void btrcShimWindowSetExtendedDynamicRange(BtrcShimWindow* handle, bool enabled) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		btrcUIKitEdrEnabled = enabled ? YES : NO;
		if (@available(iOS 16.0, *)) {
			CAMetalLayer *metal = (window != nil && [window->content isKindOfClass:[BtrcUIKitContentView class]]) ? ((BtrcUIKitContentView *)window->content)->metal : nil;
			if (metal != nil) {
				/* A layer whose frames are extended linear keeps its extended
				 * range when the preference is withdrawn: the frames need it. */
				metal.wantsExtendedDynamicRangeContent = btrcUIKitEdrEnabled || btrcUIKitExtendedSpace;
			}
		}
	});
}

/* The Metal driver sets the layer's color space, pixel format and extended
 * range when it configures the surface. What is kept here is whether frames
 * carry values above SDR white: it decides the headroom the window reports
 * and keeps btrcShimWindowSetExtendedDynamicRange from taking the range away. */
void btrcShimWindowSetColorSpace(BtrcShimWindow* handle, int colorSpace) {
	(void)handle;
	btrcUIKitOnMain(^{ btrcUIKitExtendedSpace = colorSpace == 3 ? YES : NO; });
}

double btrcShimWindowCurrentEdrHeadroom(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block double headroom = 1.0;
	btrcUIKitOnMain(^{
		if (!btrcUIKitEdrEnabled && !btrcUIKitExtendedSpace) { return; }
		if (@available(iOS 16.0, *)) {
			UIScreen *screen = btrcUIKitWindowScreen(window);
			if (screen != nil) {
				double v = (double)screen.currentEDRHeadroom;
				if (v > 1.0) { headroom = v; }
			}
		}
	});
	return headroom;
}

double btrcShimWindowPotentialEdrHeadroom(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block double headroom = 1.0;
	btrcUIKitOnMain(^{
		if (@available(iOS 16.0, *)) {
			UIScreen *screen = btrcUIKitWindowScreen(window);
			if (screen != nil) {
				double v = (double)screen.potentialEDRHeadroom;
				if (v > 1.0) { headroom = v; }
			}
		}
	});
	return headroom;
}

/* An alert with one button; the program's thread waits here until it is
 * dismissed. Return presses the button and Escape dismisses the alert, as a
 * keyboard does a message box everywhere: UIKit leaves a hardware keyboard
 * out of an alert, so the keys are answered here. A window that is not on
 * show has nowhere to present one. */
void btrcShimWindowShowMessage(BtrcShimWindow* handle, const char* title, const char* message) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	NSString* heading = btrcUIKitString(title);
	NSString* body = btrcUIKitString(message);
	dispatch_semaphore_t dismissed = dispatch_semaphore_create(0);
	__block BOOL presented = NO;
	btrcUIKitOnMain(^{
		BtrcUIKitWindow* host = [btrcUIKitShown containsObject:window] ? window : btrcUIKitTop();
		if (host == nil || btrcUIKitAlert != nil) { return; }
		UIViewController* presenter = btrcUIKitPresenter(host);
		while (presenter.presentedViewController != nil) { presenter = presenter.presentedViewController; }
		UIAlertController* alert = [UIAlertController alertControllerWithTitle:heading message:body preferredStyle:UIAlertControllerStyleAlert];
		UIAlertAction* accept = [UIAlertAction actionWithTitle:@"OK" style:UIAlertActionStyleDefault handler:^(UIAlertAction* action) {
			(void)action;
			btrcUIKitAlertFinished();
		}];
		[alert addAction:accept];
		alert.preferredAction = accept;
		btrcUIKitAlert = [alert retain];
		btrcUIKitAlertDismissed = dismissed;
		btrcUIKitLockYield();
		[presenter presentViewController:alert animated:YES completion:nil];
		presented = YES;
	});
	if (presented) { dispatch_semaphore_wait(dismissed, DISPATCH_TIME_FOREVER); }
	dispatch_release(dismissed);
	[heading release];
	[body release];
}

/* Frames are presented on the window's surface, never as pictures. */
bool btrcShimWindowSupportsSoftware(BtrcShimWindow* window) { (void)window; return false; }

bool btrcShimWindowShowsPictures(BtrcShimWindow* window) { (void)window; return false; }

void btrcShimWindowShowPicture(BtrcShimWindow* window, const unsigned char* pixels, int pixelWidth, int pixelHeight) {
	(void)window;
	(void)pixels;
	(void)pixelWidth;
	(void)pixelHeight;
}

/* Text entry is UIKit's fields' own; the provider's editor is not used here. */
void btrcShimWindowStartTextInput(BtrcShimWindow* window) { btrcUIKitWindow(window)->textInput = YES; }

void btrcShimWindowStopTextInput(BtrcShimWindow* window) { btrcUIKitWindow(window)->textInput = NO; }

bool btrcShimWindowTextInputActive(BtrcShimWindow* window) { return btrcUIKitWindow(window)->textInput; }

void btrcShimWindowClearComposition(BtrcShimWindow* window) { (void)window; }

void btrcShimWindowSetTextInputArea(BtrcShimWindow* window, int x, int y, int width, int height) {
	(void)window;
	(void)x;
	(void)y;
	(void)width;
	(void)height;
}

bool btrcShimSetClipboardText(const char* text) {
	if (text == NULL) { return false; }
	NSString* string = btrcUIKitString(text);
	btrcUIKitOnMain(^{ UIPasteboard.generalPasteboard.string = string; });
	[string release];
	return true;
}

char* btrcShimGetClipboardText(void) {
	__block char* copy = NULL;
	btrcUIKitOnMain(^{
		NSString* string = UIPasteboard.generalPasteboard.hasStrings ? UIPasteboard.generalPasteboard.string : nil;
		if (string != nil) { copy = strdup(string.UTF8String); }
	});
	return copy;
}

bool btrcShimHasClipboardText(void) {
	__block bool has = false;
	btrcUIKitOnMain(^{ has = UIPasteboard.generalPasteboard.hasStrings; });
	return has;
}

void btrcShimFree(char* text) { free(text); }

/* Core Text draws the line as coverage; the picture is that coverage as
 * white's alpha. */
unsigned char* btrcShimRasterizeText(const char* text, double pixelSize, bool bold, int lineHeight, int* width, int* height) {
	if (text == NULL || width == NULL || height == NULL || pixelSize <= 0.0) { btrcUIKitFail("invalid text run"); return NULL; }
	unsigned char* pixels = NULL;
	CFStringRef string = CFStringCreateWithCString(kCFAllocatorDefault, text, kCFStringEncodingUTF8);
	CTFontRef font = CTFontCreateUIFontForLanguage(bold ? kCTFontUIFontEmphasizedSystem : kCTFontUIFontSystem, (CGFloat)pixelSize, NULL);
	if (string != NULL && font != NULL) {
		const void* keys[] = {kCTFontAttributeName, kCTForegroundColorFromContextAttributeName};
		const void* values[] = {font, kCFBooleanTrue};
		CFDictionaryRef attributes = CFDictionaryCreate(kCFAllocatorDefault, keys, values, 2, &kCFTypeDictionaryKeyCallBacks, &kCFTypeDictionaryValueCallBacks);
		CFAttributedStringRef attributed = CFAttributedStringCreate(kCFAllocatorDefault, string, attributes);
		CTLineRef line = CTLineCreateWithAttributedString(attributed);
		CGFloat ascent = 0.0, descent = 0.0, leading = 0.0;
		double advance = CTLineGetTypographicBounds(line, &ascent, &descent, &leading);
		int drawnWidth = (int)ceil(advance) < 1 ? 1 : (int)ceil(advance);
		int lineRows = (int)ceil(ascent + descent);
		int drawnHeight = lineHeight > lineRows ? lineHeight : lineRows;
		if (drawnWidth <= 4096 && drawnHeight > 0 && drawnHeight <= 4096) {
			unsigned char* coverage = calloc((size_t)drawnWidth * (size_t)drawnHeight, 1u);
			CGContextRef context = coverage == NULL ? NULL : CGBitmapContextCreate(coverage, (size_t)drawnWidth, (size_t)drawnHeight, 8u, (size_t)drawnWidth, NULL, (CGBitmapInfo)kCGImageAlphaOnly);
			if (context != NULL) {
				/* The context's origin is its bottom left; its first row is its top. */
				CGContextSetTextPosition(context, 0.0, (CGFloat)(drawnHeight - lineRows) / 2.0 + descent);
				CTLineDraw(line, context);
				CGContextRelease(context);
				pixels = malloc((size_t)drawnWidth * (size_t)drawnHeight * 4u);
				for (size_t index = 0; pixels != NULL && index < (size_t)drawnWidth * (size_t)drawnHeight; index++) {
					pixels[index * 4u] = 255u;
					pixels[index * 4u + 1u] = 255u;
					pixels[index * 4u + 2u] = 255u;
					pixels[index * 4u + 3u] = coverage[index];
				}
				*width = drawnWidth;
				*height = drawnHeight;
			}
			free(coverage);
		}
		CFRelease(line);
		CFRelease(attributed);
		CFRelease(attributes);
	}
	if (font != NULL) { CFRelease(font); }
	if (string != NULL) { CFRelease(string); }
	if (pixels == NULL) { btrcUIKitFail("the text run cannot be drawn"); }
	return pixels;
}

void btrcShimFreePixels(unsigned char* pixels) { free(pixels); }

/* Directory and file pickers use UIDocumentPickerViewController. Folders are
 * opened with UTTypeFolder and security-scoped access is retained for the
 * lifetime of the process so callers can read the chosen folder by path. */
@interface BtrcUIKitFolderPickerDelegate : NSObject <UIDocumentPickerDelegate, UIAdaptivePresentationControllerDelegate> {
@public
	BtrcShimFolderDialog* dialog;
}
@end

@implementation BtrcUIKitFolderPickerDelegate
- (void)documentPicker:(UIDocumentPickerViewController*)controller didPickDocumentsAtURLs:(NSArray<NSURL*>*)urls {
	(void)controller;
	BtrcShimFolderDialog* target = self->dialog;
	if (target == NULL) { return; }
	pthread_mutex_lock(&target->lock);
	NSURL* url = [urls firstObject];
	if (url == nil) {
		target->state = 3;
		btrcUIKitFail("iOS folder picker returned no folder");
	} else {
		btrcUIKitAcquireSecurityScope(url);
		const char* utf8 = [[url path] UTF8String];
		if (utf8 == NULL || utf8[0] == '\0') {
			target->state = 3;
			btrcUIKitFail("iOS folder picker returned an invalid path");
		} else {
			free(target->path);
			target->path = strdup(utf8);
			target->state = target->path != NULL ? 1 : 3;
			if (target->state != 1) { btrcUIKitFail("out of memory copying picked folder"); }
		}
	}
	pthread_mutex_unlock(&target->lock);
	btrcShimPushWake();
}

- (void)documentPickerWasCancelled:(UIDocumentPickerViewController*)controller {
	(void)controller;
	BtrcShimFolderDialog* target = self->dialog;
	if (target == NULL) { return; }
	pthread_mutex_lock(&target->lock);
	if (target->state == 0) { target->state = 2; }
	pthread_mutex_unlock(&target->lock);
	btrcShimPushWake();
}

- (void)presentationControllerDidDismiss:(UIPresentationController*)presentationController {
	(void)presentationController;
	BtrcShimFolderDialog* target = self->dialog;
	if (target == NULL) { return; }
	pthread_mutex_lock(&target->lock);
	if (target->state == 0) { target->state = 2; }
	pthread_mutex_unlock(&target->lock);
	btrcShimPushWake();
}
@end

BtrcShimFolderDialog* btrcShimFolderDialogOpen(BtrcShimWindow* handle, const char* initialDirectory, const char* title) {
	(void)title;
	BtrcShimFolderDialog* dialog = calloc(1, sizeof *dialog);
	if (dialog == NULL) { return NULL; }
	pthread_mutex_init(&dialog->lock, NULL);
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	NSString* initialPath = (initialDirectory != NULL && initialDirectory[0] != '\0') ? btrcUIKitString(initialDirectory) : nil;
	BtrcUIKitFolderPickerDelegate* delegate = [[BtrcUIKitFolderPickerDelegate alloc] init];
	delegate->dialog = dialog;
	dialog->delegate = delegate;
	btrcUIKitOnMain(^{
		BtrcUIKitWindow* host = (window != nil && [btrcUIKitShown containsObject:window]) ? window : btrcUIKitTop();
		if (host == nil) {
			pthread_mutex_lock(&dialog->lock);
			dialog->state = 3;
			btrcUIKitFail("no active iOS window to present the folder picker");
			pthread_mutex_unlock(&dialog->lock);
			return;
		}
		UIViewController* presenter = btrcUIKitPresenter(host);
		while (presenter.presentedViewController != nil) { presenter = presenter.presentedViewController; }
		UIDocumentPickerViewController* picker = [[UIDocumentPickerViewController alloc] initForOpeningContentTypes:@[UTTypeFolder]];
		picker.allowsMultipleSelection = NO;
		if (initialPath != nil && initialPath.length > 0u) {
			picker.directoryURL = [NSURL fileURLWithPath:initialPath];
		}
		picker.delegate = delegate;
		picker.presentationController.delegate = delegate;
		dialog->picker = picker;
		btrcUIKitLockYield();
		[presenter presentViewController:picker animated:YES completion:nil];
	});
	[initialPath release];
	return dialog;
}

int btrcShimFolderDialogState(BtrcShimFolderDialog* dialog) {
	if (dialog == NULL) { return 3; }
	pthread_mutex_lock(&dialog->lock);
	int state = dialog->state;
	pthread_mutex_unlock(&dialog->lock);
	return state;
}

const char* btrcShimFolderDialogPath(const BtrcShimFolderDialog* dialog) {
	if (dialog == NULL || dialog->path == NULL) { return ""; }
	return dialog->path;
}

void btrcShimFolderDialogRelease(BtrcShimFolderDialog* dialog) {
	if (dialog == NULL) { return; }
	BtrcUIKitFolderPickerDelegate* delegate = (BtrcUIKitFolderPickerDelegate*)dialog->delegate;
	UIViewController* picker = dialog->picker;
	if (delegate != nil || picker != nil) {
		btrcUIKitOnMain(^{
			if (delegate != nil) { delegate->dialog = NULL; }
			if (picker != nil) {
				if (picker.presentingViewController != nil && !picker.beingDismissed) {
					[picker dismissViewControllerAnimated:YES completion:nil];
				}
				[picker release];
			}
		});
		[delegate release];
	}
	free(dialog->path);
	pthread_mutex_destroy(&dialog->lock);
	free(dialog);
}

@interface BtrcUIKitFilePickerDelegate : NSObject <UIDocumentPickerDelegate, UIAdaptivePresentationControllerDelegate> {
@public
	BtrcShimFileDialog* dialog;
	BOOL directoryScope;
}
@end

@implementation BtrcUIKitFilePickerDelegate
- (void)documentPicker:(UIDocumentPickerViewController*)controller didPickDocumentsAtURLs:(NSArray<NSURL*>*)urls {
	(void)controller;
	BtrcShimFileDialog* target = self->dialog;
	if (target == NULL) { return; }
	pthread_mutex_lock(&target->lock);
	NSUInteger count = [urls count];
	if (count == 0) {
		target->state = 3;
		btrcUIKitFail("iOS document picker returned no files");
	} else {
		target->paths = calloc(count, sizeof(char*));
		if (target->paths == NULL) {
			target->state = 3;
			btrcUIKitFail("out of memory copying picked files");
		} else {
			BOOL ok = YES;
			for (NSUInteger i = 0; i < count; i++) {
				NSURL* url = [urls objectAtIndex:i];
				if (self->directoryScope) { btrcUIKitAcquireSecurityScope(url); }
				const char* utf8 = [[url path] UTF8String];
				if (utf8 == NULL || utf8[0] == '\0') { ok = NO; break; }
				target->paths[target->pathCount++] = strdup(utf8);
			}
			target->state = (ok && target->pathCount > 0) ? 1 : 3;
			if (target->state != 1) { btrcUIKitFail("iOS document picker returned an invalid path"); }
		}
	}
	pthread_mutex_unlock(&target->lock);
	btrcShimPushWake();
}

- (void)documentPickerWasCancelled:(UIDocumentPickerViewController*)controller {
	(void)controller;
	BtrcShimFileDialog* target = self->dialog;
	if (target == NULL) { return; }
	pthread_mutex_lock(&target->lock);
	if (target->state == 0) { target->state = 2; }
	pthread_mutex_unlock(&target->lock);
	btrcShimPushWake();
}

- (void)presentationControllerDidDismiss:(UIPresentationController*)presentationController {
	(void)presentationController;
	BtrcShimFileDialog* target = self->dialog;
	if (target == NULL) { return; }
	pthread_mutex_lock(&target->lock);
	if (target->state == 0) { target->state = 2; }
	pthread_mutex_unlock(&target->lock);
	btrcShimPushWake();
}
@end

static NSArray<UTType*>* btrcUIKitFileTypes(const char* filters) {
	NSMutableArray<UTType*>* types = [[NSMutableArray alloc] init];
	if (filters != NULL && filters[0] != '\0') {
		NSMutableSet<NSString*>* seen = [[NSMutableSet alloc] init];
		const char* cursor = filters;
		while (*cursor != '\0') {
			const char* lineEnd = strchr(cursor, '\n');
			size_t lineLen = lineEnd == NULL ? strlen(cursor) : (size_t)(lineEnd - cursor);
			const char* tab = memchr(cursor, '\t', lineLen);
			if (tab != NULL) {
				const char* extStart = tab + 1;
				const char* extLimit = cursor + lineLen;
				while (extStart < extLimit) {
					const char* comma = memchr(extStart, ',', (size_t)(extLimit - extStart));
					size_t extLen = comma == NULL ? (size_t)(extLimit - extStart) : (size_t)(comma - extStart);
					if (extLen > 0) {
						NSString* ext = [[NSString alloc] initWithBytes:extStart length:extLen encoding:NSUTF8StringEncoding];
						if (ext != nil) {
							NSString* lower = [ext lowercaseString];
							if (![seen containsObject:lower]) {
								[seen addObject:lower];
								UTType* type = [UTType typeWithFilenameExtension:lower];
								if (type != nil) { [types addObject:type]; }
							}
							[ext release];
						}
					}
					if (comma == NULL) { break; }
					extStart = comma + 1;
				}
			}
			if (lineEnd == NULL) { break; }
			cursor = lineEnd + 1;
		}
		[seen release];
	}
	if ([types count] == 0) { [types addObject:UTTypeItem]; }
	return types;
}

BtrcShimFileDialog* btrcShimFileDialogOpen(BtrcShimWindow* handle, int mode, const char* title, const char* initialDirectory, const char* defaultName, const char* filters, bool canCreateDirectories) {
	(void)title;
	(void)defaultName;
	(void)canCreateDirectories;
	BtrcShimFileDialog* dialog = calloc(1, sizeof *dialog);
	if (dialog == NULL) { return NULL; }
	pthread_mutex_init(&dialog->lock, NULL);
	BOOL isFolder = (mode == 3 || mode == 4);
	if (mode != 1 && mode != 2 && !isFolder) {
		btrcUIKitFail("iOS document picker supports opening files and folders");
		dialog->state = 4;
		return dialog;
	}
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	NSString* initialPath = (initialDirectory != NULL && initialDirectory[0] != '\0') ? btrcUIKitString(initialDirectory) : nil;
	NSArray<UTType*>* types = isFolder ? [[NSArray alloc] initWithObjects:UTTypeFolder, nil] : btrcUIKitFileTypes(filters);
	BtrcUIKitFilePickerDelegate* delegate = [[BtrcUIKitFilePickerDelegate alloc] init];
	delegate->dialog = dialog;
	delegate->directoryScope = isFolder;
	dialog->delegate = delegate;
	btrcUIKitOnMain(^{
		BtrcUIKitWindow* host = (window != nil && [btrcUIKitShown containsObject:window]) ? window : btrcUIKitTop();
		if (host == nil) {
			pthread_mutex_lock(&dialog->lock);
			dialog->state = 4;
			btrcUIKitFail("no active iOS window to present the file picker");
			pthread_mutex_unlock(&dialog->lock);
			return;
		}
		UIViewController* presenter = btrcUIKitPresenter(host);
		while (presenter.presentedViewController != nil) { presenter = presenter.presentedViewController; }
		UIDocumentPickerViewController* picker = isFolder
			? [[UIDocumentPickerViewController alloc] initForOpeningContentTypes:types]
			: [[UIDocumentPickerViewController alloc] initForOpeningContentTypes:types asCopy:YES];
		picker.allowsMultipleSelection = (mode == 2 || mode == 4) ? YES : NO;
		if (initialPath != nil && initialPath.length > 0u) {
			picker.directoryURL = [NSURL fileURLWithPath:initialPath];
		}
		picker.delegate = delegate;
		picker.presentationController.delegate = delegate;
		dialog->picker = picker;
		btrcUIKitLockYield();
		[presenter presentViewController:picker animated:YES completion:nil];
	});
	[initialPath release];
	[types release];
	return dialog;
}

int btrcShimFileDialogState(BtrcShimFileDialog* dialog) {
	if (dialog == NULL) { return 3; }
	pthread_mutex_lock(&dialog->lock);
	int state = dialog->state;
	pthread_mutex_unlock(&dialog->lock);
	return state;
}

int btrcShimFileDialogPathCount(const BtrcShimFileDialog* dialog) {
	if (dialog == NULL) { return 0; }
	return dialog->pathCount;
}

const char* btrcShimFileDialogPathAt(const BtrcShimFileDialog* dialog, int index) {
	if (dialog == NULL || index < 0 || index >= dialog->pathCount || dialog->paths[index] == NULL) { return ""; }
	return dialog->paths[index];
}

void btrcShimFileDialogRelease(BtrcShimFileDialog* dialog) {
	if (dialog == NULL) { return; }
	BtrcUIKitFilePickerDelegate* delegate = (BtrcUIKitFilePickerDelegate*)dialog->delegate;
	UIViewController* picker = dialog->picker;
	if (delegate != nil || picker != nil) {
		btrcUIKitOnMain(^{
			if (delegate != nil) { delegate->dialog = NULL; }
			if (picker != nil) {
				if (picker.presentingViewController != nil && !picker.beingDismissed) {
					[picker dismissViewControllerAnimated:YES completion:nil];
				}
				[picker release];
			}
		});
		[delegate release];
	}
	for (int i = 0; i < dialog->pathCount; i++) { free(dialog->paths[i]); }
	free(dialog->paths);
	pthread_mutex_destroy(&dialog->lock);
	free(dialog);
}

/* Automation. */

int btrcShimAutomationDisplay(void) { return BTRC_SHIM_DISPLAY_IOS; }

int btrcShimTouchCapability(void) { return BTRC_SHIM_TOUCH_SUPPORTS_DIRECT | BTRC_SHIM_TOUCH_SUPPORTS_INDIRECT; }
const char* btrcShimTouchLimitation(void) { return "UIKit reports indirect pointer interactions, without individual trackpad finger positions"; }

static BtrcUIKitWindow* btrcUIKitWindowWith(unsigned int identifier) {
	for (BtrcUIKitWindow* window in btrcUIKitWindows) {
		if (window->identifier == identifier) { return window; }
	}
	return nil;
}

unsigned int btrcShimWindowNamed(const char* title) {
	__block unsigned int found = 0u;
	NSString* name = btrcUIKitString(title);
	btrcUIKitOnMain(^{
		for (BtrcUIKitWindow* window in btrcUIKitWindows) {
			if ([window->title isEqualToString:name]) { found = window->identifier; break; }
		}
	});
	[name release];
	return found;
}

unsigned long btrcShimAutomationSerial(void) {
	pthread_mutex_lock(&btrcUIKitQueue.lock);
	unsigned long serial = btrcUIKitQueue.serial;
	pthread_mutex_unlock(&btrcUIKitQueue.lock);
	return serial;
}

/* Wait until something arrives after `serial` and arrivals then pause, or the timeout passes. */
int btrcShimAutomationAwait(unsigned long serial, int timeoutMilliseconds) {
	struct timespec deadline = btrcUIKitDeadline(timeoutMilliseconds < 0 ? 0 : timeoutMilliseconds);
	int arrived = 0;
	pthread_mutex_lock(&btrcUIKitQueue.lock);
	while (btrcUIKitQueue.serial == serial) {
		if (pthread_cond_timedwait(&btrcUIKitQueue.arrived, &btrcUIKitQueue.lock, &deadline) != 0) { break; }
	}
	if (btrcUIKitQueue.serial != serial) {
		arrived = 1;
		for (;;) {
			unsigned long seen = btrcUIKitQueue.serial;
			struct timespec pause = btrcUIKitDeadline(20);
			pthread_cond_timedwait(&btrcUIKitQueue.arrived, &btrcUIKitQueue.lock, &pause);
			if (btrcUIKitQueue.serial == seen) { break; }
		}
	}
	pthread_mutex_unlock(&btrcUIKitQueue.lock);
	return arrived;
}

int btrcShimAutomationPointer(unsigned int identifier, double* x, double* y) {
	__block int inside = 0;
	btrcUIKitOnMain(^{
		BtrcUIKitWindow* window = btrcUIKitWindowWith(identifier);
		if (window == nil) { return; }
		inside = window->pointerInside ? 1 : 0;
		*x = window->pointer.x;
		*y = window->pointer.y;
	});
	return inside;
}

int btrcShimAutomationWindows(void) {
	__block int count = 0;
	btrcUIKitOnMain(^{ count = (int)btrcUIKitWindows.count; });
	return count;
}

int btrcShimAutomationTextFocused(unsigned int identifier) {
	__block int focused = 0;
	btrcUIKitOnMain(^{
		BtrcUIKitWindow* window = btrcUIKitWindowWith(identifier);
		focused = window != nil && btrcUIKitControlsTextFocused(window) ? 1 : 0;
	});
	return focused;
}

/* Where the window's content is on the screen, in the screen's points, when
 * it is the window on show and the scene is the one a person is using; and
 * the screen's size. For a tool that sends input to the screen. The system
 * brings a scene to the screen with an animation of its own, during which
 * the scene is not yet where it will be: the answer waits that out. */
int btrcUIKitAutomationOrigin(unsigned int identifier, double* x, double* y) {
	__block int shown = 0;
	btrcUIKitOnMain(^{
		BtrcUIKitWindow* window = btrcUIKitWindowWith(identifier);
		if (window == nil || btrcUIKitTop() != window || !btrcUIKitActive || window->native.windowScene == nil) { return; }
		if (CACurrentMediaTime() - btrcUIKitActiveSince < BTRC_UIKIT_SCENE_ARRIVAL_SECONDS) { return; }
		CGPoint origin = [window->content convertPoint:CGPointZero toCoordinateSpace:window->native.windowScene.screen.coordinateSpace];
		*x = origin.x;
		*y = origin.y;
		shown = 1;
	});
	return shown;
}

/* The frame, in the screen's points, of the scene's part of the screen as
 * the window on show fills it, once the scene has arrived there: 1 when the
 * scene is as wide as a tablet's own (a regular width), 2 when it is as
 * narrow as a phone's (compact), 0 when nothing has been on show yet. With
 * no window on show any more, the scene the last one lived in answers for
 * itself: the system keeps it as that window left it. */
int btrcUIKitAutomationScene(double* x, double* y, double* width, double* height) {
	__block int kind = 0;
	btrcUIKitOnMain(^{
		BtrcUIKitWindow* window = btrcUIKitTop();
		UIWindowScene* scene = window != nil ? window->native.windowScene : (btrcUIKitShows != 0 ? btrcUIKitScene : nil);
		if (scene == nil || !btrcUIKitActive) { return; }
		if (CACurrentMediaTime() - btrcUIKitActiveSince < BTRC_UIKIT_SCENE_ARRIVAL_SECONDS) { return; }
		id<UICoordinateSpace> part = window != nil ? (id<UICoordinateSpace>)window->native : scene.coordinateSpace;
		CGRect frame = [part convertRect:part.bounds toCoordinateSpace:scene.screen.coordinateSpace];
		*x = frame.origin.x;
		*y = frame.origin.y;
		*width = frame.size.width;
		*height = frame.size.height;
		UITraitCollection* traits = window != nil ? window->native.traitCollection : scene.traitCollection;
		kind = traits.horizontalSizeClass == UIUserInterfaceSizeClassCompact ? 2 : 1;
	});
	return kind;
}

/* How many times the program has put a window on show. */
int btrcUIKitAutomationShows(void) {
	__block int shows = 0;
	btrcUIKitOnMain(^{ shows = btrcUIKitShows; });
	return shows;
}

void btrcUIKitAutomationScreen(double* width, double* height) {
	btrcUIKitOnMain(^{
		CGSize size = btrcUIKitScene == nil ? CGSizeZero : btrcUIKitScene.screen.bounds.size;
		*width = size.width;
		*height = size.height;
	});
}

static bool btrcUIKitWindowExists(unsigned int windowId) {
	__block bool found = false;
	btrcUIKitOnMain(^{ found = btrcUIKitWindowWith(windowId) != nil; });
	return found;
}

static bool btrcUIKitInjectEmit(void* ctx, const BtrcShimEvent* event, const char* text) {
	(void)ctx;
	return btrcUIKitPush(event, text);
}

bool btrcShimInjectClick(unsigned int windowId, double x, double y, int button, int clickCount) {
	if (!btrcUIKitWindowExists(windowId)) { return false; }
	return btrcShimEmitClickEvents(btrcUIKitInjectEmit, NULL, windowId, x, y, button, clickCount);
}

bool btrcShimInjectDrag(unsigned int windowId, double fromX, double fromY, double toX, double toY, int steps) {
	if (!btrcUIKitWindowExists(windowId)) { return false; }
	return btrcShimEmitDragEvents(btrcUIKitInjectEmit, NULL, windowId, fromX, fromY, toX, toY, steps);
}

bool btrcShimInjectScroll(unsigned int windowId, double x, double y, double dx, double dy, bool momentum) {
	if (!btrcUIKitWindowExists(windowId)) { return false; }
	return btrcShimEmitScrollEvents(btrcUIKitInjectEmit, NULL, windowId, x, y, dx, dy, momentum);
}

bool btrcShimInjectTwoFingerSwipe(unsigned int windowId, double x, double y, double dx, double dy, int steps) {
	if (!btrcUIKitWindowExists(windowId)) { return false; }
	double nowSec = (double)btrcShimTicksNS() / 1e9;
	return btrcShimEmitTwoFingerSwipeEvents(btrcUIKitInjectEmit, NULL, windowId, x, y, dx, dy, steps, nowSec);
}

bool btrcShimInjectPinch(unsigned int windowId, double x, double y, double magnification, int steps) {
	if (!btrcUIKitWindowExists(windowId)) { return false; }
	double nowSec = (double)btrcShimTicksNS() / 1e9;
	return btrcShimEmitPinchEvents(btrcUIKitInjectEmit, NULL, windowId, x, y, magnification, steps, nowSec);
}

bool btrcShimInjectKey(unsigned int windowId, const char* keyName, const char* text, unsigned int modifiers) {
	if (!btrcUIKitWindowExists(windowId)) { return false; }
	return btrcShimEmitKeyEvents(btrcUIKitInjectEmit, NULL, windowId, keyName, text, modifiers);
}

unsigned char* btrcShimCaptureWindowRgba(unsigned int windowId, int* outWidth, int* outHeight) {
	if (outWidth == NULL || outHeight == NULL) { return NULL; }
	*outWidth = 0;
	*outHeight = 0;
	__block unsigned char* rgba = NULL;
	__block int capturedW = 0;
	__block int capturedH = 0;
	btrcUIKitOnMain(^{
		BtrcUIKitWindow* window = btrcUIKitWindowWith(windowId);
		if (window == nil || window->content == nil) { return; }
		CGSize size = window->content.bounds.size;
		CGFloat scale = window->native.screen != nil ? window->native.screen.scale : UIScreen.mainScreen.scale;
		if (scale <= 0.0) { scale = 1.0; }
		int pw = (int)(size.width * scale + 0.5);
		int ph = (int)(size.height * scale + 0.5);
		if (pw <= 0 || ph <= 0) {
			pw = window->askedWidth > 0 ? window->askedWidth : 0;
			ph = window->askedHeight > 0 ? window->askedHeight : 0;
		}
		if (pw <= 0 || ph <= 0) { return; }
		if ((size_t)pw > SIZE_MAX / 4u || (size_t)ph > (SIZE_MAX / 4u) / (size_t)pw) { return; }
		size_t byteCount = (size_t)pw * (size_t)ph * 4u;
		unsigned char* pixels = (unsigned char*)calloc(1u, byteCount);
		if (pixels == NULL) { return; }
		CGColorSpaceRef space = CGColorSpaceCreateWithName(kCGColorSpaceSRGB);
		CGContextRef ctx = CGBitmapContextCreate(
			pixels,
			(size_t)pw,
			(size_t)ph,
			8u,
			(size_t)pw * 4u,
			space,
			(CGBitmapInfo)kCGImageAlphaPremultipliedLast | kCGBitmapByteOrder32Big
		);
		CGColorSpaceRelease(space);
		if (ctx != NULL) {
			if (size.width > 0.0 && size.height > 0.0) {
				CGContextTranslateCTM(ctx, 0.0, (CGFloat)ph);
				CGContextScaleCTM(ctx, (CGFloat)pw / size.width, -(CGFloat)ph / size.height);
				[window->content.layer renderInContext:ctx];
			}
			CGContextRelease(ctx);
		}
		rgba = pixels;
		capturedW = pw;
		capturedH = ph;
	});
	*outWidth = capturedW;
	*outHeight = capturedH;
	return rgba;
}
