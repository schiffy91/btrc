/* Drawn views on iOS: their elements as UIAccessibilityElements of the
 * window's content view, and their text input through a UITextInput view
 * kept at the drawn caret.
 *
 * After each commit (ShimAccessibility.h) the content view's
 * accessibilityElements are rebuilt on the main thread; an element that
 * stays keeps its object, so VoiceOver's cursor stays on it. An element
 * with children is a semantic group whose accessibilityElements are its
 * children. What VoiceOver asks of an element (activate, increment,
 * decrement, escape, focus) goes onto the queue as ACCESSIBILITY_ACTION.
 *
 * While a drawn field takes text, the input view is first responder: the
 * keyboard's text arrives as insertText:, the composition as
 * setMarkedText:selectedRange: and Delete as deleteBackward, which the view
 * queues as TEXT_INPUT, TEXT_EDITING and TEXT_COMMAND. The input view's
 * document is only the composition: the drawn field owns its text. */
#include "UIKitShimPrivate.h"
#include "../Shim/ShimAccessibility.h"

@interface BtrcUIKitDrawnElement : UIAccessibilityElement {
@public
	BtrcUIKitWindow* owner;
	unsigned int view;
	long long key;
	int role;
	unsigned int state;
	BOOL appFocused;
	/* The element's frame in the content view's points. */
	CGRect local;
}
@end

static void btrcUIKitDrawnRequest(BtrcUIKitDrawnElement* element, int action) {
	BtrcShimWindow* window = (BtrcShimWindow*)(void*)element->owner;
	if (element->owner != nil) { btrcShimAccessibilityRequest(window, element->view, element->key, action); }
}

@implementation BtrcUIKitDrawnElement
/* Children of a group have an element, not a view, as their container, so
 * the frame is converted from the content view here rather than through
 * accessibilityFrameInContainerSpace. */
- (CGRect)accessibilityFrame {
	if (owner == nil || owner->content == nil) { return CGRectZero; }
	return UIAccessibilityConvertFrameToScreenCoordinates(local, owner->content);
}

- (void)accessibilityElementDidBecomeFocused { btrcUIKitDrawnRequest(self, BTRC_SHIM_ACCESSIBLE_ACTION_FOCUS); }

- (BOOL)accessibilityActivate {
	BtrcShimAccessible node = {.role = role, .state = state};
	if (!btrcShimAccessibleTakes(&node, BTRC_SHIM_ACCESSIBLE_ACTION_PRESS)) { return NO; }
	btrcUIKitDrawnRequest(self, BTRC_SHIM_ACCESSIBLE_ACTION_PRESS);
	return YES;
}

- (void)accessibilityIncrement { btrcUIKitDrawnRequest(self, BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT); }

- (void)accessibilityDecrement { btrcUIKitDrawnRequest(self, BTRC_SHIM_ACCESSIBLE_ACTION_DECREMENT); }

- (BOOL)accessibilityPerformEscape {
	BtrcShimAccessible node = {.role = role, .state = state};
	if (!btrcShimAccessibleTakes(&node, BTRC_SHIM_ACCESSIBLE_ACTION_CANCEL)) { return NO; }
	btrcUIKitDrawnRequest(self, BTRC_SHIM_ACCESSIBLE_ACTION_CANCEL);
	return YES;
}
@end

/* The window's elements, in publish order, keyed "view:key". */
static NSMutableDictionary<NSValue*, NSMutableDictionary<NSString*, BtrcUIKitDrawnElement*>*>* btrcUIKitDrawnSets;
static NSMutableDictionary<NSValue*, NSArray<BtrcUIKitDrawnElement*>*>* btrcUIKitDrawnOrder;

static NSValue* btrcUIKitDrawnKey(BtrcUIKitWindow* window) { return [NSValue valueWithPointer:window]; }

static UIAccessibilityTraits btrcUIKitDrawnTraits(const BtrcShimAccessible* node) {
	UIAccessibilityTraits traits = UIAccessibilityTraitNone;
	switch (node->role) {
	case BTRC_SHIM_ACCESSIBLE_BUTTON:
	case BTRC_SHIM_ACCESSIBLE_RADIO:
	case BTRC_SHIM_ACCESSIBLE_LIST_ITEM:
	case BTRC_SHIM_ACCESSIBLE_TAB:
	case BTRC_SHIM_ACCESSIBLE_MENU_ITEM: traits |= UIAccessibilityTraitButton; break;
	case BTRC_SHIM_ACCESSIBLE_CHECKBOX:
	case BTRC_SHIM_ACCESSIBLE_SWITCH:
		traits |= UIAccessibilityTraitButton;
		if (@available(iOS 17.0, *)) { traits |= UIAccessibilityTraitToggleButton; }
		break;
	case BTRC_SHIM_ACCESSIBLE_SLIDER: traits |= UIAccessibilityTraitAdjustable; break;
	case BTRC_SHIM_ACCESSIBLE_TEXT: traits |= UIAccessibilityTraitStaticText; break;
	case BTRC_SHIM_ACCESSIBLE_LINK: traits |= UIAccessibilityTraitLink; break;
	case BTRC_SHIM_ACCESSIBLE_IMAGE: traits |= UIAccessibilityTraitImage; break;
	case BTRC_SHIM_ACCESSIBLE_HEADING: traits |= UIAccessibilityTraitHeader; break;
	case BTRC_SHIM_ACCESSIBLE_TAB_LIST: traits |= UIAccessibilityTraitTabBar; break;
	case BTRC_SHIM_ACCESSIBLE_PROGRESS: traits |= UIAccessibilityTraitUpdatesFrequently | UIAccessibilityTraitStaticText; break;
	default: break;
	}
	if (node->state & BTRC_SHIM_ACCESSIBLE_DISABLED) { traits |= UIAccessibilityTraitNotEnabled; }
	if (node->state & (BTRC_SHIM_ACCESSIBLE_SELECTED | BTRC_SHIM_ACCESSIBLE_CHECKED)) { traits |= UIAccessibilityTraitSelected; }
	return traits;
}

static NSString* btrcUIKitDrawnValue(const BtrcShimAccessible* node) {
	if (node->role == BTRC_SHIM_ACCESSIBLE_SLIDER || node->role == BTRC_SHIM_ACCESSIBLE_PROGRESS) {
		if (node->value[0] != '\0') { return btrcUIKitString(node->value); }
		return [[NSString alloc] initWithFormat:@"%g", node->current];
	}
	if (node->role == BTRC_SHIM_ACCESSIBLE_CHECKBOX || node->role == BTRC_SHIM_ACCESSIBLE_SWITCH) {
		return [[NSString alloc] initWithString:(node->state & BTRC_SHIM_ACCESSIBLE_MIXED) ? @"2" : (node->state & BTRC_SHIM_ACCESSIBLE_CHECKED) ? @"1" : @"0"];
	}
	return btrcUIKitString(node->value);
}

/* Main thread. */
static void btrcUIKitDrawnRebuild(BtrcUIKitWindow* window) {
	if (btrcUIKitDrawnSets == nil) {
		btrcUIKitDrawnSets = [[NSMutableDictionary alloc] init];
		btrcUIKitDrawnOrder = [[NSMutableDictionary alloc] init];
	}
	BtrcShimWindow* handle = (BtrcShimWindow*)(void*)window;
	NSValue* windowKey = btrcUIKitDrawnKey(window);
	NSMutableDictionary<NSString*, BtrcUIKitDrawnElement*>* before = btrcUIKitDrawnSets[windowKey];
	NSMutableDictionary<NSString*, BtrcUIKitDrawnElement*>* now = [[NSMutableDictionary alloc] init];
	NSMutableArray<BtrcUIKitDrawnElement*>* order = [[NSMutableArray alloc] init];
	NSMutableArray* tops = [[NSMutableArray alloc] init];
	NSMutableDictionary<NSString*, NSMutableArray*>* children = [[NSMutableDictionary alloc] init];
	BOOL structure = before == nil || before.count == 0;
	BtrcUIKitDrawnElement* focused = nil;
	for (BtrcShimAccessibleView* view = btrcShimAccessibleViews(handle); view != NULL; view = view->next) {
		if (view->window != handle) { continue; }
		for (int index = 0; index < view->count; index++) {
			const BtrcShimAccessible* node = &view->nodes[index];
			NSString* name = [[NSString alloc] initWithFormat:@"%u:%lld", view->view, node->key];
			BtrcUIKitDrawnElement* element = [before[name] retain];
			if (element == nil) {
				element = [[BtrcUIKitDrawnElement alloc] initWithAccessibilityContainer:window->content];
				structure = YES;
			}
			element->owner = window;
			element->view = view->view;
			element->key = node->key;
			element->role = node->role;
			element->state = node->state;
			BOOL wasFocused = element->appFocused;
			element->appFocused = (node->state & BTRC_SHIM_ACCESSIBLE_FOCUSED) != 0;
			if (element->appFocused && !wasFocused) { focused = element; }
			NSString* label = btrcUIKitString(node->label);
			NSString* value = btrcUIKitDrawnValue(node);
			NSString* hint = btrcUIKitString(node->hint);
			element.accessibilityLabel = label;
			element.accessibilityValue = value.length > 0 ? value : nil;
			element.accessibilityHint = hint.length > 0 ? hint : nil;
			element.accessibilityTraits = btrcUIKitDrawnTraits(node);
			element.accessibilityIdentifier = name;
			element->local = CGRectMake(node->x, node->y, node->width, node->height);
			element.accessibilityViewIsModal = node->role == BTRC_SHIM_ACCESSIBLE_DIALOG;
			[label release];
			[value release];
			[hint release];
			now[name] = element;
			[order addObject:element];
			NSString* parent = [[NSString alloc] initWithFormat:@"%u:%lld", view->view, node->parent];
			if (node->parent >= 0 && btrcShimAccessibleNode(view, node->parent) != NULL) {
				NSMutableArray* list = children[parent];
				if (list == nil) {
					list = [[NSMutableArray alloc] init];
					children[parent] = list;
					[list release];
				}
				[list addObject:element];
			} else {
				[tops addObject:element];
			}
			[parent release];
			[name release];
			[element release];
		}
	}
	/* An element with children is a group of them: VoiceOver moves into it. */
	for (BtrcUIKitDrawnElement* element in order) {
		NSArray* inside = children[element.accessibilityIdentifier];
		if (inside.count > 0) {
			element.isAccessibilityElement = NO;
			element.accessibilityContainerType = UIAccessibilityContainerTypeSemanticGroup;
			element.accessibilityElements = inside;
			for (BtrcUIKitDrawnElement* child in inside) { child.accessibilityContainer = element; }
		} else {
			element.isAccessibilityElement = YES;
			element.accessibilityElements = nil;
		}
	}
	for (BtrcUIKitDrawnElement* element in tops) { element.accessibilityContainer = window->content; }
	if (before.count != now.count) { structure = YES; }
	btrcUIKitDrawnSets[windowKey] = now;
	btrcUIKitDrawnOrder[windowKey] = order;
	window->content.accessibilityElements = tops.count > 0 ? tops : nil;
	[now release];
	[order release];
	[tops release];
	[children release];
	if (structure) { UIAccessibilityPostNotification(UIAccessibilityScreenChangedNotification, nil); }
	UIAccessibilityPostNotification(UIAccessibilityLayoutChangedNotification, focused);
}

void btrcShimAccessibilityPublished(BtrcShimWindow* handle, BtrcShimAccessibleView* view, bool removed) {
	(void)view;
	(void)removed;
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{ btrcUIKitDrawnRebuild(window); });
}

/* Called while the window is destroyed, on the main thread. */
void btrcUIKitDrawnForget(BtrcUIKitWindow* window) {
	NSValue* windowKey = btrcUIKitDrawnKey(window);
	for (BtrcUIKitDrawnElement* element in btrcUIKitDrawnOrder[windowKey]) { element->owner = nil; }
	[btrcUIKitDrawnSets removeObjectForKey:windowKey];
	[btrcUIKitDrawnOrder removeObjectForKey:windowKey];
	window->content.accessibilityElements = nil;
}

void btrcShimAccessibilitySpeak(BtrcShimWindow* handle, const char* text, bool assertive) {
	(void)handle;
	NSString* spoken = btrcUIKitString(text);
	btrcUIKitOnMain(^{
		NSAttributedString* announcement = [[NSAttributedString alloc] initWithString:spoken attributes:@{UIAccessibilitySpeechAttributeQueueAnnouncement : @(!assertive)}];
		UIAccessibilityPostNotification(UIAccessibilityAnnouncementNotification, announcement);
		[announcement release];
	});
	[spoken release];
}

bool btrcShimAccessibilityPushAction(BtrcShimWindow* window, unsigned int view, long long key, int action) {
	unsigned long long bits = (unsigned long long)key;
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = BTRC_SHIM_EVENT_ACCESSIBILITY_ACTION;
	event.window = btrcShimWindowId(window);
	event.control = view;
	event.data1 = (int)(unsigned int)(bits & 0xffffffffu);
	event.data2 = (int)(unsigned int)(bits >> 32);
	event.button = (unsigned int)action;
	return btrcUIKitPush(&event, NULL);
}

const char* btrcShimAccessibilityPlatformName(void) { return "UIAccessibility"; }

int btrcShimAccessibilityPlatformCount(BtrcShimWindow* window, BtrcShimAccessibleView* view) {
	(void)window;
	return view->count;
}

/* The element for `index` of `view`, main thread. */
static BtrcUIKitDrawnElement* btrcUIKitDrawnAt(BtrcUIKitWindow* window, BtrcShimAccessibleView* view, int index) {
	if (index < 0 || index >= view->count) { return nil; }
	NSString* name = [[NSString alloc] initWithFormat:@"%u:%lld", view->view, view->nodes[index].key];
	BtrcUIKitDrawnElement* element = btrcUIKitDrawnSets[btrcUIKitDrawnKey(window)][name];
	[name release];
	return element;
}

static const char* btrcUIKitDrawnRole(id element) {
	UIAccessibilityTraits traits = [element accessibilityTraits];
	if (![element isAccessibilityElement] && [element accessibilityContainerType] == UIAccessibilityContainerTypeSemanticGroup) { return "group"; }
	if (traits & UIAccessibilityTraitAdjustable) { return "adjustable"; }
	if (traits & UIAccessibilityTraitButton) { return "button"; }
	if (traits & UIAccessibilityTraitLink) { return "link"; }
	if (traits & UIAccessibilityTraitImage) { return "image"; }
	if (traits & UIAccessibilityTraitHeader) { return "header"; }
	if (traits & UIAccessibilityTraitTabBar) { return "tabBar"; }
	if (traits & UIAccessibilityTraitStaticText) { return "staticText"; }
	return "element";
}

/* A frame VoiceOver sees, back in the content view's points. UIKit has no
 * inverse of UIAccessibilityConvertFrameToScreenCoordinates, and the view
 * and window conversions disagree with it by the scene's offset, so this
 * subtracts where that function puts the content view's origin. */
static CGRect btrcUIKitDrawnLocal(UIView* content, CGRect screen) {
	CGPoint origin = UIAccessibilityConvertFrameToScreenCoordinates(CGRectZero, content).origin;
	return CGRectOffset(screen, -origin.x, -origin.y);
}

/* Reads the element through the UIAccessibility protocol: traits, label,
 * value, its container chain and accessibilityFrame, converted to the
 * screen from the frame in the content view. */
bool btrcShimAccessibilityPlatformRead(BtrcShimWindow* handle, BtrcShimAccessibleView* view, int index, BtrcShimExposed* out) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block bool read = false;
	btrcUIKitOnMain(^{
		BtrcUIKitDrawnElement* element = btrcUIKitDrawnAt(window, view, index);
		if (element == nil) { return; }
		btrcShimAccessibleCopy(out->role, sizeof out->role, btrcUIKitDrawnRole(element));
		btrcShimAccessibleCopy(out->label, sizeof out->label, element.accessibilityLabel.UTF8String);
		btrcShimAccessibleCopy(out->value, sizeof out->value, element.accessibilityValue == nil ? "" : element.accessibilityValue.UTF8String);
		int depth = 0;
		for (id up = element.accessibilityContainer; up != nil && up != window->content && [up isKindOfClass:[UIAccessibilityElement class]]; up = [up accessibilityContainer]) { depth++; }
		out->depth = depth;
		out->enabled = (element.accessibilityTraits & UIAccessibilityTraitNotEnabled) == 0;
		out->focused = element->appFocused;
		CGRect local = btrcUIKitDrawnLocal(window->content, element.accessibilityFrame);
		out->x = local.origin.x;
		out->y = local.origin.y;
		out->width = local.size.width;
		out->height = local.size.height;
		read = true;
	});
	return read;
}

/* Acts through the protocol, as VoiceOver does. */
bool btrcShimAccessibilityPlatformPerform(BtrcShimWindow* handle, BtrcShimAccessibleView* view, int index, int action) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	if (index < 0 || index >= view->count || !btrcShimAccessibleTakes(&view->nodes[index], action)) { return false; }
	__block bool done = false;
	btrcUIKitOnMain(^{
		BtrcUIKitDrawnElement* element = btrcUIKitDrawnAt(window, view, index);
		if (element == nil) { return; }
		switch (action) {
		case BTRC_SHIM_ACCESSIBLE_ACTION_PRESS: done = [element accessibilityActivate]; break;
		case BTRC_SHIM_ACCESSIBLE_ACTION_INCREMENT: [element accessibilityIncrement]; done = true; break;
		case BTRC_SHIM_ACCESSIBLE_ACTION_DECREMENT: [element accessibilityDecrement]; done = true; break;
		case BTRC_SHIM_ACCESSIBLE_ACTION_FOCUS: [element accessibilityElementDidBecomeFocused]; done = true; break;
		case BTRC_SHIM_ACCESSIBLE_ACTION_CANCEL: done = [element accessibilityPerformEscape]; break;
		default: break;
		}
	});
	return done;
}

/* Hit testing over the frames UIKit reports, innermost first. */
long long btrcShimAccessibilityPlatformKeyAt(BtrcShimWindow* handle, BtrcShimAccessibleView* view, double x, double y) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block long long key = -1;
	btrcUIKitOnMain(^{
		CGPoint point = CGPointMake(x, y);
		int bestDepth = -1;
		for (int index = 0; index < view->count; index++) {
			BtrcUIKitDrawnElement* element = btrcUIKitDrawnAt(window, view, index);
			if (element == nil || !CGRectContainsPoint(btrcUIKitDrawnLocal(window->content, element.accessibilityFrame), point)) { continue; }
			if (view->nodes[index].depth >= bestDepth) {
				bestDepth = view->nodes[index].depth;
				key = element->key;
			}
		}
	});
	return key;
}

/* Text input. */

@interface BtrcUIKitTextPosition : UITextPosition {
@public
	NSInteger offset;
}
@end

@implementation BtrcUIKitTextPosition
+ (instancetype)at:(NSInteger)offset {
	BtrcUIKitTextPosition* position = [[[BtrcUIKitTextPosition alloc] init] autorelease];
	position->offset = offset;
	return position;
}
@end

@interface BtrcUIKitTextRange : UITextRange {
@public
	NSInteger from;
	NSInteger to;
}
@end

@implementation BtrcUIKitTextRange
+ (instancetype)from:(NSInteger)from to:(NSInteger)to {
	BtrcUIKitTextRange* range = [[[BtrcUIKitTextRange alloc] init] autorelease];
	range->from = MIN(from, to);
	range->to = MAX(from, to);
	return range;
}
- (UITextPosition*)start { return [BtrcUIKitTextPosition at:from]; }
- (UITextPosition*)end { return [BtrcUIKitTextPosition at:to]; }
- (BOOL)isEmpty { return from == to; }
@end

/* The first responder while a drawn field takes text. Its document is the
 * composition; committed text leaves at once. */
@interface BtrcUIKitTextInputView : UIView <UITextInput> {
@public
	BtrcUIKitWindow* owner;
	NSMutableString* marked;
	NSRange selection;
	UITextInputStringTokenizer* tokenizer;
}
@property (nonatomic, assign) id<UITextInputDelegate> inputDelegate;
@property (nonatomic, copy) NSDictionary<NSAttributedStringKey, id>* markedTextStyle;
@end

static void btrcUIKitTextPush(BtrcUIKitWindow* window, unsigned int type, NSString* text, int data1, int data2) {
	BtrcShimEvent event;
	memset(&event, 0, sizeof event);
	event.type = type;
	event.window = window->identifier;
	event.data1 = data1;
	event.data2 = data2;
	btrcUIKitPush(&event, text.UTF8String);
}

/* Characters (code points) in the first `units` UTF-16 units: the shim's
 * TEXT_EDITING offsets. */
static int btrcUIKitCharacters(NSString* text, NSUInteger units) {
	units = MIN(units, text.length);
	return (int)([[text substringToIndex:units] lengthOfBytesUsingEncoding:NSUTF32LittleEndianStringEncoding] / 4);
}

@implementation BtrcUIKitTextInputView
@synthesize inputDelegate;
@synthesize markedTextStyle;

- (instancetype)initWithFrame:(CGRect)frame {
	self = [super initWithFrame:frame];
	if (self == nil) { return nil; }
	marked = [[NSMutableString alloc] init];
	tokenizer = [[UITextInputStringTokenizer alloc] initWithTextInput:self];
	self.userInteractionEnabled = NO;
	self.backgroundColor = UIColor.clearColor;
	self.isAccessibilityElement = NO;
	return self;
}

- (void)dealloc {
	[marked release];
	[tokenizer release];
	[markedTextStyle release];
	[super dealloc];
}

- (BOOL)canBecomeFirstResponder { return owner != nil && owner->textInput; }

- (UIKeyboardType)keyboardType { return UIKeyboardTypeDefault; }
- (UITextAutocorrectionType)autocorrectionType { return UITextAutocorrectionTypeNo; }

- (void)composition {
	btrcUIKitTextPush(owner, BTRC_SHIM_EVENT_TEXT_EDITING, marked, btrcUIKitCharacters(marked, selection.location),
		btrcUIKitCharacters(marked, selection.location + selection.length) - btrcUIKitCharacters(marked, selection.location));
}

- (void)commit:(NSString*)text {
	if (marked.length > 0) {
		[marked setString:@""];
		selection = NSMakeRange(0, 0);
		[self composition];
	}
	/* A hardware key's Return, Tab and Delete reach the window as keys,
	 * which ShimWindow turns into the same commands. */
	BOOL hardware = btrcUIKitHardwareKeyHeld(owner);
	if (hardware && ([text isEqualToString:@"\n"] || [text isEqualToString:@"\t"])) { return; }
	if ([text isEqualToString:@"\n"]) { btrcUIKitTextPush(owner, BTRC_SHIM_EVENT_TEXT_COMMAND, @"insertNewline:", 0, 0); }
	else if ([text isEqualToString:@"\t"]) { btrcUIKitTextPush(owner, BTRC_SHIM_EVENT_TEXT_COMMAND, @"insertTab:", 0, 0); }
	else if (text.length > 0) { btrcUIKitTextPush(owner, BTRC_SHIM_EVENT_TEXT_INPUT, text, 0, 0); }
}

- (BOOL)hasText { return marked.length > 0; }
- (void)insertText:(NSString*)text { [self commit:text]; }

- (void)deleteBackward {
	if (marked.length > 0) {
		NSRange last = [marked rangeOfComposedCharacterSequenceAtIndex:marked.length - 1];
		[marked deleteCharactersInRange:last];
		selection = NSMakeRange(marked.length, 0);
		[self composition];
		return;
	}
	if (!btrcUIKitHardwareKeyHeld(owner)) { btrcUIKitTextPush(owner, BTRC_SHIM_EVENT_TEXT_COMMAND, @"deleteBackward:", 0, 0); }
}

- (void)setMarkedText:(NSString*)text selectedRange:(NSRange)range {
	[marked setString:text == nil ? @"" : text];
	selection = NSMakeRange(MIN(range.location, marked.length), MIN(range.length, marked.length - MIN(range.location, marked.length)));
	[self composition];
}

- (void)unmarkText {
	NSString* done = [[marked copy] autorelease];
	[self commit:done];
}

- (void)drop {
	if (marked.length == 0) { return; }
	[marked setString:@""];
	selection = NSMakeRange(0, 0);
	[self composition];
}

- (NSString*)textInRange:(UITextRange*)range {
	BtrcUIKitTextRange* r = (BtrcUIKitTextRange*)range;
	NSInteger from = MAX(0, MIN(r->from, (NSInteger)marked.length)), to = MAX(from, MIN(r->to, (NSInteger)marked.length));
	return [marked substringWithRange:NSMakeRange((NSUInteger)from, (NSUInteger)(to - from))];
}

- (void)replaceRange:(UITextRange*)range withText:(NSString*)text {
	(void)range;
	[self commit:text];
}

- (UITextRange*)selectedTextRange { return [BtrcUIKitTextRange from:(NSInteger)selection.location to:(NSInteger)(selection.location + selection.length)]; }

- (void)setSelectedTextRange:(UITextRange*)range {
	BtrcUIKitTextRange* r = (BtrcUIKitTextRange*)range;
	NSInteger from = MAX(0, MIN(r->from, (NSInteger)marked.length)), to = MAX(from, MIN(r->to, (NSInteger)marked.length));
	selection = NSMakeRange((NSUInteger)from, (NSUInteger)(to - from));
}

- (UITextRange*)markedTextRange { return marked.length == 0 ? nil : [BtrcUIKitTextRange from:0 to:(NSInteger)marked.length]; }
- (UITextPosition*)beginningOfDocument { return [BtrcUIKitTextPosition at:0]; }
- (UITextPosition*)endOfDocument { return [BtrcUIKitTextPosition at:(NSInteger)marked.length]; }

- (UITextRange*)textRangeFromPosition:(UITextPosition*)from toPosition:(UITextPosition*)to {
	return [BtrcUIKitTextRange from:((BtrcUIKitTextPosition*)from)->offset to:((BtrcUIKitTextPosition*)to)->offset];
}

- (UITextPosition*)positionFromPosition:(UITextPosition*)position offset:(NSInteger)offset {
	NSInteger at = ((BtrcUIKitTextPosition*)position)->offset + offset;
	return at < 0 || at > (NSInteger)marked.length ? nil : [BtrcUIKitTextPosition at:at];
}

- (UITextPosition*)positionFromPosition:(UITextPosition*)position inDirection:(UITextLayoutDirection)direction offset:(NSInteger)offset {
	BOOL back = direction == UITextLayoutDirectionLeft || direction == UITextLayoutDirectionUp;
	return [self positionFromPosition:position offset:back ? -offset : offset];
}

- (NSComparisonResult)comparePosition:(UITextPosition*)position toPosition:(UITextPosition*)other {
	NSInteger a = ((BtrcUIKitTextPosition*)position)->offset, b = ((BtrcUIKitTextPosition*)other)->offset;
	return a < b ? NSOrderedAscending : a > b ? NSOrderedDescending : NSOrderedSame;
}

- (NSInteger)offsetFromPosition:(UITextPosition*)from toPosition:(UITextPosition*)to {
	return ((BtrcUIKitTextPosition*)to)->offset - ((BtrcUIKitTextPosition*)from)->offset;
}

- (id<UITextInputTokenizer>)tokenizer { return tokenizer; }

- (UITextPosition*)positionWithinRange:(UITextRange*)range farthestInDirection:(UITextLayoutDirection)direction {
	BtrcUIKitTextRange* r = (BtrcUIKitTextRange*)range;
	BOOL back = direction == UITextLayoutDirectionLeft || direction == UITextLayoutDirectionUp;
	return [BtrcUIKitTextPosition at:back ? r->from : r->to];
}

- (UITextRange*)characterRangeByExtendingPosition:(UITextPosition*)position inDirection:(UITextLayoutDirection)direction {
	NSInteger at = ((BtrcUIKitTextPosition*)position)->offset;
	BOOL back = direction == UITextLayoutDirectionLeft || direction == UITextLayoutDirectionUp;
	return [BtrcUIKitTextRange from:at to:back ? MAX(0, at - 1) : MIN((NSInteger)marked.length, at + 1)];
}

- (NSWritingDirection)baseWritingDirectionForPosition:(UITextPosition*)position inDirection:(UITextStorageDirection)direction {
	(void)position;
	(void)direction;
	return NSWritingDirectionNatural;
}

- (void)setBaseWritingDirection:(NSWritingDirection)direction forRange:(UITextRange*)range {
	(void)direction;
	(void)range;
}

/* The view sits on the drawn caret, so the caret is its bounds. */
- (CGRect)firstRectForRange:(UITextRange*)range {
	(void)range;
	return self.bounds;
}

- (CGRect)caretRectForPosition:(UITextPosition*)position {
	(void)position;
	return CGRectMake(0.0, 0.0, 2.0, self.bounds.size.height);
}

- (NSArray<UITextSelectionRect*>*)selectionRectsForRange:(UITextRange*)range {
	(void)range;
	return @[];
}

- (UITextPosition*)closestPositionToPoint:(CGPoint)point {
	(void)point;
	return [BtrcUIKitTextPosition at:(NSInteger)marked.length];
}

- (UITextPosition*)closestPositionToPoint:(CGPoint)point withinRange:(UITextRange*)range {
	(void)point;
	return range.end;
}

- (UITextRange*)characterRangeAtPoint:(CGPoint)point {
	(void)point;
	return [BtrcUIKitTextRange from:(NSInteger)marked.length to:(NSInteger)marked.length];
}
@end

static NSMutableDictionary<NSValue*, BtrcUIKitTextInputView*>* btrcUIKitTextViews;

/* Main thread. */
static BtrcUIKitTextInputView* btrcUIKitTextView(BtrcUIKitWindow* window) {
	if (btrcUIKitTextViews == nil) { btrcUIKitTextViews = [[NSMutableDictionary alloc] init]; }
	NSValue* key = btrcUIKitDrawnKey(window);
	BtrcUIKitTextInputView* view = btrcUIKitTextViews[key];
	if (view == nil) {
		view = [[BtrcUIKitTextInputView alloc] initWithFrame:CGRectMake(0.0, 0.0, 1.0, 1.0)];
		view->owner = window;
		btrcUIKitTextViews[key] = view;
		[view release];
	}
	if (view.superview != window->content) { [window->content addSubview:view]; }
	return view;
}

void btrcUIKitDrawnTextForget(BtrcUIKitWindow* window) {
	NSValue* key = btrcUIKitDrawnKey(window);
	BtrcUIKitTextInputView* view = btrcUIKitTextViews[key];
	if (view == nil) { return; }
	view->owner = nil;
	[view resignFirstResponder];
	[view removeFromSuperview];
	[btrcUIKitTextViews removeObjectForKey:key];
}

BOOL btrcUIKitDrawnTextActive(BtrcUIKitWindow* window) {
	BtrcUIKitTextInputView* view = btrcUIKitTextViews[btrcUIKitDrawnKey(window)];
	return window->textInput && view != nil && view.isFirstResponder;
}

void btrcShimWindowStartTextInput(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		window->textInput = YES;
		[btrcUIKitTextView(window) becomeFirstResponder];
	});
}

void btrcShimWindowStopTextInput(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		BtrcUIKitTextInputView* view = btrcUIKitTextViews[btrcUIKitDrawnKey(window)];
		[view drop];
		window->textInput = NO;
		[view resignFirstResponder];
	});
}

bool btrcShimWindowTextInputActive(BtrcShimWindow* window) { return btrcUIKitWindow(window)->textInput; }

void btrcShimWindowClearComposition(BtrcShimWindow* handle) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		BtrcUIKitTextInputView* view = btrcUIKitTextViews[btrcUIKitDrawnKey(window)];
		if (view != nil && view->marked.length > 0) {
			[view.inputDelegate textWillChange:view];
			[view drop];
			[view.inputDelegate textDidChange:view];
		}
	});
}

/* x, y, width and height in the content view's points. */
void btrcShimWindowSetTextInputArea(BtrcShimWindow* handle, int x, int y, int width, int height) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	btrcUIKitOnMain(^{
		BtrcUIKitTextInputView* view = btrcUIKitTextView(window);
		view.frame = CGRectMake(x, y, MAX(1, width), MAX(1, height));
		[view.inputDelegate selectionDidChange:view];
	});
}

/* The deliver calls run the UITextInput methods the keyboard calls. */
static bool btrcUIKitDeliver(BtrcShimWindow* handle, void (^work)(BtrcUIKitTextInputView* view)) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block bool done = false;
	btrcUIKitOnMain(^{
		if (!window->textInput) { return; }
		work(btrcUIKitTextView(window));
		done = true;
	});
	return done;
}

bool btrcShimWindowDeliverText(BtrcShimWindow* window, const char* text) {
	NSString* value = btrcUIKitString(text);
	bool done = btrcUIKitDeliver(window, ^(BtrcUIKitTextInputView* view) { [view insertText:value]; });
	[value release];
	return done;
}

/* UTF-16 units of `text` in its first `characters` code points. */
static NSUInteger btrcUIKitUnits(NSString* text, int characters) {
	NSUInteger unit = 0;
	for (int counted = 0; unit < text.length && counted < characters; counted++) {
		unit += CFStringIsSurrogateHighCharacter([text characterAtIndex:unit]) && unit + 1 < text.length ? 2 : 1;
	}
	return unit;
}

/* start and length count characters (code points). */
bool btrcShimWindowDeliverComposition(BtrcShimWindow* window, const char* text, int start, int length) {
	NSString* value = btrcUIKitString(text);
	NSUInteger from = btrcUIKitUnits(value, start);
	NSUInteger to = btrcUIKitUnits(value, start + length);
	bool done = btrcUIKitDeliver(window, ^(BtrcUIKitTextInputView* view) {
		if (value.length == 0) { [view drop]; }
		else { [view setMarkedText:value selectedRange:NSMakeRange(from, to - from)]; }
	});
	[value release];
	return done;
}

bool btrcShimWindowDeliverCommand(BtrcShimWindow* window, const char* name) {
	NSString* value = btrcUIKitString(name);
	bool done = btrcUIKitDeliver(window, ^(BtrcUIKitTextInputView* view) {
		if ([value isEqualToString:@"deleteBackward:"]) { [view deleteBackward]; }
		else if ([value isEqualToString:@"insertNewline:"]) { [view insertText:@"\n"]; }
		else if ([value isEqualToString:@"insertTab:"]) { [view insertText:@"\t"]; }
		else { btrcUIKitTextPush(view->owner, BTRC_SHIM_EVENT_TEXT_COMMAND, value, 0, 0); }
	});
	[value release];
	return done;
}

/* What a hardware key types arrives through insertText: or deleteBackward. */
bool btrcShimWindowDeliverKey(BtrcShimWindow* window, const char* characters, int keyCode) {
	NSString* value = btrcUIKitString(characters);
	bool done = btrcUIKitDeliver(window, ^(BtrcUIKitTextInputView* view) {
		if (keyCode == 42 /* UIKeyboardHIDUsageKeyboardDeleteOrBackspace */) { [view deleteBackward]; }
		else if (value.length > 0) { [view insertText:value]; }
	});
	[value release];
	return done;
}

/* The caret rectangle the keyboard is given, on the screen in points. */
double btrcShimWindowTextInputCaret(BtrcShimWindow* handle, int component) {
	BtrcUIKitWindow* window = btrcUIKitWindow(handle);
	__block CGRect rect = CGRectZero;
	btrcUIKitOnMain(^{
		BtrcUIKitTextInputView* view = btrcUIKitTextView(window);
		CGRect caret = [view firstRectForRange:[BtrcUIKitTextRange from:0 to:0]];
		rect = view.window == nil ? caret : [view convertRect:caret toCoordinateSpace:view.window.screen.coordinateSpace];
	});
	switch (component) {
	case 0: return rect.origin.x;
	case 1: return rect.origin.y;
	case 2: return rect.size.width;
	default: return rect.size.height;
	}
}

const char* btrcShimTextInputPlatformName(void) { return "UITextInput"; }
