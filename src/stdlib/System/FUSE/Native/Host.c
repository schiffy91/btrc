#include "Host.h"
#ifdef _WIN32
#include "../../../Net/Sockets/Windows/Win32Sockets.h"
static int openPipe(int pair[2]) {
    if (!btrcWinSocketPair(btrcWinSocketDefaultRegistry(), &pair[0], &pair[1]))
        return 0;
    errno = btrcWinSocketLastErrno();
    return -1;
}
static int readSignal(int token, char *bytes, int length) {
    int count = 0;
    if (!btrcWinSocketReceive(btrcWinSocketDefaultRegistry(), token, bytes, length, &count))
        return count;
    errno = EIO;
    return -1;
}
static int writeSignal(int token, const char *bytes, int length) {
    int count = 0;
    if (!btrcWinSocketSend(btrcWinSocketDefaultRegistry(), token, (char *)bytes, length, &count))
        return count;
    errno = EIO;
    return -1;
}
static void closeSignal(int token) { btrcWinSocketClose(btrcWinSocketDefaultRegistry(), token); }
#else
#include <fcntl.h>
#include <unistd.h>
static int openPipe(int fds[2]) {
    if (pipe(fds) != 0)
        return -1;
    if (fcntl(fds[0], F_SETFD, FD_CLOEXEC) || fcntl(fds[1], F_SETFD, FD_CLOEXEC)) {
        int saved = errno;
        close(fds[0]);
        close(fds[1]);
        errno = saved;
        return -1;
    }
    return 0;
}
#define readSignal read
#define writeSignal write
#define closeSignal close
#endif

struct BtrcFSCall {
    struct BtrcFSCall *queueNext, *pendingNext;
    const BtrcFSRequest *request;
    BtrcFSResult *result;
    long id;
    int error, complete, allocated;
};
BtrcFSHost btrcFSCreate(int *status) {
    BtrcFSHost host = calloc(1, sizeof(*host));
    if (!host) {
        *status = ENOMEM;
        return NULL;
    }
    *status = pthread_mutex_init(&host->mutex, NULL);
    if (*status) {
        free(host);
        return NULL;
    }
    *status = pthread_cond_init(&host->changed, NULL);
    if (*status) {
        pthread_mutex_destroy(&host->mutex);
        free(host);
        return NULL;
    }
    if (openPipe(host->signal)) {
        *status = errno;
        pthread_cond_destroy(&host->changed);
        pthread_mutex_destroy(&host->mutex);
        free(host);
        return NULL;
    }
    host->next = 1;
    return host;
}
int btrcFSOpen(BtrcFSHost host, const char *directory, const char *name, int writable, int links, int xattrs,
               int allowOthers, int permissions, int uid, int gid) {
    if (!directory || !*directory || !name || !*name || strlen(name) > 90)
        return EINVAL;
    return btrcFSPlatformOpen(host, directory, name, writable, links, xattrs, allowOthers, permissions, uid, gid);
}
int btrcFSHandle(BtrcFSHost host) { return host && !host->closed ? host->signal[0] : -1; }
int btrcFSDispatch(BtrcFSHost host, const BtrcFSRequest *request, BtrcFSResult *result) {
    memset(result, 0, sizeof(*result));
    struct BtrcFSCall call = {.request = request, .result = result};
    pthread_mutex_lock(&host->mutex);
    if (host->closing || host->next == LONG_MAX) {
        int error = host->closing ? ENOTCONN : EOVERFLOW;
        pthread_mutex_unlock(&host->mutex);
        return error;
    }
    call.id = host->next++;
    if (host->last)
        host->last->queueNext = &call;
    else {
        int written;
        do {
            written = (int)writeSignal(host->signal[1], "r", 1);
        } while (written < 0 && errno == EINTR);
        if (written != 1) {
            int error = errno;
            pthread_mutex_unlock(&host->mutex);
            return error ? error : EIO;
        }
        host->first = &call;
    }
    host->last = &call;
    call.pendingNext = host->pending;
    host->pending = &call;
    pthread_cond_broadcast(&host->changed);
    while (!host->closing && !call.complete)
        pthread_cond_wait(&host->changed, &host->mutex);
    struct BtrcFSCall **link = &host->pending;
    while (*link != &call)
        link = &(*link)->pendingNext;
    *link = call.pendingNext;
    int error = call.complete ? call.error : ENOTCONN;
    pthread_cond_broadcast(&host->changed);
    pthread_mutex_unlock(&host->mutex);
    if (error) {
        free(result->data);
        result->data = NULL;
        result->size = 0;
    }
    return error;
}
void btrcFSStarted(BtrcFSHost host, int error) {
    pthread_mutex_lock(&host->mutex);
    host->mountError = error;
    host->opening = 0;
    pthread_cond_broadcast(&host->changed);
    pthread_mutex_unlock(&host->mutex);
}
void btrcFSDisconnected(BtrcFSHost host) {
    pthread_mutex_lock(&host->mutex);
    if (!host->disconnected) {
        host->disconnected = 1;
        int n;
        do {
            n = (int)writeSignal(host->signal[1], "x", 1);
        } while (n < 0 && errno == EINTR);
        pthread_cond_broadcast(&host->changed);
    }
    pthread_mutex_unlock(&host->mutex);
}
int btrcFSStartStatus(BtrcFSHost host) {
    pthread_mutex_lock(&host->mutex);
    int e = host->mountError;
    pthread_mutex_unlock(&host->mutex);
    return e;
}
long btrcFSNext(BtrcFSHost host, BtrcFSRequest *request, int opening) {
    if (!host || !request)
        return 0;
    pthread_mutex_lock(&host->mutex);
    while (!host->closing && !host->disconnected && !host->first && (!opening || host->opening))
        pthread_cond_wait(&host->changed, &host->mutex);
    long id = 0;
    if (!host->closing && !host->disconnected && host->first && (!opening || host->opening)) {
        struct BtrcFSCall *call = host->first;
        host->first = call->queueNext;
        if (!host->first) {
            host->last = NULL;
            char signal;
            int count;
            do {
                count = (int)readSignal(host->signal[0], &signal, 1);
            } while (count < 0 && errno == EINTR);
        }
        *request = *call->request;
        id = call->id;
    }
    pthread_mutex_unlock(&host->mutex);
    return id;
}
static struct BtrcFSCall *pending(BtrcFSHost host, long id) {
    for (struct BtrcFSCall *c = host->pending; c; c = c->pendingNext)
        if (c->id == id && !c->complete)
            return c;
    return NULL;
}
void btrcFSFinish(BtrcFSHost host, long id, int error, const BtrcFSReply *reply, const void *data, int size) {
    if (!host)
        return;
    pthread_mutex_lock(&host->mutex);
    struct BtrcFSCall *call = pending(host, id);
    if (call) {
        call->error = call->error ? call->error : error;
        if (reply)
            call->result->reply = *reply;
        if (!call->error && size) {
            if (!data || size < 0 || size > BtrcFSMaxData || call->result->data)
                call->error = EINVAL;
            else if (!(call->result->data = malloc((size_t)size)))
                call->error = ENOMEM;
            else {
                memcpy(call->result->data, data, (size_t)size);
                call->result->size = size;
            }
        }
        call->complete = 1;
        pthread_cond_broadcast(&host->changed);
    }
    pthread_mutex_unlock(&host->mutex);
}
int btrcFSListItem(BtrcFSHost host, long id, const char *name, long node, int kind, long next) {
    if (!host || !name)
        return 0;
    pthread_mutex_lock(&host->mutex);
    struct BtrcFSCall *c = pending(host, id);
    int added = 0;
    if (c && !c->error) {
        int size = c->result->size;
        if (!*name || strlen(name) >= BtrcFSMaxName || !next)
            c->error = EINVAL;
        else if (size <= BtrcFSMaxData - (int)sizeof(BtrcFSDirEntry)) {
            int need = size + (int)sizeof(BtrcFSDirEntry);
            if (need > c->allocated) {
                int grown = c->allocated ? c->allocated * 2 : (int)sizeof(BtrcFSDirEntry) * 8;
                if (grown > BtrcFSMaxData)
                    grown = BtrcFSMaxData;
                void *data = realloc(c->result->data, (size_t)grown);
                if (!data)
                    c->error = ENOMEM;
                else {
                    c->result->data = data;
                    c->allocated = grown;
                }
            }
            if (!c->error) {
                BtrcFSDirEntry row = {.node = node, .kind = kind, .next = next};
                strcpy(row.name, name);
                memcpy(c->result->data + size, &row, sizeof(row));
                c->result->size = need;
                added = 1;
            }
        }
    }
    pthread_mutex_unlock(&host->mutex);
    return added;
}
int btrcFSUnmount(BtrcFSHost host) {
    if (!host || host->closed)
        return 0;
    pthread_mutex_lock(&host->mutex);
    host->closing = 1;
    host->first = host->last = NULL;
    pthread_cond_broadcast(&host->changed);
    pthread_mutex_unlock(&host->mutex);
    int error = btrcFSPlatformClose(host);
    if (!error) {
        pthread_mutex_lock(&host->mutex);
        while (host->pending)
            pthread_cond_wait(&host->changed, &host->mutex);
        host->closed = 1;
        pthread_mutex_unlock(&host->mutex);
    }
    return error;
}
void btrcFSRelease(BtrcFSHost host) {
    if (!host || btrcFSUnmount(host))
        return;
    closeSignal(host->signal[0]);
    closeSignal(host->signal[1]);
    pthread_cond_destroy(&host->changed);
    pthread_mutex_destroy(&host->mutex);
    free(host);
}
