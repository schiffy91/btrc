/* Answer only this test process's modal window. AppKit runs its modal
 * loop on the main thread, so the timer belongs to that loop's mode. */
#include "../shim/ModalProbe.h"
#include "../ConformanceProbe.h"
#import <AppKit/AppKit.h>

static NSTimer *answer;

int modalProbeAnswer(int key, int milliseconds) {
    if (answer || !NSThread.isMainThread || milliseconds < 0) { return 0; }
    if (key != CONFORMANCE_KEY_ESCAPE && key != CONFORMANCE_KEY_RETURN) { return 0; }
    answer = [[NSTimer timerWithTimeInterval:0.6 repeats:YES block:^(NSTimer *timer) {
        NSWindow *window = NSApp.modalWindow;
        if (!window || !window.visible || timer != answer) { return; }
        if (key == CONFORMANCE_KEY_ESCAPE) {
            if ([window isKindOfClass:NSOpenPanel.class]) {
                [(NSOpenPanel *)window cancel:nil];
            } else {
                [window cancelOperation:nil];
            }
        } else {
            [window.defaultButtonCell performClick:nil];
        }
    }] retain];
    answer.fireDate = [NSDate dateWithTimeIntervalSinceNow:milliseconds / 1000.0];
    [NSRunLoop.mainRunLoop addTimer:answer forMode:NSModalPanelRunLoopMode];
    return answer != nil;
}

void modalProbeDone(void) {
    [answer invalidate];
    [answer release];
    answer = nil;
}

int modalProbeHasFolderChooser(void) { return 1; }
