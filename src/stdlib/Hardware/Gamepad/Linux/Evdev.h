#ifndef BTRC_STDLIB_GAMEPAD_EVDEV_H
#define BTRC_STDLIB_GAMEPAD_EVDEV_H

/* One adapter per evdev request the Linux gamepad provider makes. A file
 * descriptor comes from btrcEvdevOpen and belongs to its caller until
 * btrcEvdevClose.
 *
 * Nodes returns the names of the event nodes in /dev/input, one per line, as
 * malloc-owned text; NULL when the directory cannot be read. Open takes a
 * node's path and tries read-write first, which rumble needs, then
 * read-only; -1 when neither is permitted. Identity returns one field of EVIOCGID: 0 bus,
 * 1 vendor, 2 product, 3 version. Name returns malloc-owned text or NULL.
 * Bits copies the EVIOCGBIT bitmap of one event type and Keys the EVIOCGKEY
 * bitmap of held keys; both return the bytes filled or -1. Axis fills five
 * ints from EVIOCGABS: value, minimum, maximum, fuzz, flat; 0 on success.
 * Read drains pending input_events into 8-byte records (type and code as
 * little-endian 16-bit, value as little-endian 32-bit) and returns the bytes
 * written, 0 when nothing is pending, or -1 when the device is gone.
 * Grab sets or clears EVIOCGRAB; 1 on success. Rumble uploads an FF_RUMBLE
 * effect, replacing `effect` unless it is -1, plays it and returns its id,
 * or -1. Watch returns an inotify descriptor reporting nodes created,
 * removed or re-permissioned in /dev/input, or -1; WatchChanged drains it
 * and returns 1 when anything was reported. */
char *btrcEvdevNodes(void);
int btrcEvdevOpen(const char *path);
void btrcEvdevClose(int fd);
int btrcEvdevCanWrite(int fd);
int btrcEvdevIdentity(int fd, int field);
char *btrcEvdevName(int fd);
int btrcEvdevBits(int fd, int type, unsigned char *bits, int capacity);
int btrcEvdevProperties(int fd);
int btrcEvdevKeys(int fd, unsigned char *bits, int capacity);
int btrcEvdevAxis(int fd, int code, int *info);
int btrcEvdevRead(int fd, unsigned char *events, int capacity);
int btrcEvdevGrab(int fd, int grab);
int btrcEvdevRumble(int fd, int effect, int strong, int weak, int milliseconds);
int btrcEvdevRumbleStop(int fd, int effect);
int btrcEvdevWatch(void);
int btrcEvdevWatchChanged(int watch);

#endif
