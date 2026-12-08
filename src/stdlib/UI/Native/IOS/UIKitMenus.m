#import "UIKitShimPrivate.h"
#include "../Shim/Menu.h"

/* UIKit owns presentation on its main thread. Blocks and commands hold only
 * integer identities, so a cancelled menu can never call a freed C tree. */
@interface BtrcUIKitMenuAnchor : UIButton <UIEditMenuInteractionDelegate> {
@public
    int token, chosen;
    UIEditMenuInteraction *edit;
}
@end

static BtrcUIKitMenuAnchor *popup;
static UIMenu *barMenu;
static NSMutableArray<UIKeyCommand *> *barCommands;
static int barToken;

static SEL standardEditSelector(int action) {
    switch (action) {
    case 1: return @selector(cut:);
    case 2: return @selector(copy:);
    case 3: return @selector(paste:);
    case 4: return @selector(selectAll:);
    default: return NULL;
    }
}

static void dispatchStandardEdit(int action) {
    SEL sel = standardEditSelector(action);
    if (sel != NULL) {
        [UIApplication.sharedApplication sendAction:sel to:nil from:nil forEvent:nil];
    }
}

static void pushMenu(int session, int action) {
    BtrcShimEvent event = {.type = action ? BTRC_SHIM_EVENT_MENU_CHOSEN : BTRC_SHIM_EVENT_MENU_DISMISSED,
                           .data1 = session, .data2 = action};
    btrcUIKitPush(&event, NULL);
}

static void selectMenu(int session, int action) {
    if (popup && popup->token == session) popup->chosen = action;
    else if (session == barToken) pushMenu(session, action);
}

static void popupClosed(BtrcUIKitMenuAnchor *anchor) {
    if (popup != anchor) return;
    popup = nil;
    if (anchor->chosen) pushMenu(anchor->token, anchor->chosen);
    pushMenu(anchor->token, 0);
    [anchor removeFromSuperview];
}

@implementation BtrcUIKitMenuAnchor
- (void)contextMenuInteraction:(UIContextMenuInteraction *)interaction willEndForConfiguration:(UIContextMenuConfiguration *)configuration
                       animator:(id<UIContextMenuInteractionAnimating>)animator {
    [super contextMenuInteraction:interaction willEndForConfiguration:configuration animator:animator];
    if (animator) [animator addCompletion:^{ popupClosed(self); }];
    else dispatch_async(dispatch_get_main_queue(), ^{ popupClosed(self); });
}
- (UIMenu *)editMenuInteraction:(UIEditMenuInteraction *)interaction menuForConfiguration:(UIEditMenuConfiguration *)configuration
               suggestedActions:(NSArray<UIMenuElement *> *)actions {
    (void)interaction; (void)configuration; (void)actions;
    return self.menu;
}
- (void)editMenuInteraction:(UIEditMenuInteraction *)interaction willDismissMenuForConfiguration:(UIEditMenuConfiguration *)configuration
                    animator:(id<UIEditMenuInteractionAnimating>)animator {
    (void)interaction; (void)configuration;
    [animator addCompletion:^{ popupClosed(self); }];
}
- (void)dealloc { [edit release]; [super dealloc]; }
@end

static NSString *keyInput(NSString *key) {
    if (key.length == 1) return key.lowercaseString;
    return @{@"Escape":UIKeyInputEscape, @"Enter":@"\r", @"Space":@" ", @"Tab":@"\t",
             @"Backspace":@"\b", @"Delete":UIKeyInputDelete, @"Left":UIKeyInputLeftArrow, @"Right":UIKeyInputRightArrow,
             @"Up":UIKeyInputUpArrow, @"Down":UIKeyInputDownArrow, @"Home":UIKeyInputHome, @"End":UIKeyInputEnd,
             @"PageUp":UIKeyInputPageUp, @"PageDown":UIKeyInputPageDown}[key];
}

static UIKeyModifierFlags modifierFlags(unsigned bits) {
    return (bits & BTRC_SHIM_MOD_SHIFT ? UIKeyModifierShift : 0) | (bits & BTRC_SHIM_MOD_CTRL ? UIKeyModifierControl : 0) |
           (bits & BTRC_SHIM_MOD_ALT ? UIKeyModifierAlternate : 0) | (bits & BTRC_SHIM_MOD_GUI ? UIKeyModifierCommand : 0);
}

static void appendSection(NSMutableArray *children, NSMutableArray *section) {
    if (!section.count) return;
    [children addObject:[UIMenu menuWithTitle:@"" image:nil identifier:nil options:UIMenuOptionsDisplayInline children:section]];
    [section removeAllObjects];
}

static UIMenu *makeMenu(BtrcShimMenu *tree, NSString *title, int parent, int *cursor, NSMutableArray<UIKeyCommand *> *collected) {
    NSMutableArray *children = [NSMutableArray array], *section = [NSMutableArray array];
    BOOL divided = NO;
    while (*cursor < tree->count && tree->items[*cursor].parent == parent) {
        BtrcShimMenuItem *row = &tree->items[(*cursor)++];
        if (row->kind == BTRC_MENU_SEPARATOR) {
            divided = YES; appendSection(children, section); continue;
        }
        NSString *rawTitle = [NSString stringWithUTF8String:row->title];
        NSString *name = rawTitle != nil ? rawTitle : @"";
        int session = tree->token, action = row->id;
        if (row->kind == BTRC_MENU_SUBMENU) {
            int index = *cursor;
            UIMenu *submenu = makeMenu(tree, name, index, cursor, collected);
            if (row->enabled) { [section addObject:submenu]; continue; }
        }
        NSString *rawKey = [NSString stringWithUTF8String:row->key];
        NSString *key = keyInput(rawKey != nil ? rawKey : @"");
        if (row->kind == BTRC_MENU_STANDARD_EDIT) {
            SEL sel = standardEditSelector(action);
            if (tree->bar && key && sel != NULL) {
                UIKeyCommand *command = [UIKeyCommand commandWithTitle:name image:nil action:sel
                    input:key modifierFlags:modifierFlags(row->modifiers) propertyList:nil];
                command.attributes = row->enabled ? 0 : UIMenuElementAttributesDisabled;
                command.discoverabilityTitle = name;
                [section addObject:command];
                if (collected != nil && row->enabled) { [collected addObject:command]; }
            } else {
                UIAction *item = [UIAction actionWithTitle:name image:nil identifier:nil handler:^(UIAction *sender) {
                    (void)sender; dispatchStandardEdit(action);
                }];
                item.attributes = row->enabled ? 0 : UIMenuElementAttributesDisabled;
                if (*row->shortcut) item.subtitle = [NSString stringWithUTF8String:row->shortcut];
                [section addObject:item];
            }
            continue;
        }
        if (tree->bar && key) {
            UIKeyCommand *command = [UIKeyCommand commandWithTitle:name image:nil action:@selector(btrcChooseMenuCommand:)
                input:key modifierFlags:modifierFlags(row->modifiers) propertyList:@[[NSNumber numberWithInt:session], [NSNumber numberWithInt:action]]];
            command.attributes = row->enabled ? 0 : UIMenuElementAttributesDisabled;
            command.state = row->checked ? UIMenuElementStateOn : UIMenuElementStateOff;
            command.discoverabilityTitle = name;
            [section addObject:command];
            if (collected != nil && row->enabled) { [collected addObject:command]; }
        } else {
            UIAction *item = [UIAction actionWithTitle:name image:nil identifier:nil handler:^(UIAction *sender) {
                (void)sender; selectMenu(session, action);
            }];
            item.attributes = row->enabled ? 0 : UIMenuElementAttributesDisabled;
            item.state = row->checked ? UIMenuElementStateOn : UIMenuElementStateOff;
            if (*row->shortcut) item.subtitle = [NSString stringWithUTF8String:row->shortcut];
            [section addObject:item];
        }
    }
    if (divided) appendSection(children, section); else [children addObjectsFromArray:section];
    return [UIMenu menuWithTitle:title children:children];
}

NSArray<UIKeyCommand *> *btrcUIKitMenuKeyCommands(void) {
    return barCommands != nil ? barCommands : @[];
}

void btrcUIKitBuildMenus(id<UIMenuBuilder> builder) {
    if (builder.system != UIMenuSystem.mainSystem || !barMenu) return;
    for (UIMenuElement *element in barMenu.children) {
        if ([element isKindOfClass:[UIMenu class]])
            [builder insertChildMenu:(UIMenu *)element atEndOfMenuForIdentifier:UIMenuRoot];
    }
}

void btrcUIKitMenuCommand(UIKeyCommand *command) {
    NSArray *identity = command.propertyList;
    if (identity.count == 2 && [identity[0] intValue] == barToken) selectMenu(barToken, [identity[1] intValue]);
}

bool btrcShimHasContextMenus(void) { return true; }
bool btrcShimHasMenuBar(void) {
    __block bool supported = false;
    btrcUIKitOnMain(^{ supported = UIDevice.currentDevice.userInterfaceIdiom == UIUserInterfaceIdiomPad; });
    return supported;
}

bool btrcShimMenuPresent(BtrcShimMenu *tree, BtrcShimWindow *window, double x, double y) {
    if (!tree || (!tree->bar && !window)) return false;
    __block bool success = false;
    btrcUIKitOnMain(^{
        int cursor = 0;
        NSMutableArray<UIKeyCommand *> *collected = tree->bar ? [[NSMutableArray alloc] init] : nil;
        UIMenu *menu = makeMenu(tree, @"", 0, &cursor, collected);
        if (tree->bar) {
            [barMenu release];
            [barCommands release];
            barMenu = [menu retain];
            barCommands = collected;
            barToken = tree->token;
            [UIMenuSystem.mainSystem setNeedsRebuild];
            success = true; return;
        }
        [collected release];
        UIView *content = btrcUIKitWindow(window)->content;
        if (!content.window) return;
        if (popup) {
            BtrcUIKitMenuAnchor *previous = popup;
            popupClosed(previous);
            [previous.contextMenuInteraction dismissMenu];
            [previous->edit dismissMenu];
        }
        BtrcUIKitMenuAnchor *anchor = [[BtrcUIKitMenuAnchor alloc] initWithFrame:CGRectMake(x, y, 1, 1)];
        anchor->token = tree->token;
        anchor.menu = menu;
        anchor.showsMenuAsPrimaryAction = YES;
        anchor.preferredMenuElementOrder = UIContextMenuConfigurationElementOrderFixed;
        [content addSubview:anchor];
        popup = anchor;
        tree->platform = (void *)anchor;
        if (@available(iOS 17.4, *)) {
            [anchor performPrimaryAction];
        } else {
            // UIContextMenuInteraction has no public programmatic presentation method before 17.4.
            anchor->edit = [[UIEditMenuInteraction alloc] initWithDelegate:anchor];
            [anchor addInteraction:anchor->edit];
            [anchor->edit presentEditMenuWithConfiguration:[UIEditMenuConfiguration configurationWithIdentifier:nil sourcePoint:CGPointZero]];
        }
        success = true;
    });
    return success;
}

void btrcShimMenuDismiss(BtrcShimMenu *tree) {
    btrcUIKitOnMain(^{
        if (tree->bar) {
            if (tree->token == barToken) {
                [barMenu release]; barMenu = nil;
                [barCommands release]; barCommands = nil;
                barToken = 0;
                [UIMenuSystem.mainSystem setNeedsRebuild];
            }
            return;
        }
        BtrcUIKitMenuAnchor *anchor = (BtrcUIKitMenuAnchor *)tree->platform;
        if (!anchor) return;
        if (popup == anchor) popup = nil;
        [anchor.contextMenuInteraction dismissMenu];
        [anchor->edit dismissMenu];
        [anchor removeFromSuperview];
        [anchor release];
        tree->platform = NULL;
    });
}
