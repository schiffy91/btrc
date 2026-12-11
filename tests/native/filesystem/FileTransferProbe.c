/* Drives btrcFileClone and btrcFileRenameExclusive from the command line for
 * tests/unit/python/test_file_transfer.py.
 *
 *   clone SOURCE DESTINATION MODE    prints "shared" or "copied"
 *   rename SOURCE DESTINATION        prints "renamed", "exists" or "cross-device"
 *   extents A B                      prints "same" when both files start on one
 *                                    physical block (macOS; "unknown" elsewhere)
 *   race DIRECTORY CONTENDERS ROUNDS processes race to rename their own file
 *                                    onto one name; prints "race ok" when every
 *                                    round had exactly one winner
 */
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE 1
#endif
#include "FileTransfer.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#if !defined(_WIN32)
#include <fcntl.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>
#endif

static int report(int failed, char *message) {
    if (failed) fprintf(stderr, "%s\n", message != NULL ? message : "no reason given");
    free(message);
    return failed ? 1 : 0;
}

static int clone(const char *source, const char *destination, const char *mode) {
    char *message = NULL;
    int outcome = btrcFileClone(source, destination, (int)strtol(mode, NULL, 8), &message);
    if (outcome == BTRC_FILE_CLONE_SHARED) puts("shared");
    if (outcome == BTRC_FILE_CLONE_COPIED) puts("copied");
    return report(outcome == BTRC_FILE_CLONE_FAILED, message);
}

static int renameExclusive(const char *source, const char *destination) {
    char *message = NULL;
    int outcome = btrcFileRenameExclusive(source, destination, &message);
    if (outcome == BTRC_FILE_RENAME_DONE) puts("renamed");
    if (outcome == BTRC_FILE_RENAME_EXISTS) puts("exists");
    if (outcome == BTRC_FILE_RENAME_CROSS_DEVICE) puts("cross-device");
    return report(outcome == BTRC_FILE_RENAME_FAILED, message);
}

#if defined(__APPLE__)
static long long physicalOffset(const char *path, long long offset) {
    int descriptor = open(path, O_RDONLY);
    if (descriptor < 0) return -1;
    struct log2phys physical;
    memset(&physical, 0, sizeof(physical));
    physical.l2p_contigbytes = 4096;
    physical.l2p_devoffset = offset;
    long long result = fcntl(descriptor, F_LOG2PHYS_EXT, &physical) == 0 ? (long long)physical.l2p_devoffset : -1;
    close(descriptor);
    return result;
}
#endif

static int extents(const char *left, const char *right) {
#if defined(__APPLE__)
    struct stat status;
    if (stat(left, &status) != 0) return 1;
    long long offsets[3] = {0, (long long)(status.st_size / 2) & ~4095LL, (long long)(status.st_size - 1) & ~4095LL};
    for (int index = 0; index < 3; index++) {
        long long first = physicalOffset(left, offsets[index]);
        long long second = physicalOffset(right, offsets[index]);
        if (first < 0 || second < 0) {
            puts("unknown");
            return 0;
        }
        if (first != second) {
            puts("different");
            return 0;
        }
    }
    puts("same");
#else
    (void)left;
    (void)right;
    puts("unknown");
#endif
    return 0;
}

#if !defined(_WIN32)
static int writeText(const char *path, const char *text) {
    FILE *file = fopen(path, "wb");
    if (file == NULL) return -1;
    int ok = fputs(text, file) >= 0;
    return fclose(file) == 0 && ok ? 0 : -1;
}

static int race(const char *directory, int contenders, int rounds) {
    if (contenders < 2 || contenders > 64 || rounds < 1) return 2;
    char target[4096];
    char source[4096];
    for (int round = 0; round < rounds; round++) {
        snprintf(target, sizeof(target), "%s/target-%d", directory, round);
        int gate[2];
        if (pipe(gate) != 0) return 2;
        pid_t children[64];
        for (int index = 0; index < contenders; index++) {
            snprintf(source, sizeof(source), "%s/source-%d-%d", directory, round, index);
            char text[64];
            snprintf(text, sizeof(text), "contender %d", index);
            if (writeText(source, text) != 0) return 2;
            children[index] = fork();
            if (children[index] < 0) return 2;
            if (children[index] == 0) {
                char go;
                close(gate[1]);
                /* Every contender blocks here until the parent closes the gate. */
                (void)read(gate[0], &go, 1);
                char *message = NULL;
                int outcome = btrcFileRenameExclusive(source, target, &message);
                _exit(outcome == BTRC_FILE_RENAME_DONE ? 0 : outcome == BTRC_FILE_RENAME_EXISTS ? 1 : 2);
            }
        }
        close(gate[0]);
        close(gate[1]);
        int winner = -1;
        int winners = 0;
        int losers = 0;
        for (int index = 0; index < contenders; index++) {
            int status = 0;
            if (waitpid(children[index], &status, 0) < 0 || !WIFEXITED(status)) return 2;
            if (WEXITSTATUS(status) == 0) {
                winners++;
                winner = index;
            } else if (WEXITSTATUS(status) == 1) {
                losers++;
            }
        }
        if (winners != 1 || losers != contenders - 1) {
            fprintf(stderr, "round %d: %d winners and %d losers of %d\n", round, winners, losers, contenders);
            return 1;
        }
        char expected[64];
        char found[64];
        snprintf(expected, sizeof(expected), "contender %d", winner);
        memset(found, 0, sizeof(found));
        FILE *file = fopen(target, "rb");
        if (file == NULL) return 1;
        size_t got = fread(found, 1, sizeof(found) - 1, file);
        fclose(file);
        if (got != strlen(expected) || strcmp(found, expected) != 0) {
            fprintf(stderr, "round %d: the destination holds \"%s\", not the winner's \"%s\"\n", round, found, expected);
            return 1;
        }
        for (int index = 0; index < contenders; index++) {
            snprintf(source, sizeof(source), "%s/source-%d-%d", directory, round, index);
            int present = access(source, F_OK) == 0;
            if (present == (index == winner)) {
                fprintf(stderr, "round %d: contender %d's source is %s\n", round, index, present ? "still there" : "gone");
                return 1;
            }
            if (present) unlink(source);
        }
        unlink(target);
    }
    puts("race ok");
    return 0;
}
#endif

int main(int argc, char **argv) {
    if (argc == 5 && strcmp(argv[1], "clone") == 0) return clone(argv[2], argv[3], argv[4]);
    if (argc == 4 && strcmp(argv[1], "rename") == 0) return renameExclusive(argv[2], argv[3]);
    if (argc == 4 && strcmp(argv[1], "extents") == 0) return extents(argv[2], argv[3]);
#if !defined(_WIN32)
    if (argc == 5 && strcmp(argv[1], "race") == 0) return race(argv[2], atoi(argv[3]), atoi(argv[4]));
#endif
    return 2;
}
