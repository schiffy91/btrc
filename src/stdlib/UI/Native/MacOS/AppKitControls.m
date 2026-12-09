#import "AppKitControls.h"
#import "AppKit.h"
#import <objc/runtime.h>
#include <math.h>
#include <stdint.h>

/* ── Tinted NSProgressIndicator overlay ─────────────────────────────────── */

static const void *kBtrcSpinnerViewKey = &kBtrcSpinnerViewKey;
static const void *kBtrcSpinnerRunningKey = &kBtrcSpinnerRunningKey;

@class BtrcTintedSpinnerView;

@interface BtrcSpinnerTimerTarget : NSObject {
@public
	BtrcTintedSpinnerView *_view;
}
- (void)tick:(NSTimer *)timer;
@end

@interface BtrcTintedSpinnerView : NSView {
	NSColor *_color;
	BOOL _running;
	int _phase;
	NSTimer *_timer;
	BtrcSpinnerTimerTarget *_timerTarget;
}
- (void)setTintColor:(NSColor *)color;
- (void)setRunning:(BOOL)running;
- (void)advancePhase;
@end

@implementation BtrcSpinnerTimerTarget
- (void)tick:(NSTimer *)timer {
	(void)timer;
	if (_view != nil) { [_view advancePhase]; }
}
@end

@implementation BtrcTintedSpinnerView

- (instancetype)initWithFrame:(NSRect)frame {
	self = [super initWithFrame:frame];
	if (self != nil) {
		self.autoresizingMask = NSViewWidthSizable | NSViewHeightSizable;
		_color = [[NSColor labelColor] retain];
		_running = NO;
		_phase = 0;
		_timer = nil;
		_timerTarget = nil;
		self.hidden = YES;
	}
	return self;
}

- (void)stopTimer {
	if (_timerTarget != nil) { _timerTarget->_view = nil; }
	if (_timer != nil) {
		[_timer invalidate];
		[_timer release];
		_timer = nil;
	}
	if (_timerTarget != nil) {
		[_timerTarget release];
		_timerTarget = nil;
	}
}

- (void)startTimerIfNeeded {
	if (!_running || self.window == nil || _timer != nil) { return; }
	_timerTarget = [[BtrcSpinnerTimerTarget alloc] init];
	_timerTarget->_view = self;
	_timer = [[NSTimer timerWithTimeInterval:(1.0 / 12.0)
	                                  target:_timerTarget
	                                selector:@selector(tick:)
	                                userInfo:nil
	                                 repeats:YES] retain];
	[[NSRunLoop mainRunLoop] addTimer:_timer forMode:NSRunLoopCommonModes];
}

- (void)dealloc {
	[self stopTimer];
	[_color release];
	_color = nil;
	[super dealloc];
}

- (void)viewDidMoveToWindow {
	[super viewDidMoveToWindow];
	if (self.window == nil) { [self stopTimer]; }
	else { [self startTimerIfNeeded]; }
}

- (BOOL)isOpaque { return NO; }

- (NSView *)hitTest:(NSPoint)point {
	(void)point;
	return nil;
}

- (void)setTintColor:(NSColor *)color {
	if (color == nil) { return; }
	[color retain];
	[_color release];
	_color = color;
	[self setNeedsDisplay:YES];
}

- (void)setRunning:(BOOL)running {
	_running = running;
	self.hidden = !running;
	if (running) {
		[self startTimerIfNeeded];
		[self setNeedsDisplay:YES];
	} else {
		[self stopTimer];
	}
}

- (void)advancePhase {
	_phase = (_phase + 1) % 12;
	[self setNeedsDisplay:YES];
}

- (void)drawRect:(NSRect)dirtyRect {
	(void)dirtyRect;
	if (!_running || _color == nil) { return; }
	NSRect bounds = self.bounds;
	CGFloat side = fmin(bounds.size.width, bounds.size.height);
	if (side < 4.0) { return; }
	CGFloat cx = NSMidX(bounds);
	CGFloat cy = NSMidY(bounds);
	CGFloat outerR = side * 0.44;
	CGFloat innerR = side * 0.22;
	CGFloat strokeWidth = fmax(1.5, side * 0.095);
	const int spokes = 12;
	const double twoPi = 6.28318530717958647692;
	CGFloat baseAlpha = [_color alphaComponent];

	for (int i = 0; i < spokes; i++) {
		int age = (i - _phase + spokes) % spokes;
		double frac = 0.22 + 0.78 * ((double)(spokes - 1 - age) / (double)(spokes - 1));
		double angle = twoPi * ((double)i / (double)spokes);
		CGFloat cosA = (CGFloat)cos(angle);
		CGFloat sinA = (CGFloat)sin(angle);
		NSBezierPath *path = [NSBezierPath bezierPath];
		[path setLineWidth:strokeWidth];
		[path setLineCapStyle:NSLineCapStyleRound];
		[path moveToPoint:NSMakePoint(cx + innerR * cosA, cy + innerR * sinA)];
		[path lineToPoint:NSMakePoint(cx + outerR * cosA, cy + outerR * sinA)];
		[[_color colorWithAlphaComponent:baseAlpha * (CGFloat)frac] setStroke];
		[path stroke];
	}
}

@end

@implementation NSProgressIndicator (BtrcColor)

- (void)btrcSetIndicatorColorCustom:(BOOL)custom red:(double)red green:(double)green blue:(double)blue alpha:(double)alpha {
	NSNumber *runningNum = objc_getAssociatedObject(self, kBtrcSpinnerRunningKey);
	BOOL running = runningNum != nil ? [runningNum boolValue] : NO;
	BtrcTintedSpinnerView *overlay = objc_getAssociatedObject(self, kBtrcSpinnerViewKey);
	if (!custom) {
		if (overlay != nil) {
			[overlay setRunning:NO];
			[overlay removeFromSuperview];
			objc_setAssociatedObject(self, kBtrcSpinnerViewKey, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
		}
		if (running) { [self startAnimation:nil]; }
		else { [self stopAnimation:nil]; }
		[self setNeedsDisplay:YES];
		return;
	}
	[self stopAnimation:nil];
	NSColor *color = [NSColor colorWithSRGBRed:(CGFloat)red green:(CGFloat)green blue:(CGFloat)blue alpha:(CGFloat)alpha];
	if (overlay == nil) {
		overlay = [[BtrcTintedSpinnerView alloc] initWithFrame:self.bounds];
		[self addSubview:overlay];
		objc_setAssociatedObject(self, kBtrcSpinnerViewKey, overlay, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
		[overlay release];
	}
	overlay.frame = self.bounds;
	[overlay setTintColor:color];
	[overlay setRunning:running];
	[self setNeedsDisplay:YES];
}

- (void)btrcSyncIndicatorRunning:(BOOL)running {
	objc_setAssociatedObject(self, kBtrcSpinnerRunningKey, [NSNumber numberWithBool:running], OBJC_ASSOCIATION_RETAIN_NONATOMIC);
	BtrcTintedSpinnerView *overlay = objc_getAssociatedObject(self, kBtrcSpinnerViewKey);
	if (overlay != nil) {
		[self stopAnimation:nil];
		overlay.frame = self.bounds;
		[overlay setRunning:running];
	} else if (running) {
		[self startAnimation:nil];
	} else {
		[self stopAnimation:nil];
	}
}

@end

/* ── Borderless NSTextField helper ──────────────────────────────────────── */

static const void *kBtrcTextFieldBorderlessKey = &kBtrcTextFieldBorderlessKey;
static const void *kBtrcTextFieldSavedRingKey = &kBtrcTextFieldSavedRingKey;

@implementation NSTextField (BtrcBorderless)

- (void)btrcSetBorderless:(BOOL)borderless height:(double)height {
	NSNumber *priorBorderless = objc_getAssociatedObject(self, kBtrcTextFieldBorderlessKey);
	BOOL wasBorderless = priorBorderless != nil && [priorBorderless boolValue];
	if (borderless) {
		if (!wasBorderless) {
			objc_setAssociatedObject(
				self,
				kBtrcTextFieldSavedRingKey,
				[NSNumber numberWithUnsignedInteger:(NSUInteger)[self focusRingType]],
				OBJC_ASSOCIATION_RETAIN_NONATOMIC
			);
		}
		objc_setAssociatedObject(self, kBtrcTextFieldBorderlessKey, @YES, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
		[self setBordered:NO];
		[self setBezeled:NO];
		[self setDrawsBackground:NO];
		[self setFocusRingType:NSFocusRingTypeNone];
	} else {
		objc_setAssociatedObject(self, kBtrcTextFieldBorderlessKey, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
		[self setBordered:NO];
		[self setBezeled:YES];
		[self setDrawsBackground:YES];
		if (wasBorderless) {
			NSNumber *savedRing = objc_getAssociatedObject(self, kBtrcTextFieldSavedRingKey);
			if (savedRing != nil) {
				[self setFocusRingType:(NSFocusRingType)[savedRing unsignedIntegerValue]];
				objc_setAssociatedObject(self, kBtrcTextFieldSavedRingKey, nil, OBJC_ASSOCIATION_RETAIN_NONATOMIC);
			}
		}
		[self setBezelStyle:NSTextFieldRoundedBezel];
		if (height > 0.0) { [self btrcApplySingleBezelForHeight:height]; }
	}
	[self setNeedsDisplay:YES];
}

@end

/* ── Custom accent/track NSSliderCell ───────────────────────────────────── */

@interface BtrcAccentSliderCell : NSSliderCell {
	BOOL _hasAccent;
	NSColor *_accentColor;
	BOOL _hasTrack;
	NSColor *_trackColor;
}
@property (nonatomic, assign) BOOL hasAccent;
@property (nonatomic, retain) NSColor *accentColor;
@property (nonatomic, assign) BOOL hasTrack;
@property (nonatomic, retain) NSColor *trackColor;
@end

@implementation BtrcAccentSliderCell
@synthesize hasAccent = _hasAccent;
@synthesize accentColor = _accentColor;
@synthesize hasTrack = _hasTrack;
@synthesize trackColor = _trackColor;

- (void)dealloc {
	[_accentColor release];
	_accentColor = nil;
	[_trackColor release];
	_trackColor = nil;
	[super dealloc];
}

- (void)drawBarInside:(NSRect)rect flipped:(BOOL)flipped {
	if (!_hasAccent && !_hasTrack) {
		[super drawBarInside:rect flipped:flipped];
		return;
	}
	CGFloat barHeight = 4.0;
	CGFloat barY = NSMidY(rect) - barHeight * 0.5;
	NSRect trackRect = NSMakeRect(rect.origin.x, barY, rect.size.width, barHeight);
	CGFloat radius = barHeight * 0.5;
	CGFloat dim = self.isEnabled ? 1.0 : 0.45;

	NSColor *inactive = _hasTrack && _trackColor != nil
		? _trackColor
		: [NSColor colorWithSRGBRed:0.5 green:0.5 blue:0.5 alpha:0.35];
	[[inactive colorWithAlphaComponent:[inactive alphaComponent] * dim] setFill];
	[[NSBezierPath bezierPathWithRoundedRect:trackRect xRadius:radius yRadius:radius] fill];

	double span = self.maxValue - self.minValue;
	double fraction = span > 0.0 ? (self.doubleValue - self.minValue) / span : 0.0;
	if (fraction < 0.0) { fraction = 0.0; }
	if (fraction > 1.0) { fraction = 1.0; }

	NSRect knob = [self knobRectFlipped:flipped];
	CGFloat fillWidth = (knob.origin.x + knob.size.width * 0.5) - trackRect.origin.x;
	if (fillWidth < 0.0) { fillWidth = 0.0; }
	if (fillWidth > trackRect.size.width) { fillWidth = trackRect.size.width; }

	if (fillWidth > 0.5) {
		NSColor *active = _hasAccent && _accentColor != nil
			? _accentColor
			: [NSColor controlAccentColor];
		[[active colorWithAlphaComponent:[active alphaComponent] * dim] setFill];
		NSRect activeRect = NSMakeRect(trackRect.origin.x, barY, fillWidth, barHeight);
		[[NSBezierPath bezierPathWithRoundedRect:activeRect xRadius:radius yRadius:radius] fill];
	}
}

@end

static BtrcAccentSliderCell *btrcEnsureAccentCell(NSSlider *slider) {
	NSCell *existing = [slider cell];
	if ([existing isKindOfClass:[BtrcAccentSliderCell class]]) {
		return (BtrcAccentSliderCell *)existing;
	}
	NSSliderCell *old = [existing isKindOfClass:[NSSliderCell class]] ? (NSSliderCell *)existing : nil;
	BtrcAccentSliderCell *fresh = [[BtrcAccentSliderCell alloc] init];
	if (old != nil) {
		fresh.sliderType = old.sliderType;
		fresh.controlSize = old.controlSize;
		fresh.minValue = old.minValue;
		fresh.maxValue = old.maxValue;
		fresh.numberOfTickMarks = old.numberOfTickMarks;
		fresh.tickMarkPosition = old.tickMarkPosition;
		fresh.allowsTickMarkValuesOnly = old.allowsTickMarkValuesOnly;
		fresh.continuous = old.isContinuous;
		fresh.enabled = old.isEnabled;
		fresh.doubleValue = old.doubleValue;
	}
	[slider setCell:fresh];
	[fresh release];
	return (BtrcAccentSliderCell *)[slider cell];
}

@implementation NSSlider (BtrcColors)

- (void)btrcSetAccentColorCustom:(BOOL)custom red:(double)red green:(double)green blue:(double)blue alpha:(double)alpha {
	BtrcAccentSliderCell *cell = btrcEnsureAccentCell(self);
	cell.hasAccent = custom;
	cell.accentColor = custom
		? [NSColor colorWithSRGBRed:(CGFloat)red green:(CGFloat)green blue:(CGFloat)blue alpha:(CGFloat)alpha]
		: nil;
	[self setNeedsDisplay:YES];
}

- (void)btrcSetTrackColorCustom:(BOOL)custom red:(double)red green:(double)green blue:(double)blue alpha:(double)alpha {
	BtrcAccentSliderCell *cell = btrcEnsureAccentCell(self);
	cell.hasTrack = custom;
	cell.trackColor = custom
		? [NSColor colorWithSRGBRed:(CGFloat)red green:(CGFloat)green blue:(CGFloat)blue alpha:(CGFloat)alpha]
		: nil;
	[self setNeedsDisplay:YES];
}

- (void)btrcReplaceStaleCell {
	NSCell *existing = [self cell];
	if (![existing isKindOfClass:[NSSliderCell class]]) { return; }
	NSSliderCell *old = (NSSliderCell *)existing;
	BOOL hasAccent = NO;
	NSColor *accent = nil;
	BOOL hasTrack = NO;
	NSColor *track = nil;
	if ([old isKindOfClass:[BtrcAccentSliderCell class]]) {
		BtrcAccentSliderCell *custom = (BtrcAccentSliderCell *)old;
		hasAccent = custom.hasAccent;
		accent = [custom.accentColor retain];
		hasTrack = custom.hasTrack;
		track = [custom.trackColor retain];
	}
	NSSliderCell *fresh = (hasAccent || hasTrack) ? [[BtrcAccentSliderCell alloc] init] : [[NSSliderCell alloc] init];
	fresh.sliderType = old.sliderType;
	fresh.controlSize = old.controlSize;
	fresh.minValue = old.minValue;
	fresh.maxValue = old.maxValue;
	fresh.numberOfTickMarks = old.numberOfTickMarks;
	fresh.tickMarkPosition = old.tickMarkPosition;
	fresh.allowsTickMarkValuesOnly = old.allowsTickMarkValuesOnly;
	fresh.continuous = old.isContinuous;
	fresh.enabled = old.isEnabled;
	fresh.doubleValue = old.doubleValue;
	if ([fresh isKindOfClass:[BtrcAccentSliderCell class]]) {
		BtrcAccentSliderCell *customFresh = (BtrcAccentSliderCell *)fresh;
		customFresh.hasAccent = hasAccent;
		customFresh.accentColor = accent;
		customFresh.hasTrack = hasTrack;
		customFresh.trackColor = track;
	}
	[accent release];
	[track release];
	[self setCell:fresh];
	[fresh release];
	[self setNeedsDisplay:YES];
}

@end

@implementation NSButton (BtrcIdentity)

- (long long)btrcObjectIdentity {
	return (long long)(intptr_t)self;
}

@end

@implementation NSPopUpButton (BtrcSizing)

- (double)btrcIntrinsicHeight {
	NSCell *cell = [self cell];
	if (cell != nil) {
		NSSize size = [cell cellSize];
		if (isfinite(size.height) && size.height > 0.0) {
			return (double)size.height;
		}
	}
	return [self controlSize] == NSControlSizeLarge ? 28.0 : 24.0;
}

@end
