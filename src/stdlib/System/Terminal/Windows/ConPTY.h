#ifndef BTRC_TERMINAL_WINDOWS_CONPTY_H
#define BTRC_TERMINAL_WINDOWS_CONPTY_H

/* Plain C11 ABI for Windows ConPTY matching Unix/PTY.h. */
typedef struct BtrcPTYStorage *BtrcPTY;

BtrcPTY ptyCreate(void);
void ptyRelease(BtrcPTY session);
int ptyAppend(BtrcPTY session, const char *value, int environment);
int ptyStart(BtrcPTY session, const char *executable);
int ptyRead(BtrcPTY session, int milliseconds);
const void *ptyOutput(BtrcPTY session);
int ptyOutputLength(BtrcPTY session);
int ptyWrite(BtrcPTY session, const void *bytes, int length, int offset, int milliseconds);
int ptyEchoDisabled(BtrcPTY session);
int ptyWait(BtrcPTY session);
int ptyResize(BtrcPTY session, int columns, int rows);

#endif
