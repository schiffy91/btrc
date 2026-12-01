#ifndef BTRC_STDLIB_NET_IPC_WIN32_SOCKET_H
#define BTRC_STDLIB_NET_IPC_WIN32_SOCKET_H
#include <stddef.h>

int btrcIpcClassifyErrno(int code);
int btrcIpcErrnoValue(int category);
int btrcIpcPathFits(const char *path);
unsigned long long btrcIpcCurrentUser(void);
int btrcIpcInspectPath(const char *path, int expectDir, unsigned long long user, unsigned long long *devOut, unsigned long long *inoOut, int *errOut);
int btrcIpcCheckPrivateSockIgnoreMode(const char *path, unsigned long long user, unsigned long long *devOut, unsigned long long *inoOut, int *errOut);
int btrcIpcUnlinkEndpoint(const char *path, unsigned long long user, unsigned long long dev, unsigned long long ino, int *errOut);
int btrcIpcCreateSocket(void);
int btrcIpcConnectStart(int fd, const char *path, int *errOut);
int btrcIpcFinishConnect(int fd, int *errOut);
int btrcIpcProbe(int fd, const char *path, int *errOut);
int btrcIpcBindAndSecure(int fd, const char *path, int backlog, unsigned long long user, unsigned long long *devOut, unsigned long long *inoOut, int *errOut);
int btrcIpcAccept(int fd, int *errOut);
int btrcIpcPollOne(int fd, int writing, int waitMillis, int *errOut);
int btrcIpcRecv(int fd, unsigned char *buffer, int length, int *errOut);
int btrcIpcSend(int fd, const unsigned char *buffer, int length, int *errOut);
void btrcIpcClose(int fd);

#endif
