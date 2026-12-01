#include "../Trash.h"
#include <dlfcn.h>
#include <stdlib.h>
#include <string.h>

static char *btrcTrashDup(const char *text) {
    if (text == NULL) { return NULL; }
    size_t len = strlen(text);
    char *copy = (char *)malloc(len + 1u);
    if (copy == NULL) { return NULL; }
    memcpy(copy, text, len + 1u);
    return copy;
}

BtrcTrashResult btrcMoveToTrash(const char *path) {
    BtrcTrashResult result = (BtrcTrashResult)calloc(1u, sizeof(*result));
    if (result == NULL) { return NULL; }
    if (path == NULL) {
        result->fallback = "Invalid UTF-8 path";
        return result;
    }

    void *foundation = dlopen("/System/Library/Frameworks/Foundation.framework/Foundation", RTLD_LAZY | RTLD_LOCAL);
    void *objc = dlopen("/usr/lib/libobjc.A.dylib", RTLD_LAZY | RTLD_LOCAL);
    if (foundation == NULL || objc == NULL) {
        result->fallback = "Foundation runtime is unavailable";
        return result;
    }

    typedef void *(*BtrcPoolPushFn)(void);
    typedef void (*BtrcPoolPopFn)(void *);
    typedef void *(*BtrcGetClassFn)(const char *);
    typedef void *(*BtrcRegSelFn)(const char *);
    typedef void *(*BtrcMsgSend0Fn)(void *, void *);
    typedef void *(*BtrcMsgSendCStrArgFn)(void *, void *, const char *);
    typedef void *(*BtrcMsgSendObjArgFn)(void *, void *, void *);
    typedef unsigned char (*BtrcMsgSendTrashFn)(void *, void *, void *, void **, void **);
    typedef const char *(*BtrcMsgSendRetCStrFn)(void *, void *);

    BtrcPoolPushFn poolPush = NULL;
    BtrcPoolPopFn poolPop = NULL;
    BtrcGetClassFn getClass = NULL;
    BtrcRegSelFn regSel = NULL;
    BtrcMsgSend0Fn msgSend0 = NULL;
    BtrcMsgSendCStrArgFn msgSendCStrArg = NULL;
    BtrcMsgSendObjArgFn msgSendObjArg = NULL;
    BtrcMsgSendTrashFn msgSendTrash = NULL;
    BtrcMsgSendRetCStrFn msgSendRetCStr = NULL;

    void *symPush = dlsym(objc, "objc_autoreleasePoolPush");
    void *symPop = dlsym(objc, "objc_autoreleasePoolPop");
    void *symClass = dlsym(objc, "objc_getClass");
    void *symSel = dlsym(objc, "sel_registerName");
    void *symSend = dlsym(objc, "objc_msgSend");
    if (symPush == NULL || symPop == NULL || symClass == NULL || symSel == NULL || symSend == NULL) {
        result->fallback = "Objective-C runtime symbols are unavailable";
        return result;
    }

    memcpy(&poolPush, &symPush, sizeof(poolPush));
    memcpy(&poolPop, &symPop, sizeof(poolPop));
    memcpy(&getClass, &symClass, sizeof(getClass));
    memcpy(&regSel, &symSel, sizeof(regSel));
    memcpy(&msgSend0, &symSend, sizeof(msgSend0));
    memcpy(&msgSendCStrArg, &symSend, sizeof(msgSendCStrArg));
    memcpy(&msgSendObjArg, &symSend, sizeof(msgSendObjArg));
    memcpy(&msgSendTrash, &symSend, sizeof(msgSendTrash));
    memcpy(&msgSendRetCStr, &symSend, sizeof(msgSendRetCStr));

    void *pool = poolPush();
    void *nsString = getClass("NSString");
    void *nsUrl = getClass("NSURL");
    void *nsFileManager = getClass("NSFileManager");
    if (nsString == NULL || nsUrl == NULL || nsFileManager == NULL) {
        result->fallback = "Foundation classes are unavailable";
        poolPop(pool);
        return result;
    }

    void *name = msgSendCStrArg(nsString, regSel("stringWithUTF8String:"), path);
    if (name == NULL) {
        result->fallback = "Invalid UTF-8 path";
        poolPop(pool);
        return result;
    }

    void *url = msgSendObjArg(nsUrl, regSel("fileURLWithPath:"), name);
    void *manager = msgSend0(nsFileManager, regSel("defaultManager"));
    if (url == NULL || manager == NULL) {
        result->fallback = "NSFileManager could not move the item to Trash";
        poolPop(pool);
        return result;
    }

    void *destination = NULL;
    void *error = NULL;
    unsigned char moved = msgSendTrash(
        manager,
        regSel("trashItemAtURL:resultingItemURL:error:"),
        url,
        &destination,
        &error
    );
    if (moved) {
        if (destination != NULL) {
            const char *rep = msgSendRetCStr(destination, regSel("fileSystemRepresentation"));
            if (rep != NULL) { result->destination = btrcTrashDup(rep); }
        }
    } else {
        result->fallback = "NSFileManager could not move the item to Trash";
        if (error != NULL) {
            void *desc = msgSend0(error, regSel("localizedDescription"));
            if (desc != NULL) {
                const char *utf8 = msgSendRetCStr(desc, regSel("UTF8String"));
                if (utf8 != NULL) { result->message = btrcTrashDup(utf8); }
            }
        }
    }
    poolPop(pool);
    return result;
}
