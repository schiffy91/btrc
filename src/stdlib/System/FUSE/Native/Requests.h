#ifndef BTRC_USERSPACE_REQUESTS_H
#define BTRC_USERSPACE_REQUESTS_H
typedef struct BtrcFSHostState *BtrcFSHost;
enum BtrcFSOperation {
    BTRC_FS_LOOKUP,
    BTRC_FS_FORGET,
    BTRC_FS_ATTRIBUTES,
    BTRC_FS_OPEN,
    BTRC_FS_READ,
    BTRC_FS_CLOSE,
    BTRC_FS_OPEN_DIR,
    BTRC_FS_LIST,
    BTRC_FS_CLOSE_DIR,
    BTRC_FS_STATISTICS,
    BTRC_FS_WRITE,
    BTRC_FS_CREATE,
    BTRC_FS_MKDIR,
    BTRC_FS_REMOVE,
    BTRC_FS_RMDIR,
    BTRC_FS_RENAME,
    BTRC_FS_CHANGE,
    BTRC_FS_LINK,
    BTRC_FS_SYMLINK,
    BTRC_FS_READLINK,
    BTRC_FS_SYNC,
    BTRC_FS_ALLOCATE,
    BTRC_FS_GET_XATTR,
    BTRC_FS_LIST_XATTR,
    BTRC_FS_SET_XATTR,
    BTRC_FS_REMOVE_XATTR,
    BTRC_FS_SEEK
};
typedef struct BtrcFSAttributes {
    long number, size, blocks, device, accessed, accessedNanos, modified, modifiedNanos, changed, changedNanos;
    int kind, permissions, links, user, group, blockSize;
} BtrcFSAttributes;
typedef struct BtrcFSRequest {
    long node, otherNode, handle, offset, count;
    int operation, flags, mode, amount, user, group, process;
    const char *name, *otherName;
    const unsigned char *bytes;
    BtrcFSAttributes attributes;
} BtrcFSRequest;
typedef struct BtrcFSReply {
    long node, generation, handle, count, blocks, blocksFree, blocksAvailable, nodes, nodesFree, longestName;
    BtrcFSAttributes attributes;
} BtrcFSReply;
int btrcFSSupported(void);
BtrcFSHost btrcFSCreate(int *error);
int btrcFSOpen(BtrcFSHost host, const char *directory, const char *name, int writable, int links, int xattrs,
               int allowOthers, int permissions, int uid, int gid);
void btrcFSRelease(BtrcFSHost host);
int btrcFSBeginUnmount(BtrcFSHost host);
int btrcFSUnmount(BtrcFSHost host);
int btrcFSHandle(BtrcFSHost host);
long btrcFSNext(BtrcFSHost host, BtrcFSRequest *request, int opening);
int btrcFSStartStatus(BtrcFSHost host);
void btrcFSFinish(BtrcFSHost host, long id, int error, const BtrcFSReply *reply, const void *data, int size);
int btrcFSListItem(BtrcFSHost host, long id, const char *name, long node, int kind, long next);
int btrcFSForgetName(BtrcFSHost host, long parent, const char *name);
int btrcFSForgetContents(BtrcFSHost host, long node, long offset, long length);
#endif
