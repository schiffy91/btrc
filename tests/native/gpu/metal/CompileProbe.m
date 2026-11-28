/* Compiles Metal Shading Language sources on the default Metal device, the
 * way the Metal driver backend does at pipeline creation: from source, with
 * fast math disabled.
 *
 *     CompileProbe [--version 3.0|3.1] FILE... [--version ...] FILE...
 *
 * One line per file on stdout: "ok FILE NAME,NAME,..." with the library's
 * function names sorted, or "error FILE" followed by the compiler's
 * diagnostics on stderr. Exit status 0 when every file compiled, 1 when one
 * did not, 2 for a usage error and 77 when the machine has no Metal device.
 */
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>

#include <stdio.h>
#include <string.h>

static bool btrcCompileFile(id<MTLDevice> device, const char* path, MTLLanguageVersion version) {
    NSError* error = nil;
    NSString* source = [NSString stringWithContentsOfFile:[NSString stringWithUTF8String:path]
                                                 encoding:NSUTF8StringEncoding
                                                    error:&error];
    if (source == nil) {
        fprintf(stderr, "%s: %s\n", path, error.localizedDescription.UTF8String);
        printf("error %s\n", path);
        return false;
    }
    MTLCompileOptions* options = [[MTLCompileOptions alloc] init];
    options.languageVersion = version;
#if __MAC_OS_X_VERSION_MAX_ALLOWED >= 150000 || __IPHONE_OS_VERSION_MAX_ALLOWED >= 180000
    if (@available(macOS 15.0, iOS 18.0, *)) {
        options.mathMode = MTLMathModeSafe;
    } else
#endif
    {
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wdeprecated-declarations"
        options.fastMathEnabled = NO;
#pragma clang diagnostic pop
    }
    id<MTLLibrary> library = [device newLibraryWithSource:source options:options error:&error];
    if (library == nil) {
        fprintf(stderr, "%s: %s\n", path, error.localizedDescription.UTF8String);
        printf("error %s\n", path);
        return false;
    }
    if (error != nil) {
        /* Warnings do not fail the compile; they are still worth reading. */
        fprintf(stderr, "%s: %s\n", path, error.localizedDescription.UTF8String);
    }
    NSArray<NSString*>* names = [library.functionNames sortedArrayUsingSelector:@selector(compare:)];
    printf("ok %s %s\n", path, [names componentsJoinedByString:@","].UTF8String);
    return true;
}

int main(int argc, char** argv) {
    @autoreleasepool {
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (device == nil) {
            fprintf(stderr, "no Metal device\n");
            return 77;
        }
        MTLLanguageVersion version = MTLLanguageVersion3_0;
        bool allCompiled = true;
        for (int index = 1; index < argc; index++) {
            if (strcmp(argv[index], "--version") == 0) {
                if (index + 1 >= argc) {
                    fprintf(stderr, "--version needs 3.0 or 3.1\n");
                    return 2;
                }
                index++;
                if (strcmp(argv[index], "3.0") == 0) {
                    version = MTLLanguageVersion3_0;
                } else if (strcmp(argv[index], "3.1") == 0) {
                    version = MTLLanguageVersion3_1;
                } else {
                    fprintf(stderr, "unknown language version '%s'\n", argv[index]);
                    return 2;
                }
                continue;
            }
            if (!btrcCompileFile(device, argv[index], version)) { allCompiled = false; }
        }
        return allCompiled ? 0 : 1;
    }
}
