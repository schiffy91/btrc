/* The browser's half of tests/unit/python/test_ui_web_accessibility.py: an
 * ARIA mirror of five drawn elements over a canvas, and a hidden textarea for
 * text input (src/stdlib/UI/Native/Web/WebAccessibility.h). It publishes,
 * sets window.btrcReady, and then hears what the test does through Chrome's
 * DevTools protocol: assistive actions and input-method text. Each action
 * changes the elements as an application would and publishes again. When
 * the test sets window.btrcDone it prints what it heard and exits. */
#include "WebAccessibility.h"

#include <emscripten.h>
#include <stdio.h>
#include <string.h>

enum { GROUP = 0, BUTTON = 1, CHECKBOX = 2, SLIDER = 5, TEXT = 6 };
enum { CHECKED = 8, FOCUSED = 2 };
enum { PRESS = 1, INCREMENT = 2, DECREMENT = 3, FOCUS = 4, CANCEL = 5 };

/* EM_JS, since EM_ASM needs a GNU dialect. */
EM_JS(int, probeDone, (void), { return window.btrcDone ? 1 : 0; });
EM_JS(void, probeReady, (void), { window.btrcReady = true; });

static int mirror;
static int input;
static int presses;
static double volume = 5.0;
static int muted;
static long long focused = -1;
static int cancelled;
static const char *status = "Ready";
static char typed[256];
static char log[1024];

static void publish(void) {
	btrcWebAccessibilityBegin(mirror);
	btrcWebAccessibilityAdd(mirror, 1, -1, GROUP, "Player", "", "", 0, 0, 360, 240, 0, 0, 0, 0);
	btrcWebAccessibilityAdd(mirror, 2, 1, BUTTON, "Play", "", "Starts playback", 20, 20, 100, 32, focused == 2 ? FOCUSED : 0, 0, 0, 0);
	btrcWebAccessibilityAdd(mirror, 3, 1, SLIDER, "Volume", "", "", 20, 62, 200, 24, 0, 0, 10, volume);
	btrcWebAccessibilityAdd(mirror, 4, 1, CHECKBOX, "Mute", "", "", 20, 96, 24, 24, muted ? CHECKED : 0, 0, 0, 0);
	btrcWebAccessibilityAdd(mirror, 5, 1, TEXT, "Status", status, "", 20, 130, 200, 20, 0, 0, 0, 0);
	btrcWebAccessibilityCommit(mirror);
}

static void heard(const char *line) {
	if (strlen(log) + strlen(line) + 4 >= sizeof log) { return; }
	if (log[0]) { strcat(log, " | "); }
	strcat(log, line);
}

static void tick(void) {
	int changed = 0;
	for (int action; (action = btrcWebAccessibilityTakeAction()) != 0;) {
		long long key = btrcWebAccessibilityTakenKey();
		char line[64];
		snprintf(line, sizeof line, "action %d on %lld", action, key);
		heard(line);
		if (key == 2 && action == PRESS) {
			presses++;
			status = "Playing";
			btrcWebAccessibilityAnnounce(mirror, "Status Playing", false);
		} else if (key == 3 && action == INCREMENT) {
			volume += 1.0;
		} else if (key == 3 && action == DECREMENT) {
			volume -= 1.0;
		} else if (key == 4 && action == PRESS) {
			muted = !muted;
		} else if (action == FOCUS) {
			focused = key;
		} else if (action == CANCEL) {
			cancelled = 1;
		}
		changed = 1;
	}
	if (changed) { publish(); }
	for (int kind; (kind = btrcWebTextInputTake()) != 0;) {
		const char *text = btrcWebTextInputTakenText();
		char line[160];
		if (kind == 1) {
			snprintf(line, sizeof line, "insert %s", text);
			if (strlen(typed) + strlen(text) < sizeof typed) { strcat(typed, text); }
		} else if (kind == 2) {
			snprintf(line, sizeof line, "compose %s %d %d", text, btrcWebTextInputTakenStart(), btrcWebTextInputTakenLength());
		} else {
			snprintf(line, sizeof line, "command %s", text);
		}
		heard(line);
	}
	if (probeDone()) {
		emscripten_cancel_main_loop();
		printf("HEARD %s\n", log);
		printf("STATE presses=%d volume=%g muted=%d focused=%lld cancelled=%d typed=%s\n", presses, volume, muted, focused, cancelled, typed);
		btrcWebTextInputClose(input);
		btrcWebAccessibilityClose(mirror);
		printf("BTRC_WEB_EXIT 0\n");
	}
}

int main(void) {
	mirror = btrcWebAccessibilityOpen(1);
	input = btrcWebTextInputOpen(1);
	if (!mirror || !input) {
		printf("no canvas to mirror\nBTRC_WEB_EXIT 1\n");
		return 1;
	}
	publish();
	printf("exposed %d\n", btrcWebAccessibilityExposedCount(mirror));
	btrcWebTextInputSetCaret(input, 40, 50, 2, 18);
	printf("text input %s\n", btrcWebTextInputActivate(input, true) ? "active" : "refused");
	probeReady();
	emscripten_set_main_loop(tick, 30, 0);
	return 0;
}
