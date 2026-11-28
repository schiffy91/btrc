#import <Foundation/Foundation.h>
#include "../Trash.h"
#include <string.h>

BtrcTrashResult btrcMoveToTrash(const char *path) {
    BtrcTrashResult result = calloc(1, sizeof *result);
    if (!result) return NULL;
    @autoreleasepool {
        NSString *name = [NSString stringWithUTF8String:path];
        if (!name) {
            result->fallback = "Invalid UTF-8 path";
            return result;
        }
        NSURL *destination = nil;
        NSError *error = nil;
        BOOL moved = [[NSFileManager defaultManager] trashItemAtURL:[NSURL fileURLWithPath:name]
                                                   resultingItemURL:&destination error:&error];
        if (moved) {
            if (destination.fileSystemRepresentation)
                result->destination = strdup(destination.fileSystemRepresentation);
        } else {
            result->fallback = "NSFileManager could not move the item to Trash";
            if (error.localizedDescription.UTF8String)
                result->message = strdup(error.localizedDescription.UTF8String);
        }
    }
    return result;
}
