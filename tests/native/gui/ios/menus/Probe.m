#import <UIKit/UIKit.h>
#include "Probe.h"

static UIButton *findMenu(UIView *root) {
    if ([root isKindOfClass:[UIButton class]] && ((UIButton *)root).menu) return (UIButton *)root;
    for (UIView *child in root.subviews) {
        UIButton *button = findMenu(child);
        if (button) return button;
    }
    return nil;
}

bool inspectUIKitMenu(void) {
    __block BOOL valid = NO;
    dispatch_sync(dispatch_get_main_queue(), ^{
        for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
            if (![scene isKindOfClass:[UIWindowScene class]]) continue;
            for (UIWindow *window in ((UIWindowScene *)scene).windows) {
                UIButton *button = findMenu(window);
                if (!button) continue;
                NSArray *sections = button.menu.children;
                if (sections.count != 2) return;
                UIMenu *first = sections[0], *second = sections[1];
                if (!(first.options & UIMenuOptionsDisplayInline) || !(second.options & UIMenuOptionsDisplayInline)) return;
                if (![first.children.firstObject isKindOfClass:[UIAction class]] || ![second.children.firstObject isKindOfClass:[UIMenu class]]) return;
                UIAction *checked = (UIAction *)first.children.firstObject;
                UIMenu *nested = (UIMenu *)second.children.firstObject;
                if (![nested.children.firstObject isKindOfClass:[UIAction class]]) return;
                UIAction *disabled = (UIAction *)nested.children.firstObject;
                valid = [checked.title isEqual:@"Check"] && checked.state == UIMenuElementStateOn &&
                        [nested.title isEqual:@"Nested"] && (disabled.attributes & UIMenuElementAttributesDisabled);
                return;
            }
        }
    });
    return valid;
}
