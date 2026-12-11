#ifndef BTRC_WEB_MIDI_H
#define BTRC_WEB_MIDI_H

/* What the page's JavaScript calls back into. The scratch buffer carries the
 * bytes of one incoming message, or one piece of a long one. */
unsigned char *btrcWebMidiScratch(void);
int btrcWebMidiScratchSize(void);
void btrcWebMidiDeliverFromJs(int handle, int length, double milliseconds);

/* A build that is not Emscripten has no browser, so the same file carries a
 * model of one for the host tests: these calls are its controls. */
enum {
    BTRC_WEB_MIDI_IDLE,
    BTRC_WEB_MIDI_PENDING,
    BTRC_WEB_MIDI_GRANTED,
    BTRC_WEB_MIDI_DENIED,
    BTRC_WEB_MIDI_ABSENT
};
void btrcWebMidiTestReset(void);
/* The state the next permission request settles in. */
void btrcWebMidiTestAnswer(int state);
void btrcWebMidiTestAllowSysex(int allowed);
int btrcWebMidiTestAddPort(const char *id, const char *name, const char *manufacturer, int input);
int btrcWebMidiTestRemovePort(const char *id);
/* The browser's `midimessage` event for an open input. */
int btrcWebMidiTestReceive(const char *id, const unsigned char *bytes, int length, double milliseconds);
/* Takes the bytes of the oldest `send` call an output received; -1 when none. */
int btrcWebMidiTestSent(const char *id, unsigned char *bytes, int size);
void btrcWebMidiTestSetNow(double milliseconds);
#endif
