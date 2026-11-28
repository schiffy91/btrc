#ifndef BTRC_USERSPACE_HOST_H
#define BTRC_USERSPACE_HOST_H
#include "Requests.h"
#include <errno.h>
#include <limits.h>
#include <pthread.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
enum { BtrcFSMaxData = 1048576, BtrcFSMaxName = 1024 };
typedef struct BtrcFSDirEntry {
    long node, next;
    int kind;
    char name[BtrcFSMaxName];
} BtrcFSDirEntry;
typedef struct BtrcFSResult {
    BtrcFSReply reply;
    unsigned char *data;
    int size;
} BtrcFSResult;
struct BtrcFSHostState {
    pthread_mutex_t mutex;
    pthread_cond_t changed;
    struct BtrcFSCall *first, *last, *pending;
    long next;
    int signal[2], closing, closed, opening, mountError, disconnected;
    struct BtrcFSPlatform *platform;
};
void btrcFSStarted(BtrcFSHost host, int error);
void btrcFSDisconnected(BtrcFSHost host);
int btrcFSDispatch(BtrcFSHost host, const BtrcFSRequest *request, BtrcFSResult *result);
int btrcFSPlatformOpen(BtrcFSHost host, const char *directory, const char *name, int writable, int links, int xattrs,
                       int allowOthers, int permissions, int uid, int gid);
int btrcFSPlatformClose(BtrcFSHost host);
#endif
