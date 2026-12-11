#ifndef BTRC_TEST_SNAPSHOT_PADS_H
#define BTRC_TEST_SNAPSHOT_PADS_H

/* Stand-in controllers for the GameController provider's live test: snapshot
 * GCControllers this process creates, announces with the framework's own
 * connect and disconnect notifications, and moves by setting their elements.
 * Nothing leaves the process and no system input is injected. A handle
 * belongs to the test until btrcSnapshotPadFree. Buttons are GamepadButton
 * numbers 0 to 16. Stick 0 is the left stick, 1 the right, 2 the d-pad. */
long long btrcSnapshotPadNew(void);
void btrcSnapshotPadFree(long long pad);
void btrcSnapshotPadConnect(long long pad);
void btrcSnapshotPadDisconnect(long long pad);
int btrcSnapshotPadButton(long long pad, int button, float value);
void btrcSnapshotPadStick(long long pad, int stick, float x, float y);

#endif
