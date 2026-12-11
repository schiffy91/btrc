/* Window modes for AppKit windows: full screen, pointer lock and keyboard
 * grab, with the same meaning as BtrcShimWindowMode in Shim/Shim.h.
 *
 * Each window keeps a BtrcWindowModeState as an associated object. Changes
 * and pointer movement are queued here, on the main thread, and the BTRC
 * window takes them in its next turn (btrcTakeModeChange,
 * btrcTakePointerMotion) after the wake notification it named.
 *
 * Full screen is the system's own (toggleFullScreen:), which moves the window
 * to a Space of its own. A request made while the application is not active
 * waits until it is, so a program that is starting, or one running in the
 * background, never takes the screen from the app the person is using.
 *
 * Pointer lock detaches the pointer from the mouse
 * (CGAssociateMouseAndMouseCursorPosition) and hides it; movement is the
 * mouse events' deltaX and deltaY, which carry the system's pointer
 * acceleration. Only the key window of the active application can take it.
 *
 * Keyboard grab is an event tap on the session's keyboard events, which needs
 * the Accessibility permission (CGPreflightPostEventAccess). While the window
 * is key, every key event is taken from the system, so the shortcuts it keeps
 * (Command-Tab, Command-Space, Mission Control keys) do not act, and is posted
 * to this application as an ordinary key event. The tap cannot take what the
 * system handles before the session (Control-Command-Q to lock the screen,
 * the power button, Command-Option-Escape's force quit window in some
 * releases) or anything while secure input is on.
 *
 * The lock and the grab end with FOCUS_LOST when the window stops being key
 * or the application stops being active, and do not come back by themselves. */

#import <AppKit/AppKit.h>
#import <CoreGraphics/CoreGraphics.h>
#import <objc/runtime.h>
#include <stdbool.h>
#include <stdint.h>
#include "AppKit.h"

#if __has_feature(objc_arc)
#define BTRC_WM_RELEASE(obj) ((void)(obj))
#define BTRC_WM_BRIDGE_TO_VOID(obj) ((__bridge void *)(obj))
#define BTRC_WM_BRIDGE_FROM_VOID(type, ptr) ((__bridge type)(ptr))
#else
#define BTRC_WM_RELEASE(obj) do { if ((obj) != nil) { [(obj) release]; } } while (0)
#define BTRC_WM_BRIDGE_TO_VOID(obj) ((void *)(obj))
#define BTRC_WM_BRIDGE_FROM_VOID(type, ptr) ((type)(ptr))
#endif

/* The values of BtrcShimWindowMode and BtrcShimWindowModeReason. */
enum {
	BTRC_WM_FULL_SCREEN = 0,
	BTRC_WM_POINTER_LOCK = 1,
	BTRC_WM_KEYBOARD_GRAB = 2,
	BTRC_WM_MODES = 3
};
enum {
	BTRC_WM_REQUESTED = 0,
	BTRC_WM_USER = 1,
	BTRC_WM_FOCUS_LOST = 2,
	BTRC_WM_REFUSED = 3
};
enum { BTRC_WM_QUEUE = 64 };

/* How long the system has to start a full-screen transition it was asked
 * for, and to finish one it started, before the request counts as refused. */
static const NSTimeInterval kBtrcFullScreenStart = 2.0;
static const NSTimeInterval kBtrcFullScreenFinish = 6.0;

static const void *kBtrcWindowModesKey = &kBtrcWindowModesKey;

@interface BtrcWindowModeState : NSObject {
@public
	__unsafe_unretained NSWindow *_window;
	NSString *_wake;
	BOOL _active[BTRC_WM_MODES];
	/* Full screen: what the program asked for last, whether a transition the
	 * program started is under way, and a request waiting for activation. */
	BOOL _fullWanted;
	BOOL _fullAsked;
	BOOL _fullDeferred;
	BOOL _fullTransition;
	unsigned long long _fullGeneration;
	/* Pointer lock. */
	id _motionMonitor;
	BOOL _cursorHidden;
	BOOL _acceptedMouseMoved;
	double _deltaX;
	double _deltaY;
	unsigned long long _motionTimestampNs;
	BOOL _moved;
	double _takenDeltaX;
	double _takenDeltaY;
	unsigned long long _takenTimestampNs;
	/* Keyboard grab. */
	CFMachPortRef _tap;
	CFRunLoopSourceRef _tapSource;
	/* Mode changes waiting for the BTRC window, oldest first. */
	int _queue[BTRC_WM_QUEUE][3];
	int _queueHead;
	int _queueCount;
	int _taken[3];
	NSMutableArray *_observers;
}
- (instancetype)initWithWindow:(NSWindow *)window;
@end

static void btrcWindowModesWake(BtrcWindowModeState *state) {
	if (state->_wake != nil && state->_wake.length > 0) {
		[[NSNotificationCenter defaultCenter] postNotificationName:state->_wake object:nil];
	}
}

static void btrcWindowModesNote(BtrcWindowModeState *state, int mode, BOOL on, int reason) {
	state->_active[mode] = on;
	if (state->_queueCount == BTRC_WM_QUEUE) {
		/* A BTRC window that has stopped taking changes loses the oldest. */
		state->_queueHead = (state->_queueHead + 1) % BTRC_WM_QUEUE;
		state->_queueCount--;
	}
	int slot = (state->_queueHead + state->_queueCount) % BTRC_WM_QUEUE;
	state->_queue[slot][0] = mode;
	state->_queue[slot][1] = on ? 1 : 0;
	state->_queue[slot][2] = reason;
	state->_queueCount++;
	btrcWindowModesWake(state);
}

static BOOL btrcWindowModesCanHoldInput(BtrcWindowModeState *state) {
	NSWindow *window = state->_window;
	return window != nil && [NSApp isActive] && [window isKeyWindow] && [window isVisible] && ![window isMiniaturized];
}

static unsigned long long btrcWindowModesNow(void) {
	return (unsigned long long)([[NSProcessInfo processInfo] systemUptime] * 1000000000.0);
}

/* Pointer lock. */

static void btrcWindowModesUnlockPointer(BtrcWindowModeState *state) {
	if (state->_motionMonitor != nil) {
		[NSEvent removeMonitor:state->_motionMonitor];
		BTRC_WM_RELEASE(state->_motionMonitor);
		state->_motionMonitor = nil;
	}
	(void)CGAssociateMouseAndMouseCursorPosition(true);
	if (state->_cursorHidden) {
		[NSCursor unhide];
		state->_cursorHidden = NO;
	}
	if (state->_window != nil) { [state->_window setAcceptsMouseMovedEvents:state->_acceptedMouseMoved]; }
	state->_deltaX = 0.0;
	state->_deltaY = 0.0;
	state->_moved = NO;
}

static BOOL btrcWindowModesLockPointer(BtrcWindowModeState *state) {
	NSWindow *window = state->_window;
	NSView *content = [window contentView];
	if (content == nil) { return NO; }
	/* Hold the pointer over the middle of the content, so buttons pressed while
	 * it is locked land in this window. */
	NSRect bounds = [content convertRect:[content bounds] toView:nil];
	NSRect onScreen = [window convertRectToScreen:bounds];
	NSScreen *primary = [[NSScreen screens] count] > 0 ? [[NSScreen screens] objectAtIndex:0] : nil;
	if (primary == nil) { return NO; }
	CGPoint middle = CGPointMake(NSMidX(onScreen), NSMaxY([primary frame]) - NSMidY(onScreen));
	if (CGWarpMouseCursorPosition(middle) != kCGErrorSuccess) { return NO; }
	if (CGAssociateMouseAndMouseCursorPosition(false) != kCGErrorSuccess) { return NO; }
	state->_acceptedMouseMoved = [window acceptsMouseMovedEvents];
	[window setAcceptsMouseMovedEvents:YES];
	[NSCursor hide];
	state->_cursorHidden = YES;
	NSEventMask mask = NSEventMaskMouseMoved | NSEventMaskLeftMouseDragged | NSEventMaskRightMouseDragged | NSEventMaskOtherMouseDragged;
	BtrcWindowModeState *owner = state;
	id monitor = [NSEvent addLocalMonitorForEventsMatchingMask:mask handler:^NSEvent *(NSEvent *event) {
		if (!owner->_active[BTRC_WM_POINTER_LOCK]) { return event; }
		owner->_deltaX += [event deltaX];
		owner->_deltaY += [event deltaY];
		owner->_motionTimestampNs = (unsigned long long)([event timestamp] * 1000000000.0);
		owner->_moved = YES;
		btrcWindowModesWake(owner);
		/* Absolute movement does not reach the views while the lock is on. */
		return nil;
	}];
	if (monitor == nil) {
		btrcWindowModesUnlockPointer(state);
		return NO;
	}
#if !__has_feature(objc_arc)
	[monitor retain];
#endif
	state->_motionMonitor = monitor;
	return YES;
}

/* Keyboard grab. */

static CGEventRef btrcWindowModesTap(CGEventTapProxy proxy, CGEventType type, CGEventRef event, void *context) {
	(void)proxy;
	BtrcWindowModeState *state = BTRC_WM_BRIDGE_FROM_VOID(BtrcWindowModeState *, context);
	if (type == kCGEventTapDisabledByTimeout) {
		if (state->_tap != NULL) { CGEventTapEnable(state->_tap, true); }
		return event;
	}
	if (type == kCGEventTapDisabledByUserInput) { return event; }
	if (!state->_active[BTRC_WM_KEYBOARD_GRAB] || !btrcWindowModesCanHoldInput(state)) { return event; }
	if (type != kCGEventKeyDown && type != kCGEventKeyUp && type != kCGEventFlagsChanged) { return event; }
	NSEvent *key = [NSEvent eventWithCGEvent:event];
	if (key == nil) { return event; }
	[NSApp postEvent:key atStart:NO];
	return NULL;
}

static void btrcWindowModesUngrab(BtrcWindowModeState *state) {
	if (state->_tapSource != NULL) {
		CFRunLoopRemoveSource(CFRunLoopGetMain(), state->_tapSource, kCFRunLoopCommonModes);
		CFRelease(state->_tapSource);
		state->_tapSource = NULL;
	}
	if (state->_tap != NULL) {
		CGEventTapEnable(state->_tap, false);
		CFMachPortInvalidate(state->_tap);
		CFRelease(state->_tap);
		state->_tap = NULL;
	}
}

static BOOL btrcWindowModesGrab(BtrcWindowModeState *state) {
	CGEventMask mask = CGEventMaskBit(kCGEventKeyDown) | CGEventMaskBit(kCGEventKeyUp) | CGEventMaskBit(kCGEventFlagsChanged);
	state->_tap = CGEventTapCreate(kCGSessionEventTap, kCGHeadInsertEventTap, kCGEventTapOptionDefault, mask, btrcWindowModesTap, BTRC_WM_BRIDGE_TO_VOID(state));
	if (state->_tap == NULL) { return NO; }
	state->_tapSource = CFMachPortCreateRunLoopSource(kCFAllocatorDefault, state->_tap, 0);
	if (state->_tapSource == NULL) {
		btrcWindowModesUngrab(state);
		return NO;
	}
	CFRunLoopAddSource(CFRunLoopGetMain(), state->_tapSource, kCFRunLoopCommonModes);
	CGEventTapEnable(state->_tap, true);
	return YES;
}

/* Losing the keyboard ends the lock and the grab. */
static void btrcWindowModesFocusLost(BtrcWindowModeState *state) {
	if (state->_active[BTRC_WM_POINTER_LOCK]) {
		btrcWindowModesUnlockPointer(state);
		btrcWindowModesNote(state, BTRC_WM_POINTER_LOCK, NO, BTRC_WM_FOCUS_LOST);
	}
	if (state->_active[BTRC_WM_KEYBOARD_GRAB]) {
		btrcWindowModesUngrab(state);
		btrcWindowModesNote(state, BTRC_WM_KEYBOARD_GRAB, NO, BTRC_WM_FOCUS_LOST);
	}
}

/* Full screen. */

static BOOL btrcWindowModesIsFullScreen(BtrcWindowModeState *state) {
	return state->_window != nil && ([state->_window styleMask] & NSWindowStyleMaskFullScreen) != 0;
}

static void btrcWindowModesStartFullScreen(BtrcWindowModeState *state);

/* The system has not started or finished a transition it was asked for. */
static void btrcWindowModesFullScreenDeadline(BtrcWindowModeState *state, unsigned long long generation, BOOL started) {
	NSTimeInterval delay = started ? kBtrcFullScreenFinish : kBtrcFullScreenStart;
	BtrcWindowModeState *owner = state;
#if !__has_feature(objc_arc)
	[owner retain];
#endif
	dispatch_after(dispatch_time(DISPATCH_TIME_NOW, (int64_t)(delay * (double)NSEC_PER_SEC)), dispatch_get_main_queue(), ^{
		/* The start deadline does not apply once the transition has begun. */
		BOOL current = owner->_window != nil && owner->_fullAsked && owner->_fullGeneration == generation && owner->_fullTransition == started;
		if (current) {
			owner->_fullAsked = NO;
			owner->_fullTransition = NO;
			BOOL now = btrcWindowModesIsFullScreen(owner);
			if (now != owner->_active[BTRC_WM_FULL_SCREEN]) {
				btrcWindowModesNote(owner, BTRC_WM_FULL_SCREEN, now, now == owner->_fullWanted ? BTRC_WM_REQUESTED : BTRC_WM_REFUSED);
			} else if (owner->_fullWanted && !now) {
				btrcWindowModesNote(owner, BTRC_WM_FULL_SCREEN, NO, BTRC_WM_REFUSED);
			}
		}
		BTRC_WM_RELEASE(owner);
	});
}

static void btrcWindowModesStartFullScreen(BtrcWindowModeState *state) {
	NSWindow *window = state->_window;
	if (window == nil || btrcWindowModesIsFullScreen(state) == state->_fullWanted) {
		state->_fullAsked = NO;
		return;
	}
	if (state->_fullWanted) {
		[window setCollectionBehavior:([window collectionBehavior] | NSWindowCollectionBehaviorFullScreenPrimary)];
	}
	state->_fullAsked = YES;
	state->_fullTransition = NO;
	state->_fullGeneration++;
	[window toggleFullScreen:nil];
	btrcWindowModesFullScreenDeadline(state, state->_fullGeneration, NO);
}

static void btrcWindowModesFullScreenChanged(BtrcWindowModeState *state, BOOL on) {
	BOOL asked = state->_fullAsked && state->_fullWanted == on;
	state->_fullAsked = NO;
	state->_fullTransition = NO;
	if (!asked) {
		/* The person used the window's button or the system's shortcut: what
		 * they chose becomes what is wanted. */
		state->_fullWanted = on;
		state->_fullDeferred = NO;
	}
	if (state->_active[BTRC_WM_FULL_SCREEN] != on) {
		btrcWindowModesNote(state, BTRC_WM_FULL_SCREEN, on, asked ? BTRC_WM_REQUESTED : BTRC_WM_USER);
	}
	/* The program changed its mind during the transition. */
	if (state->_fullWanted != on && !state->_fullDeferred) { btrcWindowModesStartFullScreen(state); }
}

@implementation BtrcWindowModeState

- (instancetype)initWithWindow:(NSWindow *)window {
	self = [super init];
	if (self == nil) { return nil; }
	_window = window;
	/* The person may have put the window in full screen before anything asked. */
	_active[BTRC_WM_FULL_SCREEN] = ([window styleMask] & NSWindowStyleMaskFullScreen) != 0;
	_fullWanted = _active[BTRC_WM_FULL_SCREEN];
	_observers = [[NSMutableArray alloc] init];
	NSNotificationCenter *center = [NSNotificationCenter defaultCenter];
	BtrcWindowModeState *owner = self;
	NSOperationQueue *main = [NSOperationQueue mainQueue];
	void (^observe)(NSNotificationName, id, void (^)(NSNotification *)) = ^(NSNotificationName name, id object, void (^block)(NSNotification *)) {
		id token = [center addObserverForName:name object:object queue:main usingBlock:block];
		if (token != nil) { [owner->_observers addObject:token]; }
	};
	observe(NSWindowWillEnterFullScreenNotification, window, ^(NSNotification *note) {
		(void)note;
		if (owner->_fullAsked && !owner->_fullTransition) {
			owner->_fullTransition = YES;
			btrcWindowModesFullScreenDeadline(owner, owner->_fullGeneration, YES);
		}
	});
	observe(NSWindowWillExitFullScreenNotification, window, ^(NSNotification *note) {
		(void)note;
		if (owner->_fullAsked && !owner->_fullTransition) {
			owner->_fullTransition = YES;
			btrcWindowModesFullScreenDeadline(owner, owner->_fullGeneration, YES);
		}
	});
	observe(NSWindowDidEnterFullScreenNotification, window, ^(NSNotification *note) {
		(void)note;
		btrcWindowModesFullScreenChanged(owner, YES);
	});
	observe(NSWindowDidExitFullScreenNotification, window, ^(NSNotification *note) {
		(void)note;
		btrcWindowModesFullScreenChanged(owner, NO);
	});
	observe(NSWindowDidResignKeyNotification, window, ^(NSNotification *note) {
		(void)note;
		btrcWindowModesFocusLost(owner);
	});
	observe(NSWindowDidMiniaturizeNotification, window, ^(NSNotification *note) {
		(void)note;
		btrcWindowModesFocusLost(owner);
	});
	observe(NSApplicationDidResignActiveNotification, nil, ^(NSNotification *note) {
		(void)note;
		btrcWindowModesFocusLost(owner);
	});
	observe(NSApplicationDidBecomeActiveNotification, nil, ^(NSNotification *note) {
		(void)note;
		if (owner->_fullDeferred) {
			owner->_fullDeferred = NO;
			btrcWindowModesStartFullScreen(owner);
		}
	});
	return self;
}

- (void)end {
	if (_active[BTRC_WM_POINTER_LOCK]) { btrcWindowModesUnlockPointer(self); }
	btrcWindowModesUngrab(self);
	for (id token in _observers) { [[NSNotificationCenter defaultCenter] removeObserver:token]; }
	[_observers removeAllObjects];
	for (int mode = 0; mode < BTRC_WM_MODES; mode++) { _active[mode] = NO; }
	_fullAsked = NO;
	_fullDeferred = NO;
	_fullWanted = NO;
	_queueCount = 0;
	_window = nil;
}

#if !__has_feature(objc_arc)
- (void)dealloc {
	[_observers release];
	[_wake release];
	[super dealloc];
}
#endif

@end

static BtrcWindowModeState *btrcWindowModesFor(NSWindow *window, BOOL create) {
	if (window == nil) { return nil; }
	BtrcWindowModeState *state = objc_getAssociatedObject(window, kBtrcWindowModesKey);
	if (state == nil && create) {
		state = [[BtrcWindowModeState alloc] initWithWindow:window];
		objc_setAssociatedObject(window, kBtrcWindowModesKey, state, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
		BTRC_WM_RELEASE(state);
	}
	return state;
}

static BtrcWindowModeState *btrcWindowModesWatch(NSWindow *window, NSString *wake) {
	BtrcWindowModeState *state = btrcWindowModesFor(window, YES);
	if (state == nil || state->_window == nil) { return nil; }
	if (wake != state->_wake) {
		NSString *copy = [wake copy];
		BTRC_WM_RELEASE(state->_wake);
		state->_wake = copy;
	}
	return state;
}

@implementation NSWindow (BtrcModes)

- (BOOL)btrcSupportsMode:(int)mode {
	if (mode == BTRC_WM_FULL_SCREEN || mode == BTRC_WM_POINTER_LOCK) { return YES; }
	if (mode == BTRC_WM_KEYBOARD_GRAB) { return CGPreflightPostEventAccess() ? YES : NO; }
	return NO;
}

- (void)btrcWatchModesWithWakeNotification:(NSString *)wake {
	(void)btrcWindowModesWatch(self, wake);
}

- (void)btrcRequestMode:(int)mode on:(BOOL)on wakeNotification:(NSString *)wake {
	if (mode < 0 || mode >= BTRC_WM_MODES) { return; }
	BtrcWindowModeState *state = btrcWindowModesWatch(self, wake);
	if (state == nil) { return; }
	if (mode == BTRC_WM_FULL_SCREEN) {
		BOOL pending = state->_fullAsked || state->_fullDeferred;
		if (state->_fullWanted == on && (pending || state->_active[mode] == on)) { return; }
		state->_fullWanted = on;
		if (state->_fullDeferred && !on) {
			/* Taken back before the application became active. */
			state->_fullDeferred = NO;
			return;
		}
		if (state->_fullAsked) { return; } /* applied when the transition under way ends */
		if (on && ![NSApp isActive]) {
			state->_fullDeferred = YES;
			return;
		}
		btrcWindowModesStartFullScreen(state);
		return;
	}
	if (state->_active[mode] == on) { return; }
	if (mode == BTRC_WM_POINTER_LOCK) {
		if (!on) {
			btrcWindowModesUnlockPointer(state);
			btrcWindowModesNote(state, mode, NO, BTRC_WM_REQUESTED);
			return;
		}
		BOOL locked = btrcWindowModesCanHoldInput(state) && btrcWindowModesLockPointer(state);
		btrcWindowModesNote(state, mode, locked, locked ? BTRC_WM_REQUESTED : BTRC_WM_REFUSED);
		return;
	}
	if (!on) {
		btrcWindowModesUngrab(state);
		btrcWindowModesNote(state, mode, NO, BTRC_WM_REQUESTED);
		return;
	}
	BOOL grabbed = CGPreflightPostEventAccess() && btrcWindowModesCanHoldInput(state) && btrcWindowModesGrab(state);
	btrcWindowModesNote(state, mode, grabbed, grabbed ? BTRC_WM_REQUESTED : BTRC_WM_REFUSED);
}

- (BOOL)btrcModeActive:(int)mode {
	BtrcWindowModeState *state = btrcWindowModesFor(self, NO);
	if (state == nil) { return mode == BTRC_WM_FULL_SCREEN && ([self styleMask] & NSWindowStyleMaskFullScreen) != 0; }
	return mode >= 0 && mode < BTRC_WM_MODES && state->_active[mode];
}

- (BOOL)btrcTakeModeChange {
	BtrcWindowModeState *state = btrcWindowModesFor(self, NO);
	if (state == nil || state->_queueCount == 0) { return NO; }
	int *change = state->_queue[state->_queueHead];
	state->_taken[0] = change[0];
	state->_taken[1] = change[1];
	state->_taken[2] = change[2];
	state->_queueHead = (state->_queueHead + 1) % BTRC_WM_QUEUE;
	state->_queueCount--;
	return YES;
}

- (int)btrcModeChangeMode {
	BtrcWindowModeState *state = btrcWindowModesFor(self, NO);
	return state != nil ? state->_taken[0] : 0;
}

- (BOOL)btrcModeChangeActive {
	BtrcWindowModeState *state = btrcWindowModesFor(self, NO);
	return state != nil && state->_taken[1] != 0;
}

- (int)btrcModeChangeReason {
	BtrcWindowModeState *state = btrcWindowModesFor(self, NO);
	return state != nil ? state->_taken[2] : 0;
}

- (BOOL)btrcTakePointerMotion {
	BtrcWindowModeState *state = btrcWindowModesFor(self, NO);
	if (state == nil || !state->_moved) { return NO; }
	state->_takenDeltaX = state->_deltaX;
	state->_takenDeltaY = state->_deltaY;
	state->_takenTimestampNs = state->_motionTimestampNs != 0ULL ? state->_motionTimestampNs : btrcWindowModesNow();
	state->_deltaX = 0.0;
	state->_deltaY = 0.0;
	state->_moved = NO;
	return YES;
}

- (double)btrcPointerMotionDeltaX {
	BtrcWindowModeState *state = btrcWindowModesFor(self, NO);
	return state != nil ? state->_takenDeltaX : 0.0;
}

- (double)btrcPointerMotionDeltaY {
	BtrcWindowModeState *state = btrcWindowModesFor(self, NO);
	return state != nil ? state->_takenDeltaY : 0.0;
}

- (unsigned long long)btrcPointerMotionTimestampNs {
	BtrcWindowModeState *state = btrcWindowModesFor(self, NO);
	return state != nil ? state->_takenTimestampNs : 0ULL;
}

- (void)btrcEndModes {
	BtrcWindowModeState *state = btrcWindowModesFor(self, NO);
	if (state == nil) { return; }
	[state end];
	objc_setAssociatedObject(self, kBtrcWindowModesKey, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
}

@end
