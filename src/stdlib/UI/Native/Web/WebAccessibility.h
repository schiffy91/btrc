#ifndef BTRC_WEB_ACCESSIBILITY_H
#define BTRC_WEB_ACCESSIBILITY_H
/* Drawn views in the browser: an ARIA mirror of a canvas's elements, and a
 * hidden textarea that takes the input method's text for it.
 *
 * A mirror is a transparent element placed over the canvas, holding one
 * element per drawn element with its ARIA role, name (aria-label), value
 * (aria-valuenow, aria-checked or text) and states, at the drawn frame, so
 * the browser's accessibility tree and screen readers find them. A screen
 * reader acts on them as on any page element: a click presses, the arrow
 * keys step a slider, focus focuses and Escape cancels. Those actions wait
 * in a queue that btrcWebAccessibilityTakeAction empties, and each wakes the
 * application (BTRC_WEB_DOM_EVENT_WAKE).
 *
 * A text input is a transparent textarea kept at the drawn caret. While it
 * has focus, the browser's input method composes into it; its composition
 * events, input events and editing keys wait in a queue that
 * btrcWebTextInputTake empties, as committed text, the composition, or an
 * AppKit-style command name such as "deleteBackward:".
 *
 * Coordinates are CSS pixels from the canvas's top left. Strings returned
 * stay valid until the next call of the same function. Main thread only. */

#include <stdbool.h>

int btrcWebAccessibilityOpen(int elementId);
void btrcWebAccessibilityBegin(int mirror);
void btrcWebAccessibilityAdd(int mirror, long long key, long long parent, int role, const char *label, const char *value, const char *hint,
	double x, double y, double width, double height, unsigned int state, double minimum, double maximum, double current);
void btrcWebAccessibilityCommit(int mirror);
void btrcWebAccessibilityAnnounce(int mirror, const char *text, bool assertive);
void btrcWebAccessibilityClose(int mirror);

/* What the page exposes: elements in document order. */
int btrcWebAccessibilityExposedCount(int mirror);
bool btrcWebAccessibilityRead(int mirror, int index);
const char *btrcWebAccessibilityReadRole(void);
const char *btrcWebAccessibilityReadLabel(void);
const char *btrcWebAccessibilityReadValue(void);
int btrcWebAccessibilityReadDepth(void);
bool btrcWebAccessibilityReadEnabled(void);
bool btrcWebAccessibilityReadFocused(void);
double btrcWebAccessibilityReadX(void);
double btrcWebAccessibilityReadY(void);
double btrcWebAccessibilityReadWidth(void);
double btrcWebAccessibilityReadHeight(void);
/* Acts on an exposed element through the DOM event a screen reader causes. */
bool btrcWebAccessibilityPerform(int mirror, int index, int action);
long long btrcWebAccessibilityKeyAt(int mirror, double x, double y);

/* The oldest waiting action (AccessibleAction), or 0 when none waits. */
int btrcWebAccessibilityTakeAction(void);
int btrcWebAccessibilityTakenMirror(void);
long long btrcWebAccessibilityTakenKey(void);

int btrcWebTextInputOpen(int elementId);
bool btrcWebTextInputActivate(int input, bool active);
bool btrcWebTextInputIsActive(int input);
void btrcWebTextInputSetCaret(int input, double x, double y, double width, double height);
void btrcWebTextInputClose(int input);
/* Drive the textarea with the events the input method and keys cause. */
bool btrcWebTextInputDeliverText(int input, const char *text);
bool btrcWebTextInputDeliverComposition(int input, const char *text, int start, int length);
bool btrcWebTextInputDeliverCommand(int input, const char *name);
bool btrcWebTextInputDeliverKey(int input, const char *characters, int keyCode);
/* The textarea's rectangle in the page: 0 x, 1 y, 2 width, 3 height. */
double btrcWebTextInputCaret(int input, int component);

/* The oldest waiting report: 1 committed text, 2 the composition, 3 a
 * command; 0 when none waits. */
int btrcWebTextInputTake(void);
int btrcWebTextInputTakenInput(void);
const char *btrcWebTextInputTakenText(void);
int btrcWebTextInputTakenStart(void);
int btrcWebTextInputTakenLength(void);

#endif
