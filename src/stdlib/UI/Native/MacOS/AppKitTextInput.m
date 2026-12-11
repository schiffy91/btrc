#import "AppKitTextInput.h"
#import <objc/message.h>

/* Compiled without ARC, like the other first-party Objective-C sources. */

@implementation BtrcTextInputView {
	NSView *_host; /* not retained: the host owns this subview */
	NSMutableArray *_events;
	NSMutableAttributedString *_marked;
	NSRange _markedSelection;
	NSRect _caret;
	NSInteger _takenKind;
	NSString *_takenText;
	NSInteger _takenStart;
	NSInteger _takenLength;
}

+ (instancetype)new {
	return [[self alloc] initWithFrame:NSZeroRect];
}

- (instancetype)initWithFrame:(NSRect)frame {
	self = [super initWithFrame:frame];
	if (self == nil) return nil;
	_events = [[NSMutableArray alloc] init];
	_marked = [[NSMutableAttributedString alloc] init];
	_markedSelection = NSMakeRange(0, 0);
	_takenText = [@"" retain];
	return self;
}

- (void)dealloc {
	[_events release];
	[_marked release];
	[_takenText release];
	[super dealloc];
}

- (BOOL)isFlipped { return YES; }
- (BOOL)acceptsFirstResponder { return YES; }
- (NSView *)hitTest:(NSPoint)point { (void)point; return nil; }

- (void)attachToView:(NSView *)host {
	_host = host;
	[self setFrame:[host bounds]];
	[self setAutoresizingMask:NSViewWidthSizable | NSViewHeightSizable];
	[host addSubview:self];
}

- (void)detach {
	[self deactivate];
	[self removeFromSuperview];
	_host = nil;
}

- (BOOL)activate {
	NSWindow *window = [self window];
	if (window == nil) return NO;
	return [window makeFirstResponder:self];
}

- (void)deactivate {
	NSWindow *window = [self window];
	if (window != nil && [window firstResponder] == self) [window makeFirstResponder:_host];
	[[self inputContext] discardMarkedText];
	[_marked setAttributedString:[[[NSAttributedString alloc] initWithString:@""] autorelease]];
}

- (BOOL)isActive {
	return [self window] != nil && [[self window] firstResponder] == self;
}

- (void)setCaretX:(double)x y:(double)y width:(double)width height:(double)height {
	_caret = NSMakeRect(x, y, width, height);
	[[self inputContext] invalidateCharacterCoordinates];
}

- (void)report:(NSInteger)kind text:(NSString *)text start:(NSInteger)start length:(NSInteger)length {
	id target = self.target;
	SEL action = self.action;
	if (target == nil || action == NULL) return;
	[_events addObject:[NSArray arrayWithObjects:[NSNumber numberWithInteger:kind], text, [NSNumber numberWithInteger:start], [NSNumber numberWithInteger:length], nil]];
	((void (*)(id, SEL, id))objc_msgSend)(target, action, self);
}

- (BOOL)takeEvent {
	if ([_events count] == 0) return NO;
	NSArray *event = [_events objectAtIndex:0];
	_takenKind = [[event objectAtIndex:0] integerValue];
	[_takenText release];
	_takenText = [[event objectAtIndex:1] retain];
	_takenStart = [[event objectAtIndex:2] integerValue];
	_takenLength = [[event objectAtIndex:3] integerValue];
	[_events removeObjectAtIndex:0];
	return YES;
}

- (NSInteger)eventKind { return _takenKind; }
- (NSString *)eventText { return _takenText; }
- (NSInteger)eventSelectionStart { return _takenStart; }
- (NSInteger)eventSelectionLength { return _takenLength; }

static NSString *btrcTextInputPlain(id string) {
	if ([string isKindOfClass:[NSAttributedString class]]) return [(NSAttributedString *)string string];
	if ([string isKindOfClass:[NSString class]]) return string;
	return @"";
}

- (void)keyDown:(NSEvent *)event {
	[self interpretKeyEvents:[NSArray arrayWithObject:event]];
}

/* NSTextInputClient. The drawn text's contents stay with the program, so
 * only the composition is known here. */
- (void)insertText:(id)string replacementRange:(NSRange)replacementRange {
	(void)replacementRange;
	[_marked setAttributedString:[[[NSAttributedString alloc] initWithString:@""] autorelease]];
	[self report:BtrcTextInputInsert text:btrcTextInputPlain(string) start:0 length:0];
}

/* UTF-8 bytes before `units` UTF-16 units of `text`: what the client is given. */
static NSInteger btrcTextInputBytes(NSString *text, NSUInteger units) {
	units = MIN(units, [text length]);
	return (NSInteger)[[text substringToIndex:[text rangeOfComposedCharacterSequencesForRange:NSMakeRange(0, units)].length] lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
}

/* UTF-16 units of `text` in its first `bytes` UTF-8 bytes. */
static NSUInteger btrcTextInputUnits(NSString *text, NSInteger bytes) {
	NSUInteger unit = 0;
	NSInteger counted = 0;
	while (unit < [text length] && counted < bytes) {
		NSRange glyph = [text rangeOfComposedCharacterSequenceAtIndex:unit];
		counted += (NSInteger)[[text substringWithRange:glyph] lengthOfBytesUsingEncoding:NSUTF8StringEncoding];
		unit = NSMaxRange(glyph);
	}
	return unit;
}

- (void)setMarkedText:(id)string selectedRange:(NSRange)selectedRange replacementRange:(NSRange)replacementRange {
	(void)replacementRange;
	NSString *plain = btrcTextInputPlain(string);
	[_marked setAttributedString:[[[NSAttributedString alloc] initWithString:plain] autorelease]];
	_markedSelection = selectedRange;
	NSInteger start = btrcTextInputBytes(plain, selectedRange.location);
	NSInteger end = btrcTextInputBytes(plain, selectedRange.location + selectedRange.length);
	[self report:BtrcTextInputMarked text:plain start:start length:end - start];
}

- (void)unmarkText {
	NSString *plain = [[[_marked string] copy] autorelease];
	[_marked setAttributedString:[[[NSAttributedString alloc] initWithString:@""] autorelease]];
	if ([plain length] > 0) [self report:BtrcTextInputInsert text:plain start:0 length:0];
}

- (NSRange)selectedRange { return [_marked length] > 0 ? _markedSelection : NSMakeRange(0, 0); }
- (NSRange)markedRange { return [_marked length] > 0 ? NSMakeRange(0, [_marked length]) : NSMakeRange(NSNotFound, 0); }
- (BOOL)hasMarkedText { return [_marked length] > 0; }

- (nullable NSAttributedString *)attributedSubstringForProposedRange:(NSRange)range actualRange:(nullable NSRangePointer)actualRange {
	if (NSMaxRange(range) > [_marked length]) return nil;
	if (actualRange != NULL) *actualRange = range;
	return [_marked attributedSubstringFromRange:range];
}

- (NSArray<NSAttributedStringKey> *)validAttributesForMarkedText { return [NSArray array]; }

- (NSRect)firstRectForCharacterRange:(NSRange)range actualRange:(nullable NSRangePointer)actualRange {
	if (actualRange != NULL) *actualRange = range;
	if (_host == nil || [self window] == nil) return NSZeroRect;
	NSRect rect = _caret;
	if (![_host isFlipped]) rect.origin.y = NSHeight([_host bounds]) - rect.origin.y - rect.size.height;
	return [[self window] convertRectToScreen:[_host convertRect:rect toView:nil]];
}

- (NSUInteger)characterIndexForPoint:(NSPoint)point { (void)point; return NSNotFound; }

- (void)doCommandBySelector:(SEL)selector {
	[self report:BtrcTextInputCommand text:NSStringFromSelector(selector) start:0 length:0];
}

- (void)sendInsert:(NSString *)text { [self insertText:text replacementRange:NSMakeRange(NSNotFound, 0)]; }
- (void)sendMarked:(NSString *)text selectionStart:(NSInteger)start length:(NSInteger)length {
	NSUInteger from = btrcTextInputUnits(text, start);
	NSUInteger to = btrcTextInputUnits(text, start + length);
	[self setMarkedText:text selectedRange:NSMakeRange(from, to - from) replacementRange:NSMakeRange(NSNotFound, 0)];
}
- (void)sendUnmark { [self unmarkText]; }
- (void)sendCommand:(NSString *)selector { [self doCommandBySelector:NSSelectorFromString(selector)]; }

- (void)sendKeyCharacters:(NSString *)characters keyCode:(NSInteger)keyCode {
	NSWindow *window = [self window];
	NSEvent *event = [NSEvent keyEventWithType:NSEventTypeKeyDown location:NSZeroPoint modifierFlags:0 timestamp:[[NSProcessInfo processInfo] systemUptime] windowNumber:[window windowNumber] context:nil characters:characters charactersIgnoringModifiers:characters isARepeat:NO keyCode:(unsigned short)keyCode];
	if (event != nil) [self keyDown:event];
}

- (double)caretScreenX { return NSMinX([self firstRectForCharacterRange:NSMakeRange(0, 0) actualRange:NULL]); }
- (double)caretScreenY { return NSMinY([self firstRectForCharacterRange:NSMakeRange(0, 0) actualRange:NULL]); }
- (double)caretScreenHeight { return NSHeight([self firstRectForCharacterRange:NSMakeRange(0, 0) actualRange:NULL]); }
@end
