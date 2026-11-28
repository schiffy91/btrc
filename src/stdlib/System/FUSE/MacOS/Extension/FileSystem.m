#import "FileSystem.h"
#include "../Session.h"
#include <fcntl.h>
#include <sys/stat.h>
static NSError *failure(int code) {
    return code ? [NSError errorWithDomain:NSPOSIXErrorDomain code:code userInfo:nil] : nil;
}
static int descriptor(FSResource *resource, BtrcFSKitResource *out) {
    memset(out, 0, sizeof(*out));
    if ([resource isKindOfClass:FSBlockDeviceResource.class]) {
        FSBlockDeviceResource *disk = (FSBlockDeviceResource *)resource;
        if (disk.blockSize < sizeof(*out) || disk.blockSize > 65536)
            return EINVAL;
        NSMutableData *block = [NSMutableData dataWithLength:disk.blockSize];
        NSError *error = nil;
        if ([disk readInto:block.mutableBytes startingAt:0 length:block.length error:&error] != block.length)
            return EINVAL;
        memcpy(out, block.bytes, sizeof(*out));
    } else if (@available(macOS 26.0, *)) {
        if (![resource isKindOfClass:FSPathURLResource.class])
            return ENODEV;
        NSURL *url = ((FSPathURLResource *)resource).url;
        BOOL scoped = [url startAccessingSecurityScopedResource];
        int dir = open(url.fileSystemRepresentation, O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC);
        int fd = dir >= 0 ? openat(dir, "session", O_RDONLY | O_NONBLOCK | O_NOFOLLOW | O_CLOEXEC) : -1;
        struct stat st, folder;
        int e = 0;
        if (fd < 0 || fstat(fd, &st) || fstat(dir, &folder) || !S_ISREG(st.st_mode) || st.st_size != sizeof(*out) ||
            (st.st_mode & 077) || (folder.st_mode & 077) || st.st_uid != folder.st_uid ||
            read(fd, out, sizeof(*out)) != (ssize_t)sizeof(*out))
            e = EINVAL;
        if (fd >= 0)
            close(fd);
        if (dir >= 0)
            close(dir);
        if (scoped)
            [url stopAccessingSecurityScopedResource];
        if (e)
            return e;
    } else
        return ENODEV;
    if (memcmp(out->magic, BTRC_FSKIT_MAGIC, sizeof(BTRC_FSKIT_MAGIC)) || !out->port || !out->name[0] ||
        !memchr(out->name, 0, sizeof(out->name)) || ![NSString stringWithUTF8String:out->name])
        return ENODEV;
    return 0;
}
@interface BtrcItem : FSItem
@property long node, references, readHandle, writeHandle;
@property FSItemType type;
@property BOOL reading, writing;
@end
@implementation BtrcItem
@end
static FSItemType typeOf(int kind) {
    switch (kind) {
    case 1:
        return FSItemTypeFIFO;
    case 2:
        return FSItemTypeCharDevice;
    case 4:
        return FSItemTypeDirectory;
    case 6:
        return FSItemTypeBlockDevice;
    case 8:
        return FSItemTypeFile;
    case 10:
        return FSItemTypeSymlink;
    case 12:
        return FSItemTypeSocket;
    default:
        return FSItemTypeUnknown;
    }
}
static FSItemID itemID(long node) { return node > 0 ? (FSItemID)((uint64_t)node + 1) : FSItemIDInvalid; }
@interface BtrcVolume : FSVolume <FSVolumeOperations, FSVolumeOpenCloseOperations, FSVolumeReadWriteOperations,
                                  FSVolumeXattrOperations, FSVolumeAccessCheckOperations>
@property BtrcFSKitResource session;
@property(strong) NSMutableDictionary<NSNumber *, BtrcItem *> *items;
@end
API_AVAILABLE(macos(27.0))
@interface BtrcCoherentVolume
    : BtrcVolume <FSVolumeDataCacheHandler, FSVolumeSeekRegionHandler, FSVolumeAccessCheckHandler>
@end
@implementation BtrcFileSystem
- (void)probeResource:(FSResource *)resource replyHandler:(void (^)(FSProbeResult *, NSError *))reply {
    BtrcFSKitResource r;
    if (descriptor(resource, &r)) {
        reply(FSProbeResult.notRecognizedProbeResult, nil);
        return;
    }
    NSUUID *uuid = [[NSUUID alloc] initWithUUIDBytes:r.uuid];
    reply([FSProbeResult usableProbeResultWithName:[NSString stringWithUTF8String:r.name]
                                       containerID:[[FSContainerIdentifier alloc] initWithUUID:uuid]],
          nil);
}
- (void)loadResource:(FSResource *)resource
             options:(FSTaskOptions *)options
        replyHandler:(void (^)(FSVolume *, NSError *))reply {
    (void)options;
    BtrcFSKitResource r;
    int e = descriptor(resource, &r);
    if (e) {
        reply(nil, failure(e));
        return;
    }
    NSUUID *uuid = [[NSUUID alloc] initWithUUIDBytes:r.uuid];
    Class volumeClass = BtrcVolume.class;
    if (@available(macOS 27.0, *))
        volumeClass = BtrcCoherentVolume.class;
    BtrcVolume *volume = [[volumeClass alloc] initWithVolumeID:[[FSVolumeIdentifier alloc] initWithUUID:uuid]
                                                    volumeName:[FSFileName nameWithCString:r.name]];
    volume.session = r;
    volume.items = [NSMutableDictionary dictionary];
    reply(volume, nil);
}
- (void)unloadResource:(FSResource *)resource options:(FSTaskOptions *)options replyHandler:(void (^)(NSError *))reply {
    (void)resource;
    (void)options;
    reply(nil);
}
@end
@implementation BtrcVolume
- (void)perform:(void (^)(void))body {
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED, 0), body);
}
- (int)call:(BtrcFSKitRequest)q
       name:(FSFileName *)name
      other:(FSFileName *)other
       data:(NSData *)input
     result:(BtrcFSReply *)result
      bytes:(NSData **)bytes {
    NSData *n = name.data, *o = other.data;
    if (n.length >= BtrcFSMaxName || o.length >= BtrcFSMaxName || input.length > BtrcFSMaxData)
        return ERANGE;
    if ((n.length && (!name.string || memchr(n.bytes, 0, n.length))) ||
        (o.length && (!other.string || memchr(o.bytes, 0, o.length))))
        return EINVAL;
    q.nameSize = (unsigned)n.length;
    q.otherSize = (unsigned)o.length;
    q.dataSize = (unsigned)input.length;
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0)
        return errno;
    fcntl(fd, F_SETFD, FD_CLOEXEC);
    int yes = 1;
    setsockopt(fd, SOL_SOCKET, SO_NOSIGPIPE, &yes, sizeof(yes));
    struct sockaddr_in address = {.sin_len = sizeof(address),
                                  .sin_family = AF_INET,
                                  .sin_port = _session.port,
                                  .sin_addr = {htonl(INADDR_LOOPBACK)}};
    int e = connect(fd, (struct sockaddr *)&address, sizeof(address)) ? errno : 0;
    if (!e)
        e = btrcFSKitAuthenticate(fd, &_session, 0);
    if (!e)
        e = btrcFSKitTransfer(fd, &q, sizeof(q), 1);
    if (!e)
        e = btrcFSKitTransfer(fd, (void *)n.bytes, n.length, 1);
    if (!e)
        e = btrcFSKitTransfer(fd, (void *)o.bytes, o.length, 1);
    if (!e)
        e = btrcFSKitTransfer(fd, (void *)input.bytes, input.length, 1);
    BtrcFSKitReply out;
    if (!e)
        e = btrcFSKitTransfer(fd, &out, sizeof(out), 0);
    if (!e)
        e = out.error;
    if (!e && (out.size < 0 || out.size > BtrcFSMaxData || (!bytes && out.size)))
        e = EIO;
    if (!e && bytes) {
        NSMutableData *data = [NSMutableData dataWithLength:(NSUInteger)out.size];
        e = btrcFSKitTransfer(fd, data.mutableBytes, data.length, 0);
        if (!e)
            *bytes = data;
    }
    if (!e && result)
        *result = out.reply;
    close(fd);
    return e;
}
- (int)call:(BtrcFSKitRequest)q result:(BtrcFSReply *)result {
    return [self call:q name:nil other:nil data:nil result:result bytes:NULL];
}
- (BtrcItem *)item:(long)node type:(FSItemType)type acquired:(BOOL)owned {
    @synchronized(self.items) {
        BtrcItem *item = self.items[@(node)];
        if (!item) {
            item = [BtrcItem new];
            item.node = node;
            item.type = type;
            self.items[@(node)] = item;
        }
        if (owned)
            item.references++;
        return item;
    }
}
- (FSItemAttributes *)attributes:(BtrcFSAttributes)a node:(long)node {
    FSItemAttributes *v = [FSItemAttributes new];
    v.type = typeOf(a.kind);
    v.mode = a.permissions;
    v.uid = a.user;
    v.gid = a.group;
    if (node == 1 && !_session.allowOthers) {
        v.mode &= 0700;
        v.uid = _session.uid;
        v.gid = _session.gid;
    }
    v.fileID = itemID(node);
    v.linkCount = a.links;
    v.size = a.size;
    v.allocSize = (uint64_t)a.blocks * 512;
    v.changeTime = (struct timespec){a.changed, a.changedNanos};
    v.modifyTime = (struct timespec){a.modified, a.modifiedNanos};
    v.accessTime = (struct timespec){a.accessed, a.accessedNanos};
    return v;
}
- (BOOL)isAccessCheckInhibited {
    return _session.kernelPermissions;
}
- (void)setAccessCheckInhibited:(BOOL)value {
    (void)value;
}
- (void)checkAccessToItem:(FSItem *)item
          requestedAccess:(FSAccessMask)access
             replyHandler:(void (^)(BOOL, NSError *))reply {
    (void)item;
    (void)access;
    reply(_session.allowOthers, nil);
}
- (NSInteger)maximumLinkCount {
    return LONG_MAX;
}
- (NSInteger)maximumNameLength {
    return 255;
}
- (BOOL)restrictsOwnershipChanges {
    return YES;
}
- (BOOL)truncatesLongNames {
    return NO;
}
- (NSInteger)maximumXattrSize {
    return BtrcFSMaxData;
}
- (uint64_t)maximumFileSize {
    return LONG_MAX;
}
- (FSVolumeSupportedCapabilities *)supportedVolumeCapabilities {
    FSVolumeSupportedCapabilities *c = [FSVolumeSupportedCapabilities new];
    c.supports64BitObjectIDs = YES;
    c.supports2TBFiles = YES;
    c.caseFormat = FSVolumeCaseFormatSensitive;
    c.supportsHardLinks = _session.links;
    c.supportsSymbolicLinks = _session.links;
    return c;
}
- (FSStatFSResult *)volumeStatistics {
    FSStatFSResult *s = [[FSStatFSResult alloc] initWithFileSystemTypeName:@"btrcfs"];
    BtrcFSReply r;
    if (![self call:(BtrcFSKitRequest){.operation = BTRC_FS_STATISTICS, .node = 1} result:&r]) {
        s.blockSize = r.attributes.blockSize;
        s.ioSize = r.attributes.blockSize;
        s.totalBlocks = r.blocks;
        s.availableBlocks = r.blocksAvailable;
        s.freeBlocks = r.blocksFree;
        s.usedBlocks = r.blocks - r.blocksFree;
        s.totalFiles = r.nodes;
        s.freeFiles = r.nodesFree;
    }
    return s;
}
- (void)activateWithOptions:(FSTaskOptions *)options replyHandler:(void (^)(FSItem *, NSError *))reply {
    (void)options;
    reply([self item:1 type:FSItemTypeDirectory acquired:NO], nil);
}
- (void)deactivateWithOptions:(FSDeactivateOptions)options replyHandler:(void (^)(NSError *))reply {
    (void)options;
    reply(nil);
}
- (void)mountWithOptions:(FSTaskOptions *)options replyHandler:(void (^)(NSError *))reply {
    (void)options;
    reply(nil);
}
- (void)unmountWithReplyHandler:(void (^)(void))reply {
    [self perform:^{
      [self call:(BtrcFSKitRequest){.operation = BtrcFSKitDetach} result:NULL];
      reply();
    }];
}
- (void)synchronizeWithFlags:(FSSyncFlags)flags replyHandler:(void (^)(NSError *))reply {
    (void)flags;
    [self perform:^{
      int e = 0;
      if (self.session.writable) {
          NSArray *items;
          @synchronized(self.items) {
              items = self.items.allValues;
          }
          for (BtrcItem *i in items) {
              @synchronized(i) {
                  if (i.writing)
                      e = [self
                            call:(BtrcFSKitRequest){.operation = BTRC_FS_SYNC, .node = i.node, .handle = i.writeHandle}
                          result:NULL];
              }
              if (e)
                  break;
          }
      }
      reply(failure(e));
    }];
}
- (void)reclaimItem:(BtrcItem *)item replyHandler:(void (^)(NSError *))reply {
    [self perform:^{
      long count;
      @synchronized(self.items) {
          count = item.references;
          item.references = 0;
          if (self.items[@(item.node)] == item)
              [self.items removeObjectForKey:@(item.node)];
      }
      int e = count ? [self call:(BtrcFSKitRequest){.operation = BTRC_FS_FORGET, .node = item.node, .count = count}
                          result:NULL]
                    : 0;
      reply(failure(e));
    }];
}
- (void)lookupItemNamed:(FSFileName *)name
            inDirectory:(BtrcItem *)dir
           replyHandler:(void (^)(FSItem *, FSFileName *, NSError *))reply {
    [self perform:^{
      BtrcFSReply r;
      int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_LOOKUP, .node = dir.node}
                    name:name
                   other:nil
                    data:nil
                  result:&r
                   bytes:NULL];
      if (!e && r.node <= 0)
          e = EIO;
      reply(e ? nil : [self item:r.node type:typeOf(r.attributes.kind) acquired:YES], e ? nil : name, failure(e));
    }];
}
- (void)getAttributes:(FSItemGetAttributesRequest *)desired
               ofItem:(BtrcItem *)i
         replyHandler:(void (^)(FSItemAttributes *, NSError *))reply {
    (void)desired;
    [self perform:^{
      BtrcFSReply r;
      int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_ATTRIBUTES, .node = i.node} result:&r];
      reply(e ? nil : [self attributes:r.attributes node:i.node], failure(e));
    }];
}
- (int)change:(FSItemSetAttributesRequest *)v node:(long)node result:(BtrcFSReply *)r {
    BtrcFSKitRequest q = {.operation = BTRC_FS_CHANGE, .node = node};
    FSItemAttribute mask = 0;
    if ([v isValid:FSItemAttributeMode]) {
        q.flags |= 1;
        q.attributes.permissions = v.mode;
        mask |= FSItemAttributeMode;
    }
    if ([v isValid:FSItemAttributeUID] || [v isValid:FSItemAttributeGID]) {
        BtrcFSReply old;
        int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_ATTRIBUTES, .node = node} result:&old];
        if (e)
            return e;
        q.flags |= 2;
        q.attributes.user = old.attributes.user;
        q.attributes.group = old.attributes.group;
        if ([v isValid:FSItemAttributeUID]) {
            q.attributes.user = v.uid;
            mask |= FSItemAttributeUID;
        }
        if ([v isValid:FSItemAttributeGID]) {
            q.attributes.group = v.gid;
            mask |= FSItemAttributeGID;
        }
    }
    if ([v isValid:FSItemAttributeSize]) {
        if (v.size > LONG_MAX)
            return EFBIG;
        q.flags |= 4;
        q.attributes.size = (long)v.size;
        mask |= FSItemAttributeSize;
    }
    if ([v isValid:FSItemAttributeAccessTime]) {
        q.flags |= 8;
        q.attributes.accessed = v.accessTime.tv_sec;
        q.attributes.accessedNanos = v.accessTime.tv_nsec;
        mask |= FSItemAttributeAccessTime;
    }
    if ([v isValid:FSItemAttributeModifyTime]) {
        q.flags |= 16;
        q.attributes.modified = v.modifyTime.tv_sec;
        q.attributes.modifiedNanos = v.modifyTime.tv_nsec;
        mask |= FSItemAttributeModifyTime;
    }
    if (!mask)
        q.operation = BTRC_FS_ATTRIBUTES;
    int e = [self call:q result:r];
    if (!e)
        v.consumedAttributes |= mask;
    return e;
}
- (void)setAttributes:(FSItemSetAttributesRequest *)values
               onItem:(BtrcItem *)i
         replyHandler:(void (^)(FSItemAttributes *, NSError *))reply {
    [self perform:^{
      BtrcFSReply r;
      int e = [self change:values node:i.node result:&r];
      reply(e ? nil : [self attributes:r.attributes node:i.node], failure(e));
    }];
}
- (void)createItemNamed:(FSFileName *)name
                   type:(FSItemType)type
            inDirectory:(BtrcItem *)dir
             attributes:(FSItemSetAttributesRequest *)a
           replyHandler:(void (^)(FSItem *, FSFileName *, NSError *))reply {
    [self perform:^{
      if (type != FSItemTypeFile && type != FSItemTypeDirectory) {
          reply(nil, nil, failure(ENOTSUP));
          return;
      }
      BtrcFSReply r;
      int op = type == FSItemTypeFile ? BTRC_FS_CREATE : BTRC_FS_MKDIR;
      int e = [self
            call:(BtrcFSKitRequest){.operation = op, .node = dir.node, .mode = (int)a.mode, .flags = O_CREAT | O_RDWR}
            name:name
           other:nil
            data:nil
          result:&r
           bytes:NULL];
      if (e) {
          reply(nil, nil, failure(e));
          return;
      }
      long node = r.node;
      if (type == FSItemTypeFile)
          e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_CLOSE, .node = node, .handle = r.handle} result:NULL];
      if (!e)
          e = [self change:a node:node result:&r];
      if (e) {
          [self call:(BtrcFSKitRequest){.operation = type == FSItemTypeFile ? BTRC_FS_REMOVE : BTRC_FS_RMDIR,
                                        .node = dir.node}
                name:name
               other:nil
                data:nil
              result:NULL
               bytes:NULL];
          [self call:(BtrcFSKitRequest){.operation = BTRC_FS_FORGET, .node = node, .count = 1} result:NULL];
          reply(nil, nil, failure(e));
          return;
      }
      reply([self item:node type:type acquired:YES], name, nil);
    }];
}
- (void)createSymbolicLinkNamed:(FSFileName *)name
                    inDirectory:(BtrcItem *)dir
                     attributes:(FSItemSetAttributesRequest *)a
                   linkContents:(FSFileName *)contents
                   replyHandler:(void (^)(FSItem *, FSFileName *, NSError *))reply {
    (void)a;
    [self perform:^{
      BtrcFSReply r;
      int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_SYMLINK, .node = dir.node}
                    name:name
                   other:contents
                    data:nil
                  result:&r
                   bytes:NULL];
      reply(e ? nil : [self item:r.node type:FSItemTypeSymlink acquired:YES], e ? nil : name, failure(e));
    }];
}
- (void)readSymbolicLink:(BtrcItem *)i replyHandler:(void (^)(FSFileName *, NSError *))reply {
    [self perform:^{
      NSData *data = nil;
      int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_READLINK, .node = i.node}
                    name:nil
                   other:nil
                    data:nil
                  result:NULL
                   bytes:&data];
      reply(e ? nil : [FSFileName nameWithData:data], failure(e));
    }];
}
- (void)createLinkToItem:(BtrcItem *)i
                   named:(FSFileName *)name
             inDirectory:(BtrcItem *)dir
            replyHandler:(void (^)(FSFileName *, NSError *))reply {
    [self perform:^{
      BtrcFSReply r;
      int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_LINK, .node = i.node, .otherNode = dir.node}
                    name:name
                   other:nil
                    data:nil
                  result:&r
                   bytes:NULL];
      if (!e)
          [self call:(BtrcFSKitRequest){.operation = BTRC_FS_FORGET, .node = r.node, .count = 1} result:NULL];
      reply(e ? nil : name, failure(e));
    }];
}
- (void)renameItem:(BtrcItem *)i
       inDirectory:(BtrcItem *)src
             named:(FSFileName *)name
         toNewName:(FSFileName *)newName
       inDirectory:(BtrcItem *)dest
          overItem:(BtrcItem *)over
      replyHandler:(void (^)(FSFileName *, NSError *))reply {
    (void)i;
    (void)over;
    [self perform:^{
      int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_RENAME, .node = src.node, .otherNode = dest.node}
                    name:name
                   other:newName
                    data:nil
                  result:NULL
                   bytes:NULL];
      reply(e ? nil : newName, failure(e));
    }];
}
- (void)removeItem:(BtrcItem *)i
             named:(FSFileName *)name
     fromDirectory:(BtrcItem *)dir
      replyHandler:(void (^)(NSError *))reply {
    [self perform:^{
      int e = [self call:(BtrcFSKitRequest){.operation = i.type == FSItemTypeDirectory ? BTRC_FS_RMDIR : BTRC_FS_REMOVE,
                                            .node = dir.node}
                    name:name
                   other:nil
                    data:nil
                  result:NULL
                   bytes:NULL];
      reply(failure(e));
    }];
}
- (void)enumerateDirectory:(BtrcItem *)dir
          startingAtCookie:(FSDirectoryCookie)cookie
                  verifier:(FSDirectoryVerifier)verifier
       providingAttributes:(FSItemGetAttributesRequest *)wanted
               usingPacker:(FSDirectoryEntryPacker *)packer
              replyHandler:(void (^)(FSDirectoryVerifier, NSError *))reply {
    [self perform:^{
      BtrcFSReply r;
      int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_ATTRIBUTES, .node = dir.node} result:&r];
      FSDirectoryVerifier version =
          e ? 1 : ((uint64_t)r.attributes.modified * 1000000000 + (uint64_t)r.attributes.modifiedNanos + 1);
      if (!version)
          version = 1;
      if (!e && (cookie > LONG_MAX || (verifier && verifier != version)))
          e = ESTALE;
      if (!e)
          e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_OPEN_DIR, .node = dir.node} result:&r];
      if (e) {
          reply(version, failure(e));
          return;
      }
      long handle = r.handle, offset = (long)cookie;
      BOOL full = NO;
      while (!e && !full) {
          NSData *data = nil;
          e = [self
                call:(BtrcFSKitRequest){.operation = BTRC_FS_LIST, .node = dir.node, .handle = handle, .offset = offset}
                name:nil
               other:nil
                data:nil
              result:NULL
               bytes:&data];
          if (e || !data.length)
              break;
          if (data.length % sizeof(BtrcFSDirEntry)) {
              e = EIO;
              break;
          }
          const BtrcFSDirEntry *rows = data.bytes;
          long initial = offset;
          for (size_t index = 0; index < data.length / sizeof(*rows); index++) {
              const BtrcFSDirEntry *row = &rows[index];
              if (!memchr(row->name, 0, sizeof(row->name)) || !row->next) {
                  e = EIO;
                  break;
              }
              offset = row->next;
              BOOL dot = !strcmp(row->name, ".") || !strcmp(row->name, "..");
              if (dot && wanted)
                  continue;
              FSFileName *name = [FSFileName nameWithCString:row->name];
              FSItemAttributes *attr = nil;
              long node = row->node;
              FSItemType type = typeOf(row->kind);
              if (wanted) {
                  e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_LOOKUP, .node = dir.node}
                            name:name
                           other:nil
                            data:nil
                          result:&r
                           bytes:NULL];
                  if (e == ENOENT) {
                      e = 0;
                      continue;
                  }
                  if (e)
                      break;
                  node = r.node;
                  attr = [self attributes:r.attributes node:node];
                  type = attr.type;
                  [self call:(BtrcFSKitRequest){.operation = BTRC_FS_FORGET, .node = node, .count = 1} result:NULL];
              }
              if (![packer packEntryWithName:name
                                    itemType:type
                                      itemID:itemID(node)
                                  nextCookie:(FSDirectoryCookie)offset
                                  attributes:attr]) {
                  full = YES;
                  break;
              }
          }
          if (initial == offset && !full && !e)
              e = EIO;
      }
      int closed = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_CLOSE_DIR, .node = dir.node, .handle = handle}
                       result:NULL];
      reply(version, failure(e ? e : closed));
    }];
}
- (void)openItem:(BtrcItem *)i withModes:(FSVolumeOpenModes)modes replyHandler:(void (^)(NSError *))reply {
    [self perform:^{
      int e = 0;
      @synchronized(i) {
          BtrcFSReply r;
          BOOL acquired = NO;
          if ((modes & FSVolumeOpenModesRead) && !i.reading) {
              e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_OPEN, .node = i.node, .flags = O_RDONLY}
                      result:&r];
              if (!e) {
                  i.readHandle = r.handle;
                  i.reading = YES;
                  acquired = YES;
              }
          }
          if (!e && (modes & FSVolumeOpenModesWrite) && !i.writing) {
              e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_OPEN, .node = i.node, .flags = O_WRONLY}
                      result:&r];
              if (!e) {
                  i.writeHandle = r.handle;
                  i.writing = YES;
              } else if (acquired) {
                  [self call:(BtrcFSKitRequest){.operation = BTRC_FS_CLOSE, .node = i.node, .handle = i.readHandle}
                      result:NULL];
                  i.reading = NO;
              }
          }
      }
      reply(failure(e));
    }];
}
- (void)closeItem:(BtrcItem *)i keepingModes:(FSVolumeOpenModes)modes replyHandler:(void (^)(NSError *))reply {
    [self perform:^{
      int e = 0;
      @synchronized(i) {
          if (i.reading && !(modes & FSVolumeOpenModesRead)) {
              e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_CLOSE, .node = i.node, .handle = i.readHandle}
                      result:NULL];
              i.reading = NO;
          }
          if (i.writing && !(modes & FSVolumeOpenModesWrite)) {
              int w = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_CLOSE, .node = i.node, .handle = i.writeHandle}
                          result:NULL];
              i.writing = NO;
              if (!e)
                  e = w;
          }
      }
      reply(failure(e));
    }];
}
- (void)readFromFile:(BtrcItem *)i
              offset:(off_t)offset
              length:(size_t)length
          intoBuffer:(FSMutableFileDataBuffer *)buffer
        replyHandler:(void (^)(size_t, NSError *))reply {
    [self perform:^{
      long handle;
      @synchronized(i) {
          if (!i.reading) {
              reply(0, failure(EBADF));
              return;
          }
          handle = i.readHandle;
      }
      if (offset < 0 || length > buffer.length || length > (uint64_t)(LONG_MAX - offset)) {
          reply(0, failure(EINVAL));
          return;
      }
      size_t done = 0;
      int e = 0;
      while (done < length) {
          int n = (int)MIN(length - done, (size_t)BtrcFSMaxData);
          NSData *data = nil;
          e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_READ,
                                            .node = i.node,
                                            .handle = handle,
                                            .offset = offset + (long)done,
                                            .amount = n}
                    name:nil
                   other:nil
                    data:nil
                  result:NULL
                   bytes:&data];
          if (e)
              break;
          if (data.length > (size_t)n) {
              e = EIO;
              break;
          }
          if (data.length)
              memcpy((char *)buffer.mutableBytes + done, data.bytes, data.length);
          done += data.length;
          if (data.length < (size_t)n)
              break;
      }
      reply(done, failure(done ? 0 : e));
    }];
}
- (void)writeContents:(NSData *)data
               toFile:(BtrcItem *)i
             atOffset:(off_t)offset
         replyHandler:(void (^)(size_t, NSError *))reply {
    [self perform:^{
      long handle;
      @synchronized(i) {
          if (!i.writing) {
              reply(0, failure(EBADF));
              return;
          }
          handle = i.writeHandle;
      }
      if (offset < 0 || data.length > (uint64_t)(LONG_MAX - offset)) {
          reply(0, failure(EINVAL));
          return;
      }
      size_t done = 0;
      int e = 0;
      while (done < data.length) {
          int n = (int)MIN(data.length - done, (NSUInteger)BtrcFSMaxData);
          BtrcFSReply r;
          e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_WRITE,
                                            .node = i.node,
                                            .handle = handle,
                                            .offset = offset + (long)done,
                                            .amount = n}
                    name:nil
                   other:nil
                    data:[data subdataWithRange:NSMakeRange(done, n)]
                  result:&r
                   bytes:NULL];
          if (e)
              break;
          if (r.count <= 0 || r.count > n) {
              e = EIO;
              break;
          }
          done += (size_t)r.count;
          if (r.count < n)
              break;
      }
      reply(done, failure(done ? 0 : e));
    }];
}
- (BOOL)xattrOperationsInhibited {
    return !_session.xattrs;
}
- (void)setXattrOperationsInhibited:(BOOL)value {
    (void)value;
}
- (void)getXattrNamed:(FSFileName *)name ofItem:(BtrcItem *)i replyHandler:(void (^)(NSData *, NSError *))reply {
    [self perform:^{
      NSData *data = nil;
      int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_GET_XATTR, .node = i.node, .amount = BtrcFSMaxData}
                    name:name
                   other:nil
                    data:nil
                  result:NULL
                   bytes:&data];
      reply(data, failure(e));
    }];
}
- (void)setXattrNamed:(FSFileName *)name
               toData:(NSData *)value
               onItem:(BtrcItem *)i
               policy:(FSSetXattrPolicy)policy
         replyHandler:(void (^)(NSError *))reply {
    [self perform:^{
      int op = policy == FSSetXattrPolicyDelete ? BTRC_FS_REMOVE_XATTR : BTRC_FS_SET_XATTR;
      int e = [self
            call:(BtrcFSKitRequest){.operation = op, .node = i.node, .flags = (int)policy, .amount = (int)value.length}
            name:name
           other:nil
            data:value
          result:NULL
           bytes:NULL];
      reply(failure(e));
    }];
}
- (void)listXattrsOfItem:(BtrcItem *)i replyHandler:(void (^)(NSArray<FSFileName *> *, NSError *))reply {
    [self perform:^{
      NSData *data = nil;
      int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_LIST_XATTR, .node = i.node, .amount = BtrcFSMaxData}
                    name:nil
                   other:nil
                    data:nil
                  result:NULL
                   bytes:&data];
      NSMutableArray *names = [NSMutableArray array];
      const char *p = data.bytes;
      for (size_t offset = 0; !e && offset < data.length;) {
          size_t n = strnlen(p + offset, data.length - offset);
          if (!n || n == data.length - offset) {
              e = EIO;
              break;
          }
          [names addObject:[FSFileName nameWithBytes:p + offset length:n]];
          offset += n + 1;
      }
      reply(e ? nil : names, failure(e));
    }];
}
@end

@implementation BtrcCoherentVolume
- (void)openItem:(BtrcItem *)i
           modes:(FSVolumeOpenModes)modes
       cacheMode:(FSDataCacheMode)mode
         context:(FSContext *)context
    replyHandler:(void (^)(FSOpenItemResult *, NSError *))reply {
    (void)mode;
    (void)context;
    [self openItem:i
           withModes:modes
        replyHandler:^(NSError *error) {
          reply(error ? nil : [[FSOpenItemResult alloc] initWithGrantedCoherency:FSKernelCacheCoherencyTypeNoCache],
                error);
        }];
}
- (void)closeItem:(BtrcItem *)i context:(FSContext *)context replyHandler:(void (^)(void))reply {
    (void)context;
    [self closeItem:i
        keepingModes:0
        replyHandler:^(NSError *error) {
          (void)error;
          reply();
        }];
}
- (void)upgradeItem:(BtrcItem *)i
          cacheMode:(FSDataCacheMode)mode
            context:(FSContext *)context
       replyHandler:(void (^)(FSUpgradeItemResult *, NSError *))reply {
    (void)i;
    (void)mode;
    (void)context;
    reply([[FSUpgradeItemResult alloc] initWithGrantedCoherency:FSKernelCacheCoherencyTypeNoCache], nil);
}
- (void)checkAccessToItem:(FSItem *)item
          requestedAccess:(FSAccessMask)access
                  context:(FSContext *)context
             replyHandler:(void (^)(FSCheckAccessResult *, NSError *))reply {
    (void)item;
    (void)access;
    BOOL allowed = self.session.allowOthers || context.effectiveUserID == self.session.uid;
    reply([[FSCheckAccessResult alloc] initWithAccessAllowed:allowed], nil);
}
- (void)seekWithinItem:(BtrcItem *)i
            fromOffset:(off_t)offset
                region:(FSSeekRegion)region
               context:(FSContext *)context
          replyHandler:(void (^)(FSSeekRegionResult *, NSError *))reply {
    (void)context;
    [self perform:^{
      BtrcFSReply r;
      long handle;
      @synchronized(i) {
          handle = i.reading ? i.readHandle : i.writeHandle;
      }
      int e = [self call:(BtrcFSKitRequest){.operation = BTRC_FS_SEEK,
                                            .node = i.node,
                                            .offset = offset,
                                            .handle = handle,
                                            .flags = region == FSSeekRegionHole}
                  result:&r];
      reply(e ? nil : [[FSSeekRegionResult alloc] initWithReturnedOffset:r.count], failure(e));
    }];
}
@end
