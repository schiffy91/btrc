/*
 * The Android emulator executor's on-device supervisor (executor protocol 1,
 * CX-P1-09). tests/targets/android/executor.py builds it with the NDK for
 * the bundle's row and runs it once per program through `adb shell -T`, from
 * the run's fresh cwd:
 *
 *   supervisor -t SECONDS -i STDIN [-o STDOUT -r STDERR [-s SPILL] [-m MAX]]
 *              [-e NAME=VALUE]... -- PROGRAM [ARGUMENT]...
 *   supervisor --probe-loopback
 *
 * PROGRAM starts in a new session with STDIN as its standard input. Without
 * -o/-r, PROGRAM inherits the supervisor's standard output and its standard
 * error goes through a pipe relayed byte for byte to the supervisor's standard
 * error. With -o STDOUT -r STDERR, both streams go through pipes captured by
 * the supervisor: streams up to SPILL bytes (default 32768) stay in memory and
 * are emitted inline once the program finishes; any stream past SPILL bytes is
 * spilled to its staging file under the control directory so large outputs
 * never saturate an adb shell_v2 pipe, and the status line names the staged
 * byte count. The supervisor enforces a per-stream ceiling of MAX bytes
 * (default 16 MiB), draining past the ceiling so the program never deadlocks.
 * The supervisor waits for PROGRAM and, at the deadline, kills its process
 * group. It then kills every remaining descendant: on Linux it is a child
 * subreaper, so a descendant that leaves the process group is re-parented to
 * it instead of escaping. While the program runs, the supervisor reaps those
 * orphans as they die, as init would. When the relayed pipes reach end of file -- no
 * process of the run holds them any more -- the supervisor appends one status
 * line to its standard error and exits 0:
 *
 *   BTRC-ANDROID-SUPERVISOR/1 exit STATUS DURATION_US [staged-stdout=N] [staged-stderr=N]
 *   BTRC-ANDROID-SUPERVISOR/1 signal NUMBER DURATION_US [staged-stdout=N] [staged-stderr=N]
 *   BTRC-ANDROID-SUPERVISOR/1 timeout 0 DURATION_US [staged-stdout=N] [staged-stderr=N]
 *   BTRC-ANDROID-SUPERVISOR/1 launch-error ERRNO 0
 *   BTRC-ANDROID-SUPERVISOR/1 output-limit STREAM DURATION_US
 *
 * The status comes from waitpid. PROGRAM cannot write that line: every byte it
 * writes to standard error precedes it, it never holds adb's stderr stream,
 * and the supervisor is not dumpable, so PROGRAM (the same user) can neither
 * open /proc/<supervisor>/fd nor trace it. PROGRAM can kill the supervisor;
 * the adb command then ends with a status other than 0 and no status line,
 * which the executor reports as an infrastructure error, never an outcome.
 * Any other failure of the supervisor itself exits 125 without a status line.
 *
 * --probe-loopback binds, listens on, connects to and accepts an IPv4
 * loopback socket, for the executor's loopback-listener capability.
 */

#define _POSIX_C_SOURCE 200809L

#include <arpa/inet.h>
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <netinet/in.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#if defined(__linux__)
#include <dirent.h>
#include <sys/prctl.h>
#endif

#define STATUS_PREFIX "BTRC-ANDROID-SUPERVISOR/1"
#define MAX_ENVIRONMENT 256
#define CLEANUP_SECONDS 5.0
#define DEFAULT_SPILL_BYTES (32u * 1024u)
#define DEFAULT_MAX_BYTES (16u * 1024u * 1024u)
#define FAILED 125

struct stream_capture {
    int pipe_fd;
    int eof;
    const char *path;
    int file_fd;
    unsigned char *buf;
    size_t buf_len;
    size_t spill_limit;
    size_t max_bytes;
    size_t total_bytes;
    int spilled;
    int overflowed;
    int write_failed;
};

static int wake_write = -1;

static double now(void) {
    struct timespec value;
    if (clock_gettime(CLOCK_MONOTONIC, &value) != 0) {
        _exit(FAILED);
    }
    return (double)value.tv_sec + (double)value.tv_nsec / 1e9;
}

static void pause_briefly(void) {
    struct timespec pause = {0, 5000000};
    nanosleep(&pause, NULL);
}

static int fail(const char *what) {
    fprintf(stderr, "btrc supervisor: %s: %s\n", what, strerror(errno));
    return FAILED;
}

static int write_all(int fd, const char *data, size_t size) {
    while (size > 0) {
        ssize_t written = write(fd, data, size);
        if (written < 0) {
            if (errno == EINTR) {
                continue;
            }
            return -1;
        }
        data += written;
        size -= (size_t)written;
    }
    return 0;
}

static int set_descriptor_flag(int fd, int flag) {
    int flags = fcntl(fd, F_GETFD);
    return flags < 0 ? -1 : fcntl(fd, F_SETFD, flags | flag);
}

static int set_status_flag(int fd, int flag) {
    int flags = fcntl(fd, F_GETFL);
    return flags < 0 ? -1 : fcntl(fd, F_SETFL, flags | flag);
}

static int private_pipe(int ends[2]) {
    if (pipe(ends) != 0) {
        return -1;
    }
    if (set_descriptor_flag(ends[0], FD_CLOEXEC) != 0 || set_descriptor_flag(ends[1], FD_CLOEXEC) != 0) {
        return -1;
    }
    return 0;
}

static void on_child(int number) {
    int saved = errno;
    (void)number;
    if (wake_write >= 0) {
        ssize_t ignored = write(wake_write, "c", 1);
        (void)ignored;
    }
    errno = saved;
}

/* Reap every child that has ended: the program, whose status goes to `status`,
 * and the orphans re-parented to this subreaper, as init would. An unreaped
 * orphan stays a zombie in its process group, so a program that checks a
 * group it killed with kill(-group, 0) would still find it there. Returns
 * `child` once the program is reaped, 0 while it runs, -1 on an error. */
static pid_t reap_ended(pid_t child, int *status) {
    for (;;) {
        int raw = 0;
        pid_t reaped = waitpid(-1, &raw, WNOHANG);
        if (reaped == child) {
            *status = raw;
            return child;
        }
        if (reaped > 0 || (reaped < 0 && errno == EINTR)) {
            continue;
        }
        return reaped;
    }
}

/* Relay what the program's stderr pipe holds; 1 at end of file. */
static int relay(int from, int *broken) {
    char buffer[65536];
    ssize_t count = read(from, buffer, sizeof buffer);
    if (count == 0) {
        return 1;
    }
    if (count < 0) {
        return (errno == EINTR || errno == EAGAIN) ? 0 : -1;
    }
    if (!*broken && write_all(STDERR_FILENO, buffer, (size_t)count) != 0) {
        /* adb's stream is gone; keep draining so the program never blocks. */
        *broken = 1;
    }
    return 0;
}

static int parse_size(const char *text, size_t *out) {
    if (text == NULL || text[0] == '\0' || text[0] == '-' || text[0] == '+') {
        return -1;
    }
    errno = 0;
    char *end = NULL;
    unsigned long long value = strtoull(text, &end, 10);
    if (errno != 0 || end == text || *end != '\0' || value > (unsigned long long)SIZE_MAX) {
        return -1;
    }
    *out = (size_t)value;
    return 0;
}

static int capture_init(struct stream_capture *cap, int pipe_fd, const char *path, size_t spill_limit, size_t max_bytes) {
    memset(cap, 0, sizeof *cap);
    cap->pipe_fd = pipe_fd;
    cap->path = path;
    cap->file_fd = -1;
    cap->spill_limit = spill_limit;
    cap->max_bytes = max_bytes;
    if (spill_limit > 0) {
        cap->buf = malloc(spill_limit);
        if (cap->buf == NULL) {
            return -1;
        }
    }
    return 0;
}

static int capture_read(struct stream_capture *cap) {
    unsigned char chunk[65536];
    ssize_t count = read(cap->pipe_fd, chunk, sizeof chunk);
    if (count == 0) {
        cap->eof = 1;
        return 0;
    }
    if (count < 0) {
        return (errno == EINTR || errno == EAGAIN) ? 0 : -1;
    }
    size_t size = (size_t)count;
    if (cap->overflowed) {
        /* Keep draining past the ceiling so the program never blocks on a full pipe. */
        return 0;
    }
    if (size > cap->max_bytes - cap->total_bytes) {
        cap->overflowed = 1;
        return 0;
    }
    cap->total_bytes += size;
    if (!cap->spilled) {
        if (size <= cap->spill_limit - cap->buf_len) {
            memcpy(cap->buf + cap->buf_len, chunk, size);
            cap->buf_len += size;
            return 0;
        }
        cap->file_fd = open(cap->path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
        if (cap->file_fd < 0) {
            cap->write_failed = 1;
            cap->spilled = 1;
            return 0;
        }
        if (cap->buf_len > 0 && write_all(cap->file_fd, (const char *)cap->buf, cap->buf_len) != 0) {
            cap->write_failed = 1;
        }
        if (!cap->write_failed && write_all(cap->file_fd, (const char *)chunk, size) != 0) {
            cap->write_failed = 1;
        }
        cap->buf_len = 0;
        cap->spilled = 1;
        return 0;
    }
    if (!cap->write_failed && write_all(cap->file_fd, (const char *)chunk, size) != 0) {
        cap->write_failed = 1;
    }
    return 0;
}

static void capture_close_file(struct stream_capture *cap) {
    if (cap->pipe_fd >= 0) {
        close(cap->pipe_fd);
        cap->pipe_fd = -1;
    }
    if (cap->file_fd >= 0) {
        if (close(cap->file_fd) != 0) {
            cap->write_failed = 1;
        }
        cap->file_fd = -1;
    }
}

static void capture_free(struct stream_capture *cap) {
    capture_close_file(cap);
    free(cap->buf);
    cap->buf = NULL;
}

static void drain_wakeups(int fd) {
    char buffer[64];
    while (read(fd, buffer, sizeof buffer) > 0) {
    }
}

#if defined(__linux__)
/* Kill every process the kernel re-parented to this subreaper. */
static void kill_orphans(void) {
    DIR *proc = opendir("/proc");
    if (proc == NULL) {
        return;
    }
    long self = (long)getpid();
    struct dirent *entry;
    while ((entry = readdir(proc)) != NULL) {
        char *end = NULL;
        long pid = strtol(entry->d_name, &end, 10);
        if (end == entry->d_name || *end != '\0' || pid <= 0) {
            continue;
        }
        char path[64];
        snprintf(path, sizeof path, "/proc/%ld/stat", pid);
        FILE *file = fopen(path, "r");
        if (file == NULL) {
            continue;
        }
        char line[1024];
        size_t size = fread(line, 1, sizeof line - 1, file);
        fclose(file);
        line[size] = '\0';
        /* The command name may hold spaces and parentheses; the state follows the last ')'. */
        char *name_end = strrchr(line, ')');
        char state = 0;
        long parent = 0;
        if (name_end != NULL && sscanf(name_end + 1, " %c %ld", &state, &parent) == 2 && parent == self) {
            kill((pid_t)pid, SIGKILL);
        }
    }
    closedir(proc);
}

/* Close every descriptor above stderr except `keep`, before exec. */
static void close_inherited(int keep) {
    int descriptors[1024];
    size_t count = 0;
    DIR *listing = opendir("/proc/self/fd");
    if (listing == NULL) {
        return;
    }
    int own = dirfd(listing);
    struct dirent *entry;
    while ((entry = readdir(listing)) != NULL && count < sizeof descriptors / sizeof descriptors[0]) {
        char *end = NULL;
        long fd = strtol(entry->d_name, &end, 10);
        if (end != entry->d_name && *end == '\0' && fd > STDERR_FILENO && fd != keep && fd != own) {
            descriptors[count++] = (int)fd;
        }
    }
    closedir(listing);
    for (size_t index = 0; index < count; ++index) {
        close(descriptors[index]);
    }
}
#else
static void close_inherited(int keep) {
    for (int fd = STDERR_FILENO + 1; fd < 1024; ++fd) {
        if (fd != keep) {
            close(fd);
        }
    }
}
#endif

/* Kill the program's group and every other descendant; 0 once none remains. */
static int kill_descendants(pid_t group) {
    double give_up = now() + CLEANUP_SECONDS;
    for (;;) {
        kill(-group, SIGKILL);
#if defined(__linux__)
        kill_orphans();
#endif
        for (;;) {
            pid_t reaped = waitpid(-1, NULL, WNOHANG);
            if (reaped > 0 || (reaped < 0 && errno == EINTR)) {
                continue;
            }
            if (reaped < 0 && errno == ECHILD) {
                return 0;
            }
            break;
        }
        if (now() >= give_up) {
            return -1;
        }
        pause_briefly();
    }
}

static int probe_loopback(void) {
    struct sockaddr_in address;
    memset(&address, 0, sizeof address);
    address.sin_family = AF_INET;
    address.sin_port = 0;
    if (inet_pton(AF_INET, "127.0.0.1", &address.sin_addr) != 1) {
        return fail("loopback address");
    }
    socklen_t length = sizeof address;
    int server = socket(AF_INET, SOCK_STREAM, 0);
    if (server < 0) {
        return fail("loopback socket");
    }
    if (bind(server, (struct sockaddr *)&address, sizeof address) != 0 || listen(server, 1) != 0 ||
        getsockname(server, (struct sockaddr *)&address, &length) != 0) {
        return fail("loopback listen");
    }
    int client = socket(AF_INET, SOCK_STREAM, 0);
    if (client < 0 || connect(client, (struct sockaddr *)&address, sizeof address) != 0) {
        return fail("loopback connect");
    }
    int accepted = accept(server, NULL, NULL);
    if (accepted < 0) {
        return fail("loopback accept");
    }
    close(accepted);
    close(client);
    close(server);
    puts("loopback-listener ok");
    return 0;
}

static int usage(void) {
    fputs("usage: supervisor -t SECONDS -i STDIN [-o STDOUT -r STDERR [-s SPILL] [-m MAX]] [-e NAME=VALUE]... -- PROGRAM [ARGUMENT]...\n"
          "       supervisor --probe-loopback\n",
          stderr);
    return FAILED;
}

int main(int argc, char **argv) {
    if (argc == 2 && strcmp(argv[1], "--probe-loopback") == 0) {
        return probe_loopback();
    }
    double seconds = 0;
    const char *stdin_path = NULL;
    const char *stdout_path = NULL;
    const char *stderr_path = NULL;
    size_t spill_limit = DEFAULT_SPILL_BYTES;
    size_t max_bytes = DEFAULT_MAX_BYTES;
    char *environment[MAX_ENVIRONMENT];
    size_t environment_count = 0;
    int index = 1;
    for (; index < argc; ++index) {
        if (strcmp(argv[index], "--") == 0) {
            ++index;
            break;
        }
        if (index + 1 >= argc) {
            return usage();
        }
        if (strcmp(argv[index], "-t") == 0) {
            char *end = NULL;
            seconds = strtod(argv[++index], &end);
            if (end == argv[index] || *end != '\0' || !isfinite(seconds) || seconds <= 0) {
                return usage();
            }
        } else if (strcmp(argv[index], "-i") == 0) {
            stdin_path = argv[++index];
        } else if (strcmp(argv[index], "-o") == 0) {
            stdout_path = argv[++index];
        } else if (strcmp(argv[index], "-r") == 0) {
            stderr_path = argv[++index];
        } else if (strcmp(argv[index], "-s") == 0) {
            if (parse_size(argv[++index], &spill_limit) != 0) {
                return usage();
            }
        } else if (strcmp(argv[index], "-m") == 0) {
            if (parse_size(argv[++index], &max_bytes) != 0 || max_bytes == 0) {
                return usage();
            }
        } else if (strcmp(argv[index], "-e") == 0) {
            char *pair = argv[++index];
            char *separator = strchr(pair, '=');
            if (separator == NULL || separator == pair || environment_count == MAX_ENVIRONMENT) {
                return usage();
            }
            environment[environment_count++] = pair;
        } else {
            return usage();
        }
    }
    int capture_mode = (stdout_path != NULL && stderr_path != NULL);
    if (index >= argc || seconds <= 0 || stdin_path == NULL || (stdout_path != NULL) != (stderr_path != NULL) ||
        spill_limit > max_bytes) {
        return usage();
    }

#if defined(__linux__)
    /* The program runs as this user; keep /proc/<supervisor>/fd and ptrace out of its reach. */
    if (prctl(PR_SET_DUMPABLE, 0, 0, 0, 0) != 0) {
        return fail("PR_SET_DUMPABLE");
    }
    /* Orphaned descendants come back to this process rather than escaping to init. */
    if (prctl(PR_SET_CHILD_SUBREAPER, 1, 0, 0, 0) != 0) {
        return fail("PR_SET_CHILD_SUBREAPER");
    }
#endif
    struct sigaction ignore;
    memset(&ignore, 0, sizeof ignore);
    ignore.sa_handler = SIG_IGN;
    sigemptyset(&ignore.sa_mask);
    if (sigaction(SIGPIPE, &ignore, NULL) != 0) {
        return fail("SIGPIPE");
    }
    int wake[2];
    int out_pipe[2] = {-1, -1};
    int error_pipe[2];
    int exec_pipe[2];
    if (private_pipe(wake) != 0 || private_pipe(error_pipe) != 0 || private_pipe(exec_pipe) != 0 ||
        (capture_mode && private_pipe(out_pipe) != 0)) {
        return fail("pipe");
    }
    if (set_status_flag(wake[0], O_NONBLOCK) != 0 || set_status_flag(wake[1], O_NONBLOCK) != 0) {
        return fail("wake pipe");
    }
    wake_write = wake[1];
    struct sigaction child_action;
    memset(&child_action, 0, sizeof child_action);
    child_action.sa_handler = on_child;
    sigemptyset(&child_action.sa_mask);
    child_action.sa_flags = SA_NOCLDSTOP;
    if (sigaction(SIGCHLD, &child_action, NULL) != 0) {
        return fail("SIGCHLD");
    }
    int input = open(stdin_path, O_RDONLY | O_CLOEXEC);
    if (input < 0) {
        return fail("stdin");
    }
    struct stream_capture out_cap;
    struct stream_capture err_cap;
    memset(&out_cap, 0, sizeof out_cap);
    memset(&err_cap, 0, sizeof err_cap);
    out_cap.pipe_fd = -1;
    out_cap.file_fd = -1;
    err_cap.pipe_fd = -1;
    err_cap.file_fd = -1;
    if (capture_mode &&
        (capture_init(&out_cap, out_pipe[0], stdout_path, spill_limit, max_bytes) != 0 ||
         capture_init(&err_cap, error_pipe[0], stderr_path, spill_limit, max_bytes) != 0)) {
        capture_free(&out_cap);
        capture_free(&err_cap);
        return fail("capture buffer");
    }

    double started = now();
    pid_t child = fork();
    if (child < 0) {
        capture_free(&out_cap);
        capture_free(&err_cap);
        return fail("fork");
    }
    if (child == 0) {
        struct sigaction restore;
        memset(&restore, 0, sizeof restore);
        restore.sa_handler = SIG_DFL;
        sigemptyset(&restore.sa_mask);
        sigset_t none;
        sigemptyset(&none);
        int failure = 0;
        if (setsid() < 0 || sigaction(SIGPIPE, &restore, NULL) != 0 || sigaction(SIGCHLD, &restore, NULL) != 0 ||
            sigprocmask(SIG_SETMASK, &none, NULL) != 0 || dup2(input, STDIN_FILENO) < 0 ||
            (capture_mode && dup2(out_pipe[1], STDOUT_FILENO) < 0) || dup2(error_pipe[1], STDERR_FILENO) < 0) {
            failure = errno;
        }
        for (size_t entry = 0; failure == 0 && entry < environment_count; ++entry) {
            char *separator = strchr(environment[entry], '=');
            *separator = '\0';
            if (setenv(environment[entry], separator + 1, 1) != 0) {
                failure = errno;
            }
        }
        if (failure == 0) {
            close_inherited(exec_pipe[1]);
            execv(argv[index], &argv[index]);
            failure = errno;
        }
        ssize_t ignored = write(exec_pipe[1], &failure, sizeof failure);
        (void)ignored;
        _exit(127);
    }
    close(input);
    if (capture_mode) {
        close(out_pipe[1]);
    }
    close(error_pipe[1]);
    close(exec_pipe[1]);
    int launch_error = 0;
    for (;;) {
        ssize_t count = read(exec_pipe[0], &launch_error, sizeof launch_error);
        if (count < 0 && errno == EINTR) {
            continue;
        }
        if (count != 0 && count != (ssize_t)sizeof launch_error) {
            capture_free(&out_cap);
            capture_free(&err_cap);
            return fail("exec status");
        }
        if (count == 0) {
            launch_error = 0;
        }
        break;
    }
    close(exec_pipe[0]);

    double deadline = started + seconds;
    int status = 0;
    int timed_out = 0;
    int finished = 0;
    int end_of_file = 0;
    int broken = 0;
    while (!finished) {
        pid_t reaped = reap_ended(child, &status);
        if (reaped == child) {
            finished = 1;
            break;
        }
        if (reaped < 0) {
            capture_free(&out_cap);
            capture_free(&err_cap);
            return fail("waitpid");
        }
        double remaining = deadline - now();
        if (remaining <= 0) {
            timed_out = 1;
            kill(-child, SIGKILL);
            kill(child, SIGKILL);
            while (waitpid(child, &status, 0) < 0) {
                if (errno != EINTR) {
                    capture_free(&out_cap);
                    capture_free(&err_cap);
                    return fail("waitpid");
                }
            }
            break;
        }
        struct pollfd watched[3];
        nfds_t count = 0;
        int out_slot = -1;
        int err_slot = -1;
        watched[count].fd = wake[0];
        watched[count].events = POLLIN;
        watched[count].revents = 0;
        ++count;
        if (capture_mode && !out_cap.eof) {
            out_slot = (int)count;
            watched[count].fd = out_cap.pipe_fd;
            watched[count].events = POLLIN;
            watched[count].revents = 0;
            ++count;
        }
        if (!(capture_mode ? err_cap.eof : end_of_file)) {
            err_slot = (int)count;
            watched[count].fd = capture_mode ? err_cap.pipe_fd : error_pipe[0];
            watched[count].events = POLLIN;
            watched[count].revents = 0;
            ++count;
        }
        int milliseconds = remaining > 1.0 ? 1000 : (int)(remaining * 1000.0) + 1;
        int ready = poll(watched, count, milliseconds);
        if (ready < 0 && errno != EINTR) {
            capture_free(&out_cap);
            capture_free(&err_cap);
            return fail("poll");
        }
        if (ready > 0 && watched[0].revents) {
            drain_wakeups(wake[0]);
        }
        if (ready > 0 && out_slot >= 0 && watched[out_slot].revents) {
            if (capture_read(&out_cap) < 0) {
                capture_free(&out_cap);
                capture_free(&err_cap);
                return fail("capture stdout");
            }
        }
        if (ready > 0 && err_slot >= 0 && watched[err_slot].revents) {
            if (capture_mode) {
                if (capture_read(&err_cap) < 0) {
                    capture_free(&out_cap);
                    capture_free(&err_cap);
                    return fail("capture stderr");
                }
            } else {
                int relayed = relay(error_pipe[0], &broken);
                if (relayed < 0) {
                    return fail("relay");
                }
                end_of_file = relayed;
            }
        }
    }
    double duration = now() - started;
    if (kill_descendants(child) != 0) {
        capture_free(&out_cap);
        capture_free(&err_cap);
        fputs("btrc supervisor: a descendant of the program survived SIGKILL\n", stderr);
        return FAILED;
    }
    double give_up = now() + CLEANUP_SECONDS;
    while ((capture_mode && !out_cap.eof) || !(capture_mode ? err_cap.eof : end_of_file)) {
        double remaining = give_up - now();
        if (remaining <= 0) {
            capture_free(&out_cap);
            capture_free(&err_cap);
            fputs("btrc supervisor: the program's output stayed open after its processes were killed\n", stderr);
            return FAILED;
        }
        struct pollfd watched[2];
        nfds_t count = 0;
        int out_slot = -1;
        int err_slot = -1;
        if (capture_mode && !out_cap.eof) {
            out_slot = (int)count;
            watched[count].fd = out_cap.pipe_fd;
            watched[count].events = POLLIN;
            watched[count].revents = 0;
            ++count;
        }
        if (!(capture_mode ? err_cap.eof : end_of_file)) {
            err_slot = (int)count;
            watched[count].fd = capture_mode ? err_cap.pipe_fd : error_pipe[0];
            watched[count].events = POLLIN;
            watched[count].revents = 0;
            ++count;
        }
        int ready = poll(watched, count, (int)(remaining * 1000.0) + 1);
        if (ready < 0 && errno != EINTR) {
            capture_free(&out_cap);
            capture_free(&err_cap);
            return fail("poll");
        }
        if (ready > 0 && out_slot >= 0 && watched[out_slot].revents) {
            if (capture_read(&out_cap) < 0) {
                capture_free(&out_cap);
                capture_free(&err_cap);
                return fail("capture stdout");
            }
        }
        if (ready > 0 && err_slot >= 0 && watched[err_slot].revents) {
            if (capture_mode) {
                if (capture_read(&err_cap) < 0) {
                    capture_free(&out_cap);
                    capture_free(&err_cap);
                    return fail("capture stderr");
                }
            } else {
                int relayed = relay(error_pipe[0], &broken);
                if (relayed < 0) {
                    return fail("relay");
                }
                end_of_file = relayed;
            }
        }
    }
    if (capture_mode) {
        capture_close_file(&out_cap);
        capture_close_file(&err_cap);
        if (out_cap.write_failed || err_cap.write_failed) {
            capture_free(&out_cap);
            capture_free(&err_cap);
            fputs("btrc supervisor: failed to write staged output\n", stderr);
            return FAILED;
        }
    }
    if (broken) {
        return FAILED;
    }
    char line[256];
    long long microseconds = (long long)(duration * 1e6);
    if (capture_mode && (out_cap.overflowed || err_cap.overflowed)) {
        int stream_id = out_cap.overflowed ? 1 : 2;
        capture_free(&out_cap);
        capture_free(&err_cap);
        snprintf(line, sizeof line, "%s output-limit %d %lld\n", STATUS_PREFIX, stream_id, microseconds);
        return write_all(STDERR_FILENO, line, strlen(line)) == 0 ? 0 : FAILED;
    }
    if (capture_mode) {
        if (!out_cap.spilled && out_cap.buf_len > 0 &&
            write_all(STDOUT_FILENO, (const char *)out_cap.buf, out_cap.buf_len) != 0) {
            capture_free(&out_cap);
            capture_free(&err_cap);
            return FAILED;
        }
        if (!err_cap.spilled && err_cap.buf_len > 0 &&
            write_all(STDERR_FILENO, (const char *)err_cap.buf, err_cap.buf_len) != 0) {
            capture_free(&out_cap);
            capture_free(&err_cap);
            return FAILED;
        }
    }
    int written = 0;
    if (launch_error != 0) {
        written = snprintf(line, sizeof line, "%s launch-error %d 0", STATUS_PREFIX, launch_error);
    } else if (timed_out) {
        written = snprintf(line, sizeof line, "%s timeout 0 %lld", STATUS_PREFIX, microseconds);
    } else if (WIFEXITED(status)) {
        written = snprintf(line, sizeof line, "%s exit %d %lld", STATUS_PREFIX, WEXITSTATUS(status), microseconds);
    } else if (WIFSIGNALED(status)) {
        written = snprintf(line, sizeof line, "%s signal %d %lld", STATUS_PREFIX, WTERMSIG(status), microseconds);
    } else {
        capture_free(&out_cap);
        capture_free(&err_cap);
        fputs("btrc supervisor: the program neither exited nor was signalled\n", stderr);
        return FAILED;
    }
    if (written < 0 || (size_t)written >= sizeof line) {
        capture_free(&out_cap);
        capture_free(&err_cap);
        return FAILED;
    }
    size_t pos = (size_t)written;
    if (capture_mode && out_cap.spilled) {
        int extra = snprintf(line + pos, sizeof line - pos, " staged-stdout=%zu", out_cap.total_bytes);
        if (extra < 0 || (size_t)extra >= sizeof line - pos) {
            capture_free(&out_cap);
            capture_free(&err_cap);
            return FAILED;
        }
        pos += (size_t)extra;
    }
    if (capture_mode && err_cap.spilled) {
        int extra = snprintf(line + pos, sizeof line - pos, " staged-stderr=%zu", err_cap.total_bytes);
        if (extra < 0 || (size_t)extra >= sizeof line - pos) {
            capture_free(&out_cap);
            capture_free(&err_cap);
            return FAILED;
        }
        pos += (size_t)extra;
    }
    if (pos + 2 > sizeof line) {
        capture_free(&out_cap);
        capture_free(&err_cap);
        return FAILED;
    }
    line[pos++] = '\n';
    line[pos] = '\0';
    capture_free(&out_cap);
    capture_free(&err_cap);
    return write_all(STDERR_FILENO, line, pos) == 0 ? 0 : FAILED;
}
