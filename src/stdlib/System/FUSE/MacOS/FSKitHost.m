#import <Foundation/Foundation.h>
/* FSKit is loaded at runtime so macOS 14 applications can still query availability
 * and so the host program can be built with SDKs predating FSKit. */
@protocol BtrcInstalledModule <NSObject>
@property(readonly, getter=isEnabled) BOOL enabled;
@property(readonly) NSString *bundleIdentifier;
@end
@protocol BtrcFSKitClient <NSObject>
+ (instancetype)sharedInstance;
- (void)fetchInstalledExtensionsWithCompletionHandler:(void (^)(NSArray<id<BtrcInstalledModule>> *, NSError *))handler;
@end
#include "Session.h"
#include <fcntl.h>
#include <poll.h>
#include <stdatomic.h>
#include <sys/mount.h>
#include <sys/stat.h>
#include <uuid/uuid.h>
struct BtrcFSPlatform {
    BtrcFSKitResource resource;
    int listener, mounted, hasServer, hasMounter;
    atomic_bool stop;
    pthread_t server, mounter;
    dispatch_group_t connections;
    char *directory, *source, *device;
    char temporary[PATH_MAX];
    fsid_t fsid;
};
int btrcFSSupported(void) {
    if (@available(macOS 15.4, *)) {
        @autoreleasepool {
            if (![[NSBundle bundleWithPath:@"/System/Library/Frameworks/FSKit.framework"] load])
                return 0;
            Class<BtrcFSKitClient> clientClass = NSClassFromString(@"FSClient");
            id<BtrcFSKitClient> client = [clientClass sharedInstance];
            if (!client)
                return 0;
            dispatch_semaphore_t ready = dispatch_semaphore_create(0);
            __block int enabled = 0;
            [client fetchInstalledExtensionsWithCompletionHandler:^(NSArray<id<BtrcInstalledModule>> *modules,
                                                                    NSError *error) {
              (void)error;
              for (id<BtrcInstalledModule> module in modules)
                  if (module.enabled && [module.bundleIdentifier isEqualToString:@"org.btrc.Userspace.FSKit"])
                      enabled = 1;
              dispatch_semaphore_signal(ready);
            }];
            dispatch_semaphore_wait(ready, DISPATCH_TIME_FOREVER);
            dispatch_release(ready);
            return enabled;
        }
    }
    return 0;
}
static int command(NSString *program, NSArray *arguments, NSData **output) {
    NSTask *task = [[[NSTask alloc] init] autorelease];
    task.executableURL = [NSURL fileURLWithPath:program];
    task.arguments = arguments;
    NSPipe *pipe = output ? [NSPipe pipe] : nil;
    task.standardOutput = pipe ? pipe : [NSFileHandle fileHandleWithNullDevice];
    task.standardInput = [NSFileHandle fileHandleWithNullDevice];
    NSError *error = nil;
    if (![task launchAndReturnError:&error])
        return [error.domain isEqualToString:NSPOSIXErrorDomain] ? (int)error.code : EIO;
    if (pipe)
        *output = [pipe.fileHandleForReading readDataToEndOfFile];
    [task waitUntilExit];
    return task.terminationStatus ? EIO : 0;
}
static int writeResource(struct BtrcFSPlatform *p, int block) {
    NSString *tmp = NSTemporaryDirectory();
    if (!tmp)
        return EIO;
    const char *template = [[tmp stringByAppendingPathComponent:@"btrc-fskit.XXXXXX"] fileSystemRepresentation];
    if (strlcpy(p->temporary, template, sizeof(p->temporary)) >= sizeof(p->temporary))
        return ENAMETOOLONG;
    if (!mkdtemp(p->temporary)) {
        p->temporary[0] = 0;
        return errno;
    }
    NSString *path = [[NSString stringWithUTF8String:p->temporary]
        stringByAppendingPathComponent:block ? @"session.img" : @"session"];
    p->source = strdup(path.fileSystemRepresentation);
    if (!p->source)
        return ENOMEM;
    int fd = open(p->source, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (fd < 0)
        return errno;
    int e = 0;
    ssize_t n = write(fd, &p->resource, sizeof(p->resource));
    if (n != (ssize_t)sizeof(p->resource))
        e = n < 0 ? errno : EIO;
    if (!e && block && ftruncate(fd, 1024 * 1024))
        e = errno;
    if (close(fd) && !e)
        e = errno;
    if (e || !block)
        return e;
    NSData *data = nil;
    e = command(@"/usr/bin/hdiutil",
                @[
                    @"attach", @"-nomount", @"-nobrowse", @"-noverify", @"-imagekey", @"diskimage-class=CRawDiskImage",
                    @"-plist", path
                ],
                &data);
    if (e)
        return e;
    NSDictionary *plist = [NSPropertyListSerialization propertyListWithData:data options:0 format:NULL error:NULL];
    for (NSDictionary *entity in plist[@"system-entities"]) {
        NSString *dev = entity[@"dev-entry"];
        if (![dev isKindOfClass:NSString.class] || ![dev hasPrefix:@"/dev/disk"])
            continue;
        const char *d = dev.fileSystemRepresentation;
        const char *number = d + 9;
        if (*number && strspn(number, "0123456789") == strlen(number)) {
            p->device = strdup(d);
            return p->device ? 0 : ENOMEM;
        }
    }
    return EIO;
}
static void connection(BtrcFSHost host, int sock) {
    int yes = 1;
    setsockopt(sock, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes));
    struct timeval deadline = {.tv_sec = 5};
    setsockopt(sock, SOL_SOCKET, SO_RCVTIMEO, &deadline, sizeof(deadline));
    setsockopt(sock, SOL_SOCKET, SO_SNDTIMEO, &deadline, sizeof(deadline));
    BtrcFSKitResource *resource = &host->platform->resource;
    BtrcFSKitRequest wire;
    char name[BtrcFSMaxName], other[BtrcFSMaxName];
    if (btrcFSKitAuthenticate(sock, resource, 1) || btrcFSKitTransfer(sock, &wire, sizeof(wire), 0) ||
        wire.nameSize >= sizeof(name) || wire.otherSize >= sizeof(other) || wire.dataSize > BtrcFSMaxData)
        return;
    if (wire.amount < 0 || wire.amount > BtrcFSMaxData ||
        ((wire.operation == BTRC_FS_WRITE || wire.operation == BTRC_FS_SET_XATTR) &&
         wire.dataSize != (unsigned)wire.amount))
        return;
    unsigned char *bytes = wire.dataSize ? malloc(wire.dataSize) : NULL;
    if (wire.dataSize && !bytes)
        return;
    int e = btrcFSKitTransfer(sock, name, wire.nameSize, 0);
    if (!e)
        e = btrcFSKitTransfer(sock, other, wire.otherSize, 0);
    if (!e)
        e = btrcFSKitTransfer(sock, bytes, wire.dataSize, 0);
    name[wire.nameSize] = 0;
    other[wire.otherSize] = 0;
    BtrcFSResult result = {0};
    if (!e && wire.operation == BtrcFSKitDetach)
        btrcFSDisconnected(host);
    else if (!e) {
        BtrcFSRequest request = {.operation = wire.operation,
                                 .node = wire.node,
                                 .otherNode = wire.otherNode,
                                 .handle = wire.handle,
                                 .offset = wire.offset,
                                 .count = wire.count,
                                 .flags = wire.flags,
                                 .mode = wire.mode,
                                 .amount = wire.amount,
                                 .user = resource->allowOthers ? -1 : resource->uid,
                                 .group = resource->allowOthers ? -1 : resource->gid,
                                 .process = -1,
                                 .name = name,
                                 .otherName = other,
                                 .bytes = bytes,
                                 .attributes = wire.attributes};
        e = btrcFSDispatch(host, &request, &result);
    }
    BtrcFSKitReply reply = {.reply = result.reply, .error = e, .size = result.size};
    if (!btrcFSKitTransfer(sock, &reply, sizeof(reply), 1) && !e)
        btrcFSKitTransfer(sock, result.data, result.size, 1);
    free(bytes);
    free(result.data);
}
static void *serve(void *arg) {
    BtrcFSHost host = arg;
    struct BtrcFSPlatform *p = host->platform;
    dispatch_semaphore_t slots = dispatch_semaphore_create(64);
    for (;;) {
        if (atomic_load(&p->stop))
            break;
        struct pollfd waiting = {.fd = p->listener, .events = POLLIN};
        int ready = poll(&waiting, 1, 100);
        if (ready < 0 && errno != EINTR)
            break;
        if (ready <= 0)
            continue;
        dispatch_semaphore_wait(slots, DISPATCH_TIME_FOREVER);
        int s = accept(p->listener, NULL, NULL);
        if (s < 0) {
            dispatch_semaphore_signal(slots);
            if (errno == EINTR)
                continue;
            break;
        }
        fcntl(s, F_SETFD, FD_CLOEXEC);
        dispatch_group_async(p->connections, dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), ^{
          connection(host, s);
          close(s);
          dispatch_semaphore_signal(slots);
        });
    }
    dispatch_group_wait(p->connections, DISPATCH_TIME_FOREVER);
    dispatch_release(slots);
    return NULL;
}
static void *mountVolume(void *arg) {
    @autoreleasepool {
        BtrcFSHost host = arg;
        struct BtrcFSPlatform *p = host->platform;
        NSString *source = [NSString stringWithUTF8String:p->device ? p->device : p->temporary];
        NSString *directory = [NSString stringWithUTF8String:p->directory];
        NSString *flags = p->resource.writable ? @"nosuid,nodev,nobrowse" : @"nosuid,nodev,nobrowse,rdonly";
        int e = command(@"/sbin/mount", @[ @"-t", @"btrcfs", @"-o", flags, source, directory ], NULL);
        if (!e) {
            struct statfs mounted;
            if (statfs(p->directory, &mounted) != 0)
                e = errno;
            else if (strcmp(mounted.f_mntonname, p->directory))
                e = EIO;
            else {
                p->fsid = mounted.f_fsid;
                p->mounted = 1;
            }
        }
        btrcFSStarted(host, e);
        return NULL;
    }
}
int btrcFSPlatformOpen(BtrcFSHost host, const char *directory, const char *name, int writable, int links, int xattrs,
                       int others, int permissions, int uid, int gid) {
    @autoreleasepool {
        if (!permissions && !others) {
            if (@available(macOS 27.0, *)) {
            } else
                return ENOTSUP;
        }
        if (!btrcFSSupported())
            return ENODEV;
        struct BtrcFSPlatform *p = calloc(1, sizeof(*p));
        if (!p)
            return ENOMEM;
        host->platform = p;
        p->listener = -1;
        atomic_init(&p->stop, 0);
        p->directory = realpath(directory, NULL);
        if (!p->directory)
            return errno;
        struct stat st;
        if (stat(p->directory, &st))
            return errno;
        if (!S_ISDIR(st.st_mode))
            return ENOTDIR;
        p->connections = dispatch_group_create();
        BtrcFSKitResource *r = &p->resource;
        strcpy(r->magic, BTRC_FSKIT_MAGIC);
        uuid_generate_random(r->uuid);
        arc4random_buf(r->secret, sizeof(r->secret));
        strcpy(r->name, name);
        r->writable = writable;
        r->links = links;
        r->xattrs = xattrs;
        r->allowOthers = others;
        r->kernelPermissions = permissions;
        r->uid = uid < 0 ? (int)getuid() : uid;
        r->gid = gid < 0 ? (int)getgid() : gid;
        struct sockaddr_in address = {
            .sin_len = sizeof(address), .sin_family = AF_INET, .sin_addr = {htonl(INADDR_LOOPBACK)}};
        p->listener = socket(AF_INET, SOCK_STREAM, 0);
        if (p->listener < 0)
            return errno;
        fcntl(p->listener, F_SETFD, FD_CLOEXEC);
        if (bind(p->listener, (struct sockaddr *)&address, sizeof(address)) || listen(p->listener, 64))
            return errno;
        socklen_t size = sizeof(address);
        if (getsockname(p->listener, (struct sockaddr *)&address, &size))
            return errno;
        r->port = address.sin_port;
        int block = 1;
        if (@available(macOS 26.0, *))
            block = 0;
        int e = writeResource(p, block);
        if (e)
            return e;
        e = pthread_create(&p->server, NULL, serve, host);
        if (e)
            return e;
        p->hasServer = 1;
        host->opening = 1;
        e = pthread_create(&p->mounter, NULL, mountVolume, host);
        if (e) {
            host->opening = 0;
            return e;
        }
        p->hasMounter = 1;
        return 0;
    }
}
static int detachOwnImage(struct BtrcFSPlatform *p) {
    if (!p->device)
        return 0;
    NSData *data = nil;
    int e = command(@"/usr/bin/hdiutil", @[ @"info", @"-plist" ], &data);
    if (e)
        return e;
    NSDictionary *info = [NSPropertyListSerialization propertyListWithData:data options:0 format:NULL error:NULL];
    if (![info[@"images"] isKindOfClass:NSArray.class])
        return EIO;
    NSString *image = [NSString stringWithUTF8String:p->source], *device = [NSString stringWithUTF8String:p->device];
    for (NSDictionary *entry in info[@"images"])
        if ([entry[@"image-path"] isEqualToString:image])
            for (NSDictionary *entity in entry[@"system-entities"])
                if ([entity[@"dev-entry"] isEqualToString:device])
                    return command(@"/usr/bin/hdiutil", @[ @"detach", device ], NULL);
    return 0;
}
static int unmountOwnVolume(struct BtrcFSPlatform *p, int flags) {
    if (p->mounted) {
        struct statfs *rows = NULL;
        int count = getmntinfo(&rows, MNT_NOWAIT);
        if (!count)
            return errno ? errno : EIO;
        for (int i = 0; i < count; i++)
            if (!strcmp(rows[i].f_mntonname, p->directory) && !memcmp(&rows[i].f_fsid, &p->fsid, sizeof(p->fsid))) {
                if (unmount(p->directory, flags) != 0 && errno != ENOENT && errno != EINVAL)
                    return errno;
                break;
            }
        p->mounted = 0;
    }
    return 0;
}
static void *unmountVolume(void *arg) {
    BtrcFSHost host = arg;
    int e = unmountOwnVolume(host->platform, 0);
    btrcFSStarted(host, e);
    return NULL;
}
int btrcFSBeginUnmount(BtrcFSHost host) {
    struct BtrcFSPlatform *p = host->platform;
    if (p && p->hasMounter) {
        pthread_join(p->mounter, NULL);
        p->hasMounter = 0;
    }
    btrcFSStarted(host, 0);
    if (!p || !p->mounted)
        return 0;
    pthread_mutex_lock(&host->mutex);
    host->opening = 1;
    pthread_mutex_unlock(&host->mutex);
    int e = pthread_create(&p->mounter, NULL, unmountVolume, host);
    if (e) {
        btrcFSStarted(host, e);
        return e;
    }
    p->hasMounter = 1;
    return 0;
}
int btrcFSPlatformClose(BtrcFSHost host) {
    @autoreleasepool {
        struct BtrcFSPlatform *p = host->platform;
        if (!p)
            return 0;
        if (p->hasMounter) {
            pthread_join(p->mounter, NULL);
            p->hasMounter = 0;
        }
        int e = unmountOwnVolume(p, MNT_FORCE);
        if (e)
            return e;
        if (p->hasServer) {
            atomic_store(&p->stop, 1);
            pthread_join(p->server, NULL);
            p->hasServer = 0;
        }
        if (p->listener >= 0) {
            close(p->listener);
            p->listener = -1;
        }
        e = detachOwnImage(p);
        if (e)
            return e;
        if (p->source)
            unlink(p->source);
        if (p->temporary[0])
            rmdir(p->temporary);
        if (p->connections)
            dispatch_release(p->connections);
        free(p->source);
        free(p->device);
        free(p->directory);
        free(p);
        host->platform = NULL;
        return 0;
    }
}
int btrcFSForgetName(BtrcFSHost host, long node, const char *name) {
    (void)host;
    (void)node;
    (void)name;
    return ENOTSUP;
}
int btrcFSForgetContents(BtrcFSHost host, long node, long offset, long length) {
    (void)host;
    (void)node;
    (void)length;
    if (@available(macOS 27.0, *)) {
        if (offset >= 0)
            return 0;
    }
    return ENOTSUP;
}
