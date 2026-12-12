#import "AppKitAccessibility.h"
#import <objc/message.h>

/* Compiled without ARC, like the other first-party Objective-C sources. */

@class BtrcAccessibilityHost;

@interface BtrcAccessibleElement : NSAccessibilityElement {
@public
	int64_t key;
	int64_t parentKey;
	NSInteger kind;
	NSInteger state;
	NSRect local;
	double minimum;
	double maximum;
	double current;
	NSString *valueText;
	BtrcAccessibilityHost *host; /* not retained: the host outlives its elements' use */
	NSView *view;                /* not retained: the host, which retains it, clears this when it detaches */
	NSMutableArray *kids;
	BOOL seen;
}
@end

@interface BtrcAccessibilityHost () {
	/* Retained until detach, which may come after the window closed the view. */
	NSView *_view;
	NSMutableDictionary *_elements;
	NSMutableArray *_roots;
	NSMutableArray *_actions;
	BOOL _structureChanged;
	int64_t _focusedKey;
	int64_t _takenKey;
	NSInteger _takenKind;
}
- (void)queueAction:(NSInteger)kind key:(int64_t)key;
- (nullable id)elementForKey:(NSNumber *)key;
@end

static NSString *btrcAccessibilityRole(NSInteger kind) {
	switch (kind) {
	case BtrcAccessibleButton: return NSAccessibilityButtonRole;
	case BtrcAccessibleCheckBox: return NSAccessibilityCheckBoxRole;
	case BtrcAccessibleRadio: return NSAccessibilityRadioButtonRole;
	case BtrcAccessibleSwitch: return NSAccessibilityCheckBoxRole;
	case BtrcAccessibleSlider: return NSAccessibilitySliderRole;
	case BtrcAccessibleText: return NSAccessibilityStaticTextRole;
	case BtrcAccessibleTextField: return NSAccessibilityTextFieldRole;
	case BtrcAccessibleLink: return NSAccessibilityLinkRole;
	case BtrcAccessibleImage: return NSAccessibilityImageRole;
	case BtrcAccessibleList: return NSAccessibilityListRole;
	case BtrcAccessibleListItem: return NSAccessibilityGroupRole;
	case BtrcAccessibleHeading: return @"AXHeading";
	case BtrcAccessibleTab: return NSAccessibilityRadioButtonRole;
	case BtrcAccessibleTabList: return NSAccessibilityTabGroupRole;
	case BtrcAccessibleMenuItem: return NSAccessibilityMenuItemRole;
	case BtrcAccessibleScrollArea: return NSAccessibilityScrollAreaRole;
	case BtrcAccessibleProgress: return NSAccessibilityProgressIndicatorRole;
	default: return NSAccessibilityGroupRole;
	}
}

static NSString *btrcAccessibilitySubrole(NSInteger kind) {
	switch (kind) {
	case BtrcAccessibleSwitch: return NSAccessibilitySwitchSubrole;
	case BtrcAccessibleTab: return NSAccessibilityTabButtonSubrole;
	case BtrcAccessibleDialog: return NSAccessibilityDialogSubrole;
	default: return nil;
	}
}

@implementation BtrcAccessibleElement
- (void)dealloc {
	[valueText release];
	[kids release];
	[super dealloc];
}

- (NSRect)accessibilityFrame {
	NSView *owner = view;
	if (owner == nil || [owner window] == nil) return NSZeroRect;
	NSRect rect = local;
	if (![owner isFlipped]) rect.origin.y = NSHeight([owner bounds]) - rect.origin.y - rect.size.height;
	return NSAccessibilityFrameInView(owner, rect);
}

- (id)accessibilityParent {
	if (parentKey < 0 || host == nil) return view;
	id parent = [host elementForKey:[NSNumber numberWithLongLong:parentKey]];
	return parent != nil ? parent : (id)view;
}

- (NSArray *)accessibilityChildren { return kids; }
- (BOOL)isAccessibilityElement { return kind != BtrcAccessibleGroup || [[self accessibilityLabel] length] > 0; }
- (BOOL)isAccessibilityEnabled { return (state & BtrcAccessibleDisabled) == 0; }
- (BOOL)isAccessibilityFocused { return (state & BtrcAccessibleFocused) != 0; }
- (BOOL)isAccessibilitySelected { return (state & BtrcAccessibleSelected) != 0; }
- (BOOL)isAccessibilityExpanded { return (state & BtrcAccessibleExpanded) != 0; }

- (id)accessibilityValue {
	if (kind == BtrcAccessibleCheckBox || kind == BtrcAccessibleSwitch || kind == BtrcAccessibleRadio || kind == BtrcAccessibleTab) {
		if ((state & BtrcAccessibleMixed) != 0) return [NSNumber numberWithInt:2];
		return [NSNumber numberWithInt:(state & (BtrcAccessibleChecked | BtrcAccessibleSelected)) != 0 ? 1 : 0];
	}
	if ((state & BtrcAccessibleNumeric) != 0) return [NSNumber numberWithDouble:current];
	return [valueText length] > 0 ? valueText : nil;
}

- (id)accessibilityMinValue { return (state & BtrcAccessibleNumeric) != 0 ? [NSNumber numberWithDouble:minimum] : nil; }
- (id)accessibilityMaxValue { return (state & BtrcAccessibleNumeric) != 0 ? [NSNumber numberWithDouble:maximum] : nil; }

- (BOOL)accessibilityPerformPress {
	if ((state & BtrcAccessibleDisabled) != 0) return NO;
	[host queueAction:BtrcAccessibleActionPress key:key];
	return YES;
}

- (BOOL)accessibilityPerformIncrement {
	if ((state & BtrcAccessibleDisabled) != 0) return NO;
	[host queueAction:BtrcAccessibleActionIncrement key:key];
	return YES;
}

- (BOOL)accessibilityPerformDecrement {
	if ((state & BtrcAccessibleDisabled) != 0) return NO;
	[host queueAction:BtrcAccessibleActionDecrement key:key];
	return YES;
}

- (BOOL)accessibilityPerformCancel {
	[host queueAction:BtrcAccessibleActionCancel key:key];
	return YES;
}

- (void)setAccessibilityFocused:(BOOL)focused {
	if (focused && (state & BtrcAccessibleDisabled) == 0) [host queueAction:BtrcAccessibleActionFocus key:key];
}

- (BOOL)isAccessibilitySelectorAllowed:(SEL)selector {
	if (selector == @selector(accessibilityPerformIncrement) || selector == @selector(accessibilityPerformDecrement)) {
		return kind == BtrcAccessibleSlider;
	}
	if (selector == @selector(accessibilityPerformPress)) {
		return kind == BtrcAccessibleButton || kind == BtrcAccessibleCheckBox || kind == BtrcAccessibleRadio || kind == BtrcAccessibleSwitch || kind == BtrcAccessibleLink || kind == BtrcAccessibleTab || kind == BtrcAccessibleMenuItem || kind == BtrcAccessibleListItem;
	}
	return [super isAccessibilitySelectorAllowed:selector];
}

- (id)accessibilityHitTest:(NSPoint)point {
	for (BtrcAccessibleElement *child in [kids reverseObjectEnumerator]) {
		if (NSPointInRect(point, [child accessibilityFrame])) return [child accessibilityHitTest:point];
	}
	return self;
}
@end

@implementation BtrcAccessibilityHost
- (instancetype)init {
	self = [super init];
	if (self == nil) return nil;
	_elements = [[NSMutableDictionary alloc] init];
	_roots = [[NSMutableArray alloc] init];
	_actions = [[NSMutableArray alloc] init];
	_focusedKey = -1;
	return self;
}

- (void)dealloc {
	[self detach];
	[_elements release];
	[_roots release];
	[_actions release];
	[super dealloc];
}

- (void)attachToView:(NSView *)view {
	if (view == _view) return;
	[_view release];
	_view = [view retain];
}

- (id)elementForKey:(NSNumber *)key {
	return [_elements objectForKey:key];
}

- (void)begin {
	for (BtrcAccessibleElement *element in [_elements allValues]) {
		element->seen = NO;
		[element->kids removeAllObjects];
	}
	[_roots removeAllObjects];
	_structureChanged = NO;
}

- (void)addKey:(int64_t)key parent:(int64_t)parent role:(NSInteger)role label:(NSString *)label value:(NSString *)value hint:(NSString *)hint x:(double)x y:(double)y width:(double)width height:(double)height state:(NSInteger)state minimum:(double)minimum maximum:(double)maximum current:(double)current {
	NSNumber *number = [NSNumber numberWithLongLong:key];
	BtrcAccessibleElement *element = [_elements objectForKey:number];
	BOOL created = element == nil;
	if (created) {
		element = [[[BtrcAccessibleElement alloc] init] autorelease];
		element->key = key;
		element->host = self;
		element->kids = [[NSMutableArray alloc] init];
		[_elements setObject:element forKey:number];
		_structureChanged = YES;
	}
	element->view = _view;
	if (element->parentKey != parent || element->kind != role) _structureChanged = YES;
	BOOL valueChanged = !created && ((element->state & BtrcAccessibleNumeric) != 0 ? element->current != current : ![element->valueText isEqualToString:value]);
	BOOL wasFocused = (element->state & BtrcAccessibleFocused) != 0;
	element->parentKey = parent;
	element->kind = role;
	element->state = state;
	element->local = NSMakeRect(x, y, width, height);
	element->minimum = minimum;
	element->maximum = maximum;
	element->current = current;
	[element->valueText release];
	element->valueText = [value copy];
	element->seen = YES;
	[element setAccessibilityRole:btrcAccessibilityRole(role)];
	[element setAccessibilitySubrole:btrcAccessibilitySubrole(role)];
	[element setAccessibilityLabel:[label length] > 0 ? label : nil];
	[element setAccessibilityHelp:[hint length] > 0 ? hint : nil];
	BtrcAccessibleElement *owner = parent < 0 ? nil : [_elements objectForKey:[NSNumber numberWithLongLong:parent]];
	if (owner != nil) [owner->kids addObject:element];
	else [_roots addObject:element];
	if (valueChanged) NSAccessibilityPostNotification(element, NSAccessibilityValueChangedNotification);
	if ((state & BtrcAccessibleFocused) != 0 && (!wasFocused || _focusedKey != key)) {
		_focusedKey = key;
		NSAccessibilityPostNotification(element, NSAccessibilityFocusedUIElementChangedNotification);
	}
}

- (void)commit {
	NSMutableArray *gone = [NSMutableArray array];
	for (NSNumber *number in _elements) {
		BtrcAccessibleElement *element = [_elements objectForKey:number];
		if (!element->seen) [gone addObject:number];
	}
	if ([gone count] > 0) _structureChanged = YES;
	for (NSNumber *number in gone) {
		BtrcAccessibleElement *element = [_elements objectForKey:number];
		element->host = nil;
		element->view = nil;
		NSAccessibilityPostNotification(element, NSAccessibilityUIElementDestroyedNotification);
		[_elements removeObjectForKey:number];
	}
	if (_view == nil) return;
	if (_structureChanged || ![[_view accessibilityChildren] isEqualToArray:_roots]) {
		[_view setAccessibilityChildren:[NSArray arrayWithArray:_roots]];
		NSAccessibilityPostNotification(_view, NSAccessibilityLayoutChangedNotification);
	}
}

- (void)announce:(NSString *)text assertive:(BOOL)assertive {
	id source = _view != nil && [_view window] != nil ? (id)[_view window] : (id)NSApp;
	if (source == nil) return;
	NSDictionary *info = [NSDictionary dictionaryWithObjectsAndKeys:text, NSAccessibilityAnnouncementKey, [NSNumber numberWithInteger:assertive ? NSAccessibilityPriorityHigh : NSAccessibilityPriorityMedium], NSAccessibilityPriorityKey, nil];
	NSAccessibilityPostNotificationWithUserInfo(source, NSAccessibilityAnnouncementRequestedNotification, info);
}

- (void)queueAction:(NSInteger)kind key:(int64_t)key {
	id target = self.target;
	SEL action = self.action;
	if (target == nil || action == NULL) return;
	[_actions addObject:[NSArray arrayWithObjects:[NSNumber numberWithLongLong:key], [NSNumber numberWithInteger:kind], nil]];
	((void (*)(id, SEL, id))objc_msgSend)(target, action, self);
}

- (BOOL)takeAction {
	if ([_actions count] == 0) return NO;
	NSArray *first = [_actions objectAtIndex:0];
	_takenKey = [[first objectAtIndex:0] longLongValue];
	_takenKind = [[first objectAtIndex:1] integerValue];
	[_actions removeObjectAtIndex:0];
	return YES;
}

- (int64_t)actionKey { return _takenKey; }
- (NSInteger)actionKind { return _takenKind; }

- (void)detach {
	for (BtrcAccessibleElement *element in [_elements allValues]) {
		element->host = nil;
		element->view = nil;
	}
	[_elements removeAllObjects];
	[_roots removeAllObjects];
	[_actions removeAllObjects];
	if (_view != nil) {
		[_view setAccessibilityChildren:nil];
		if ([_view window] != nil) NSAccessibilityPostNotification(_view, NSAccessibilityLayoutChangedNotification);
	}
	[_view release];
	_view = nil;
}

/* Depth-first walk of what the view exposes, through NSAccessibility. */
static void btrcAccessibilityCollect(id node, NSInteger depth, NSMutableArray *nodes, NSMutableArray *depths) {
	NSArray *children = [node accessibilityChildren];
	for (id child in children) {
		[nodes addObject:child];
		[depths addObject:[NSNumber numberWithInteger:depth]];
		btrcAccessibilityCollect(child, depth + 1, nodes, depths);
	}
}

- (id)exposedAt:(NSInteger)index depth:(NSInteger *)depth {
	if (_view == nil || index < 0) return nil;
	NSMutableArray *nodes = [NSMutableArray array];
	NSMutableArray *depths = [NSMutableArray array];
	btrcAccessibilityCollect(_view, 0, nodes, depths);
	if (index >= (NSInteger)[nodes count]) return nil;
	if (depth != NULL) *depth = [[depths objectAtIndex:(NSUInteger)index] integerValue];
	return [nodes objectAtIndex:(NSUInteger)index];
}

- (NSInteger)exposedCount {
	if (_view == nil) return 0;
	NSMutableArray *nodes = [NSMutableArray array];
	NSMutableArray *depths = [NSMutableArray array];
	btrcAccessibilityCollect(_view, 0, nodes, depths);
	return (NSInteger)[nodes count];
}

static NSString *btrcAccessibilityText(id value) {
	if (value == nil) return @"";
	if ([value isKindOfClass:[NSString class]]) return value;
	if ([value respondsToSelector:@selector(stringValue)]) return [value stringValue];
	return [value description];
}

- (NSString *)exposedRole:(NSInteger)index { return btrcAccessibilityText([[self exposedAt:index depth:NULL] accessibilityRole]); }
- (NSString *)exposedSubrole:(NSInteger)index { return btrcAccessibilityText([[self exposedAt:index depth:NULL] accessibilitySubrole]); }
- (NSString *)exposedLabel:(NSInteger)index { return btrcAccessibilityText([[self exposedAt:index depth:NULL] accessibilityLabel]); }
- (NSString *)exposedValue:(NSInteger)index { return btrcAccessibilityText([[self exposedAt:index depth:NULL] accessibilityValue]); }
- (NSInteger)exposedDepth:(NSInteger)index { NSInteger depth = -1; (void)[self exposedAt:index depth:&depth]; return depth; }
- (BOOL)exposedEnabled:(NSInteger)index { return [[self exposedAt:index depth:NULL] isAccessibilityEnabled]; }
- (BOOL)exposedFocused:(NSInteger)index { return [[self exposedAt:index depth:NULL] isAccessibilityFocused]; }
- (double)exposedX:(NSInteger)index { return NSMinX([[self exposedAt:index depth:NULL] accessibilityFrame]); }
- (double)exposedY:(NSInteger)index { return NSMinY([[self exposedAt:index depth:NULL] accessibilityFrame]); }
- (double)exposedWidth:(NSInteger)index { return NSWidth([[self exposedAt:index depth:NULL] accessibilityFrame]); }
- (double)exposedHeight:(NSInteger)index { return NSHeight([[self exposedAt:index depth:NULL] accessibilityFrame]); }

- (BOOL)exposedPerform:(NSInteger)index action:(NSInteger)action {
	id node = [self exposedAt:index depth:NULL];
	if (node == nil) return NO;
	switch (action) {
	case BtrcAccessibleActionPress: return [node accessibilityPerformPress];
	case BtrcAccessibleActionIncrement: return [node accessibilityPerformIncrement];
	case BtrcAccessibleActionDecrement: return [node accessibilityPerformDecrement];
	case BtrcAccessibleActionCancel: return [node accessibilityPerformCancel];
	case BtrcAccessibleActionFocus: [node setAccessibilityFocused:YES]; return YES;
	default: return NO;
	}
}

- (int64_t)exposedKeyAtX:(double)x y:(double)y {
	if (_view == nil || [_view window] == nil) return -1;
	NSRect local = NSMakeRect(x, y, 0.0, 0.0);
	if (![_view isFlipped]) local.origin.y = NSHeight([_view bounds]) - y;
	NSPoint point = NSAccessibilityFrameInView(_view, local).origin;
	id hit = nil;
	for (id root in [[_view accessibilityChildren] reverseObjectEnumerator]) {
		if (NSPointInRect(point, [root accessibilityFrame])) { hit = [root accessibilityHitTest:point]; break; }
	}
	if (hit == nil || ![hit isKindOfClass:[BtrcAccessibleElement class]]) return -1;
	return ((BtrcAccessibleElement *)hit)->key;
}
@end
