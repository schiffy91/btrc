#ifndef BTRC_SYSTEM_PROCESS_WIN32_H
#define BTRC_SYSTEM_PROCESS_WIN32_H

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

typedef struct BtrcWinPipeSessionStorage *BtrcWinPipeSession;

/* Resolves executable path using cwd, PATH overrides/unsets, and PATHEXT.
 * Returns a heap-allocated UTF-8 string (freed by caller) or NULL if not found. */
char *btrcWinFindExecutable(
    const char *executable,
    const char *cwd,
    char **envOverrides,
    int envCount,
    char **envUnsets,
    int unsetCount);

/* PipeProcess session primitives over anonymous pipes + CreateProcessW + JobObject. */
BtrcWinPipeSession btrcWinPipeOpen(
    const char *executable,
    char **argv,
    int argc,
    const char *errorLog,
    const char *cwd,
    char **envOverrides,
    int envCount,
    char **envUnsets,
    int unsetCount,
    int *errorCodeOut);

int btrcWinPipePid(BtrcWinPipeSession session);
int btrcWinPipeWrite(BtrcWinPipeSession session, const char *data, int length);
/* Returns >0 byte count read, 0 on EOF, -1 on timeout, -2 on error. */
int btrcWinPipeRead(BtrcWinPipeSession session, int timeoutMs);
int btrcWinPipeReadLength(BtrcWinPipeSession session);
const unsigned char *btrcWinPipeReadBytes(BtrcWinPipeSession session);
void btrcWinPipeCloseInput(BtrcWinPipeSession session);
/* Returns >=0 exit code, -2 on timeout, -1 on error. */
int btrcWinPipeWait(BtrcWinPipeSession session, int timeoutMs);
void btrcWinPipeKill(BtrcWinPipeSession session);
void btrcWinPipeClose(BtrcWinPipeSession session);
void btrcWinPipeRelease(BtrcWinPipeSession session);

/* BackgroundProcess primitives over CreateProcessW + JobObject + WaitForSingleObject. */
int btrcWinBgStart(
    const char *executable,
    char **argv,
    int argc,
    const char *cwd,
    char **envOverrides,
    int envCount,
    char **envUnsets,
    int unsetCount,
    int stdoutMode,
    int stderrMode,
    int stdinMode,
    int *errorCodeOut);

/* Returns 1 if reaped (*rawStatusOut set), 0 if still running, -1 on error. */
int btrcWinBgReap(int childPid, int blocking, int *rawStatusOut);
/* kind: 0 = terminate (exit 143), 1 = kill (exit 137). Returns 1 on success, 0 on failure. */
int btrcWinBgSignal(int childPid, int kind);
void btrcWinBgKillAndReap(int childPid);

#endif
