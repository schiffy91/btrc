#import "AppKitTouches.h"

#define BTRC_TOUCH_CAPACITY 16

typedef struct BTRCTouchRecord {
	long long identity;
	long phase;
	bool direct;
	double x;
	double y;
} BTRCTouchRecord;

@implementation BTRCTouchTracker {
	NSMutableDictionary *_identities;
	long long _next;
	BTRCTouchRecord _records[BTRC_TOUCH_CAPACITY];
	long _count;
	double _timestamp;
	double _width;
	double _height;
}

+ (instancetype)tracker {
#if __has_feature(objc_arc)
	return [self new];
#else
	return [[self new] autorelease];
#endif
}

- (instancetype)init {
	self = [super init];
	if (self != nil) {
		_identities = [NSMutableDictionary new];
		_next = 1;
	}
	return self;
}

#if !__has_feature(objc_arc)
- (void)dealloc {
	[_identities release];
	[super dealloc];
}
#endif

- (void)attachToView:(NSView *)view {
	if (view == nil) { return; }
	view.allowedTouchTypes = view.allowedTouchTypes | NSTouchTypeMaskIndirect;
	view.wantsRestingTouches = NO;
}

static long btrcTouchPhase(NSTouchPhase phase) {
	if ((phase & NSTouchPhaseCancelled) != 0) { return 4; }
	if ((phase & NSTouchPhaseEnded) != 0) { return 3; }
	if ((phase & NSTouchPhaseBegan) != 0) { return 0; }
	if ((phase & NSTouchPhaseMoved) != 0) { return 1; }
	return 2;
}

static BOOL btrcEventSupportsTouches(NSEventType type) {
	switch (type) {
	case NSEventTypeGesture:
	case NSEventTypeBeginGesture:
	case NSEventTypeEndGesture:
	case NSEventTypeMagnify:
	case NSEventTypeSmartMagnify:
	case NSEventTypeSwipe:
	case NSEventTypeRotate:
	case NSEventTypeDirectTouch:
		return YES;
	default:
		return NO;
	}
}

- (long)captureEvent:(NSEvent *)event inView:(NSView *)view {
	_count = 0;
	if (event == nil || view == nil) { return 0; }
	if (!btrcEventSupportsTouches(event.type)) { return 0; }
	_timestamp = event.timestamp;
	NSSet<NSTouch *> *touches = [event touchesMatchingPhase:NSTouchPhaseAny inView:view];
	if (touches.count == 0) {
		touches = [event touchesMatchingPhase:NSTouchPhaseAny inView:nil];
	}
	for (NSTouch *touch in touches) {
		if ((touch.type != NSTouchTypeIndirect && touch.type != NSTouchTypeDirect) || _count >= BTRC_TOUCH_CAPACITY) { continue; }
		id<NSObject, NSCopying> key = touch.identity;
		NSNumber *number = [_identities objectForKey:key];
		if (number == nil) {
			number = [NSNumber numberWithLongLong:_next++];
			[_identities setObject:number forKey:key];
		}
		BTRCTouchRecord *record = &_records[_count++];
		record->identity = number.longLongValue;
		record->phase = btrcTouchPhase(touch.phase);
		record->direct = (touch.type == NSTouchTypeDirect);
		record->x = touch.normalizedPosition.x;
		record->y = 1.0 - touch.normalizedPosition.y;
		_width = touch.deviceSize.width;
		_height = touch.deviceSize.height;
		if (record->phase >= 3) { [_identities removeObjectForKey:key]; }
	}
	return _count;
}

- (double)timestamp { return _timestamp; }

- (long long)identityAt:(long)index { return index >= 0 && index < _count ? _records[index].identity : 0; }

- (long)phaseAt:(long)index { return index >= 0 && index < _count ? _records[index].phase : 4; }

- (bool)isDirectAt:(long)index { return index >= 0 && index < _count ? _records[index].direct : false; }

- (double)normalizedXAt:(long)index { return index >= 0 && index < _count ? _records[index].x : 0.0; }

- (double)normalizedYAt:(long)index { return index >= 0 && index < _count ? _records[index].y : 0.0; }

- (double)surfaceWidth { return _width; }

- (double)surfaceHeight { return _height; }

- (void)forget {
	[_identities removeAllObjects];
	_count = 0;
}
@end
