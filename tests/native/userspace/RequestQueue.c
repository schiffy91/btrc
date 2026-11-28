#include "../../../src/stdlib/System/FUSE/Native/Host.h"
#include <assert.h>
#include <poll.h>
struct Worker {
    BtrcFSHost host;
    long node;
    int status;
    BtrcFSResult result;
};
static void *call(void *arg) {
    struct Worker *w = arg;
    BtrcFSRequest request = {.operation = BTRC_FS_READ, .node = w->node, .amount = 1};
    w->status = btrcFSDispatch(w->host, &request, &w->result);
    return NULL;
}
static void ready(BtrcFSHost host, int expected) {
    struct pollfd fd = {.fd = btrcFSHandle(host), .events = POLLIN};
    assert(poll(&fd, 1, expected ? 3000 : 0) == expected);
}
int btrcFSPlatformOpen(BtrcFSHost host, const char *directory, const char *name, int writable, int links, int xattrs,
                       int others, int permissions, int uid, int gid) {
    (void)host;
    (void)directory;
    (void)name;
    (void)writable;
    (void)links;
    (void)xattrs;
    (void)others;
    (void)permissions;
    (void)uid;
    (void)gid;
    return 0;
}
int btrcFSPlatformClose(BtrcFSHost host) {
    (void)host;
    return 0;
}
int main(void) {
    int status = 0;
    BtrcFSHost host = btrcFSCreate(&status);
    assert(host && !status);
    struct Worker first = {.host = host, .node = 8}, second = {.host = host, .node = 17};
    pthread_t a, b;
    BtrcFSRequest req;
    assert(!pthread_create(&a, NULL, call, &first));
    ready(host, 1);
    long earlier = btrcFSNext(host, &req, 0);
    assert(earlier > 0 && req.node == 8);
    ready(host, 0);
    assert(!pthread_create(&b, NULL, call, &second));
    ready(host, 1);
    long later = btrcFSNext(host, &req, 0);
    assert(later > earlier && req.node == 17);
    btrcFSFinish(host, later, 0, NULL, "b", 1);
    assert(!pthread_join(b, NULL));
    assert(!second.status && second.result.size == 1 && second.result.data[0] == 'b');
    free(second.result.data);
    btrcFSFinish(host, earlier, 0, NULL, "a", 1);
    assert(!pthread_join(a, NULL));
    assert(!first.status && first.result.size == 1 && first.result.data[0] == 'a');
    free(first.result.data);
    assert(!pthread_create(&a, NULL, call, &first));
    ready(host, 1);
    assert(!btrcFSUnmount(host));
    assert(!pthread_join(a, NULL));
    assert(first.status == ENOTCONN);
    btrcFSRelease(host);
    return 0;
}
