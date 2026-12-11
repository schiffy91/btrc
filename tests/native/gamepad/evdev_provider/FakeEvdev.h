#ifndef BTRC_TEST_FAKE_EVDEV_H
#define BTRC_TEST_FAKE_EVDEV_H

/* A scripted stand-in for the Linux input layer. FakeEvdev.c implements
 * every function of the gamepad package's Linux/Evdev.h over the nodes made
 * here, so the Linux provider's own BTRC runs unchanged on any host. A node
 * is named as it would be in /dev/input, such as "event5".
 *
 * Reset forgets every node; `watch` says whether the directory watch works.
 * Plug adds a node: kind 0 is an Xbox 360 pad as xpad describes it, kind 1 a
 * keyboard. Unplug removes it; an open descriptor then reads as gone. Deny
 * makes opening fail, as before udev grants access. ReadOnly makes
 * read-write opening fail. Hold and Rest set a key or axis in the node's
 * state without queueing an event; Send queues one input_event and applies
 * it to the state. Grabbed, Opens and Rumble report what the provider did:
 * Rumble's field 0 is the strong magnitude, 1 the weak, 2 the length in
 * milliseconds, 3 whether an effect is playing, 4 how many uploads there
 * were. OpenNow counts descriptors not yet closed. */
void fakeEvdevReset(int watch);
void fakeEvdevPlug(const char *node, int kind, int vendor, int product);
void fakeEvdevUnplug(const char *node);
void fakeEvdevDeny(const char *node, int denied);
void fakeEvdevReadOnly(const char *node, int readOnly);
void fakeEvdevHold(const char *node, int code, int down);
void fakeEvdevRest(const char *node, int code, int value);
void fakeEvdevSend(const char *node, int type, int code, int value);
int fakeEvdevGrabbed(const char *node);
int fakeEvdevOpens(const char *node);
int fakeEvdevRumble(const char *node, int field);
int fakeEvdevOpenNow(void);

#endif
