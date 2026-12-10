/* SDK-free declarations of the separately compiled Windows runtime object
 * windows_os.c (docs/design/windows-os-services.md, "Requests to Claude").
 *
 * Each section below is pasted into an emitted unit like any runtime helper,
 * and windows_os.c includes this file, so both sides compile the same text.
 * Nothing here names an SDK type or macro: emitted user C never sees
 * windows.h. The manifest's [[external_objects]] row binds these sections to
 * windows_os.c, which every build driver compiles and links whole when an
 * emitted unit retains one of them. */
/* btrc-runtime-helper:begin __btrc_windows_launch_types */
/* The launch seam's records. Strings are NUL-terminated UTF-8 borrowed for
 * the call; the runtime copies everything it keeps before __btrc_windows_launch
 * returns and never writes through these pointers.
 *
 * stdin_mode: 0 = the NUL device, 1 = the parent's stdin; nonempty stdin_bytes
 * is a separate source and cannot combine with 1. stdout_mode/stderr_mode:
 * 0 = collect, 1 = stream to the parent's stream, 2 = combine into stdout
 * (stderr only, with stdout collected), 3 = suppress. These equal the public
 * ChildStdin and CommandOutput values.
 *
 * Result state: 0 running, 1 exited, 2 timed out, 3 capture limit, 4 capture
 * I/O failed; launch_failed stays 0, since a launch that fails returns no
 * owner to wait on. Error stage: 0 none, 1 validation, 2 UTF
 * conversion, 3 allocation, 4 executable not found, 5 executable refused (not
 * a launchable PE image), 6 stdio setup, 7 attribute list, 8 job setup,
 * 9 CreateProcessW, 10 job assignment, 11 resume, 12 pipe I/O, 13 wait,
 * 14 termination, 15 unsupported host, 16 environment, 17 working directory,
 * 18 buffer capacity. Error domain: 0 none, 1 validation, 2 Win32
 * (native_code is the GetLastError value), 3 raw NTSTATUS, 4 runtime refusal. Ownership
 * state: 0 none or released, 1 a live owner is retained, 2 poisoned. */
typedef struct __btrc_windows_launch_owner_t __btrc_windows_launch_owner_t;
typedef struct {
    char *executable_utf8;
    char **argv_utf8;
    size_t argc;
    char *cwd_utf8;
    char **environment_overrides_utf8;
    size_t override_count;
    char **environment_unsets_utf8;
    size_t unset_count;
    unsigned char *stdin_bytes;
    size_t stdin_size;
    uint32_t stdin_mode;
    uint32_t stdout_mode;
    uint32_t stderr_mode;
    size_t stdout_limit;
    size_t stderr_limit;
} __btrc_windows_launch_options_t;
typedef struct {
    uint32_t stage;
    uint32_t domain;
    uint32_t native_code;
    uint32_t ownership_state;
} __btrc_windows_launch_error_t;
typedef struct {
    uint32_t state;
    uint32_t native_exit_code;
    uint32_t has_exit_code;
    uint32_t launch_failed;
    uint32_t timed_out;
    uint32_t capture_exceeded;
    uint32_t capture_failed;
    uint64_t stdout_bytes_seen;
    uint64_t stderr_bytes_seen;
    size_t stdout_bytes_retained;
    size_t stderr_bytes_retained;
} __btrc_windows_launch_result_t;
/* btrc-runtime-helper:end __btrc_windows_launch_types */
/* btrc-runtime-helper:begin __btrc_windows_launch */
/* Resolve, validate and start one child, suspended inside a new
 * kill-on-close job, then resume it. Returns 0 with *out set, or nonzero with
 * *out NULL and *error describing the first failure. */
int __btrc_windows_launch(const __btrc_windows_launch_options_t *options,
    __btrc_windows_launch_owner_t **out, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_launch */
/* btrc-runtime-helper:begin __btrc_windows_launch_wait */
/* wait_mode 0 polls, 1 waits until the child completes or timeout_ms
 * (positive) expires, killing the whole job at expiry, 2 waits without a
 * deadline. Returns 0 when *result describes the launch. */
int __btrc_windows_launch_wait(__btrc_windows_launch_owner_t *launch,
    uint32_t wait_mode, uint64_t timeout_ms,
    __btrc_windows_launch_result_t *result,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_launch_wait */
/* btrc-runtime-helper:begin __btrc_windows_launch_copy_output */
/* Copy a completed launch's retained bytes of stream 1 (stdout) or 2
 * (stderr). *written reports the retained size; a NULL buffer with zero
 * capacity only queries it, and a smaller buffer copies nothing and fails. */
int __btrc_windows_launch_copy_output(__btrc_windows_launch_owner_t *launch,
    uint32_t stream, unsigned char *buffer, size_t capacity, size_t *written);
/* btrc-runtime-helper:end __btrc_windows_launch_copy_output */
/* btrc-runtime-helper:begin __btrc_windows_launch_terminate */
/* Terminate the launch's whole job with exit_code. Idempotent. */
int __btrc_windows_launch_terminate(__btrc_windows_launch_owner_t *launch,
    uint32_t exit_code, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_launch_terminate */
/* btrc-runtime-helper:begin __btrc_windows_launch_close */
/* Release a launch. An active launch's job is terminated and its I/O
 * cancelled and drained within timeout_ms. Returns 0 and sets *launch NULL
 * only after everything is released; a NULL owner is success. */
int __btrc_windows_launch_close(__btrc_windows_launch_owner_t **launch,
    uint64_t timeout_ms, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_launch_close */
/* btrc-runtime-helper:begin __btrc_windows_quote_argv_utf8 */
/* Render argv as the CommandLineToArgvW-compatible command line that
 * __btrc_windows_launch passes to CreateProcessW: argv[0] always quoted and
 * free of '"', every other argument quoted only when empty or when it holds
 * whitespace or '"', with backslashes doubled before a quote. *required_units
 * counts the UTF-16 units including the terminating NUL; a NULL buffer with
 * zero capacity only queries it, and a smaller buffer writes nothing. Never
 * invokes a shell. */
int __btrc_windows_quote_argv_utf8(char **argv, size_t argc,
    uint16_t *buffer, size_t capacity_units, size_t *required_units,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_quote_argv_utf8 */

/* btrc-runtime-helper:begin __btrc_windows_supervisor_types */
typedef struct __btrc_windows_supervisor_owner __btrc_windows_supervisor_owner;
/* btrc-runtime-helper:end __btrc_windows_supervisor_types */

/* btrc-runtime-helper:begin __btrc_windows_supervisor_accept */
/* Admit the inherited bootstrap handles and receive one complete INIT within
 * a positive finite budget. Failure releases acquired resources, or retains
 * *out and reports live/poisoned ownership when cleanup cannot finish. */
int __btrc_windows_supervisor_accept(uint64_t startup_timeout_ms,
    __btrc_windows_supervisor_owner **out, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_supervisor_accept */

/* btrc-runtime-helper:begin __btrc_windows_supervisor_copy_startup */
/* Query/copy the canonical INIT payload, without its 16-byte frame header.
 * Includes the token; the caller must scrub its copy. Insufficient capacity
 * reports the required byte count and makes no partial copy. */
int __btrc_windows_supervisor_copy_startup(__btrc_windows_supervisor_owner *owner,
    unsigned char *buffer, size_t capacity, size_t *required_bytes,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_supervisor_copy_startup */

/* btrc-runtime-helper:begin __btrc_windows_supervisor_prepare */
/* Validate and retain the command/environment snapshot, create an unnamed
 * kill-on-close job, hold the private append log, and redirect CRT/native
 * diagnostics to it. No managed command runs during preparation. */
int __btrc_windows_supervisor_prepare(__btrc_windows_supervisor_owner *owner,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_supervisor_prepare */

/* btrc-runtime-helper:begin __btrc_windows_supervisor_ready_wait_commit */
/* READY and the complete authenticated COMMIT share accept's deadline. A
 * failed exchange aborts preparation; no managed command has started. */
int __btrc_windows_supervisor_ready_wait_commit(__btrc_windows_supervisor_owner *owner,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_supervisor_ready_wait_commit */

/* btrc-runtime-helper:begin __btrc_windows_supervisor_ack */
/* Verify the protected record before ACK. After verification, ordinary ACK
 * loss succeeds with delivered=0. Failed cleanup poisons the retained owner.
 * Success scrubs startup storage, so copy_startup must precede this call. */
int __btrc_windows_supervisor_ack(__btrc_windows_supervisor_owner *owner,
    uint32_t *ack_delivered, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_supervisor_ack */

/* btrc-runtime-helper:begin __btrc_windows_supervisor_spawn_managed */
/* Start only after COMMIT, protected publication and completed bootstrap
 * cleanup. An active generation cannot be replaced. A restart gets a new job
 * and the exact retained command/environment snapshot. */
int __btrc_windows_supervisor_spawn_managed(__btrc_windows_supervisor_owner *owner,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_supervisor_spawn_managed */

/* btrc-runtime-helper:begin __btrc_windows_supervisor_poll_managed */
/* Poll never waits. running stays true until the root and all descendants
 * have exited; only then is native_exit_code the root's complete DWORD code. */
int __btrc_windows_supervisor_poll_managed(__btrc_windows_supervisor_owner *owner,
    uint32_t *running, uint32_t *native_exit_code, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_supervisor_poll_managed */

/* btrc-runtime-helper:begin __btrc_windows_supervisor_terminate_managed */
/* Idempotent termination of the current tree; poll or close reaps it. */
int __btrc_windows_supervisor_terminate_managed(__btrc_windows_supervisor_owner *owner,
    uint32_t exit_code, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_supervisor_terminate_managed */

/* btrc-runtime-helper:begin __btrc_windows_supervisor_close */
/* Terminate/reap the managed tree, cancel/drain bootstrap operations, release
 * preparation and scrub storage within one timeout. Only complete release
 * nulls *owner; live state is never freed on timeout. A retained
 * poisoned owner must be left to process teardown, not retried. */
int __btrc_windows_supervisor_close(__btrc_windows_supervisor_owner **owner,
    uint64_t timeout_ms, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_supervisor_close */

/* btrc-runtime-helper:begin __btrc_windows_daemon_file_types */
/* Private daemon files retain verified ancestry and current-user ACLs.
 * The opaque owner holds native handles; no SDK type escapes this interface.
 * Paths/names are strict UTF-8 byte spans. Buffers are borrowed only during
 * synchronous calls. A failed acquisition can retain a poisoned output owner
 * when native cleanup is uncertain; never discard or retry that owner. */
typedef struct __btrc_windows_daemon_file_owner __btrc_windows_daemon_file_owner;
typedef struct {
    uint32_t present, kind; /* kind: regular=0, directory=1, surrogate=2, other=3 */
    uint64_t volume;
    unsigned char file_id[16];
} __btrc_windows_daemon_directory_entry;
enum {
    BTRC_WOS_CONTROL_READ = 0,
    BTRC_WOS_CONTROL_CREATE = 1,
    BTRC_WOS_CONTROL_REMOVE = 2
};
/* btrc-runtime-helper:end __btrc_windows_daemon_file_types */

/* Open a protected directory, optionally creating only its final component.
 * Existing parents need not have the private-leaf ACL, but every ancestor is
 * retained and checked. An existing leaf must already satisfy that ACL; its
 * permissions are never rewritten. Close through daemon_file_close. */
/* btrc-runtime-helper:begin __btrc_windows_daemon_directory_open */
int __btrc_windows_daemon_directory_open(const unsigned char *path, size_t size,
    uint32_t create, __btrc_windows_daemon_file_owner **out, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_directory_open */
/* Copy the canonical path obtained from this held directory. required_bytes
 * includes the NUL. A null/zero query succeeds; a short buffer is untouched.
 * The owner retains one immutable path snapshot for query/copy consistency. */
/* btrc-runtime-helper:begin __btrc_windows_daemon_directory_path */
int __btrc_windows_daemon_directory_path(__btrc_windows_daemon_file_owner *directory,
    unsigned char *buffer, size_t capacity, size_t *required_bytes,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_directory_path */

/* Enumeration owns a bounded cursor. Query/short-copy retains the same entry;
 * a complete copy advances. End succeeds with present=0 and required_bytes=0.
 * Restart discards the pending entry. Each observation reopens relative to the
 * held directory and compares the full identity before returning metadata.
 * Names and snapshots grant no file authority; control opens still check ACLs.
 * All metadata initializes to zero on failure, even for a short name buffer. */
/* btrc-runtime-helper:begin __btrc_windows_daemon_directory_next */
int __btrc_windows_daemon_directory_next(__btrc_windows_daemon_file_owner *directory, uint32_t restart,
    unsigned char *buffer, size_t capacity, size_t *required_bytes,
    __btrc_windows_daemon_directory_entry *entry, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_directory_next */

/* Control files use the same held ancestry and private ACL as verified
 * records. Creation is exclusive and never truncates an existing name.
 * REMOVE grants read plus handle-based disposition, so policy can compare
 * the record while replacements and writers remain excluded. */

/* btrc-runtime-helper:begin __btrc_windows_daemon_control_open */
int __btrc_windows_daemon_control_open(const unsigned char *path, size_t size,
    uint32_t access, __btrc_windows_daemon_file_owner **out, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_control_open */
/* One validated component below a borrowed directory. The new owner retains
 * independent ancestor handles. Optional expected is an enumerated regular
 * file identity and must match all bits after open; creation requires NULL.
 * No absolute/pathname retry is permitted. Parent ownership is unchanged. */
/* btrc-runtime-helper:begin __btrc_windows_daemon_control_open_at */
int __btrc_windows_daemon_control_open_at(__btrc_windows_daemon_file_owner *directory,
    const unsigned char *name, size_t size, uint32_t access,
    const __btrc_windows_daemon_directory_entry *expected,
    __btrc_windows_daemon_file_owner **out, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_control_open_at */
/* Synchronous, offset-based caller-buffer I/O, at most INT_MAX bytes per
 * call. A failed call still reports any bytes transferred. Zero capacity
 * permits a null buffer. Only a newly created control owner permits writes.
 * Flush is explicit; successful write alone does not establish durability. */
/* btrc-runtime-helper:begin __btrc_windows_daemon_file_read */
int __btrc_windows_daemon_file_read(__btrc_windows_daemon_file_owner *file, uint64_t offset,
    unsigned char *buffer, size_t capacity, size_t *transferred,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_file_read */
/* btrc-runtime-helper:begin __btrc_windows_daemon_file_write */
int __btrc_windows_daemon_file_write(__btrc_windows_daemon_file_owner *file, uint64_t offset,
    const unsigned char *buffer, size_t size, size_t *transferred,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_file_write */
/* btrc-runtime-helper:begin __btrc_windows_daemon_file_flush */
int __btrc_windows_daemon_file_flush(__btrc_windows_daemon_file_owner *file,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_file_flush */
/* Commit POSIX disposition through the held handle; closing this owner
 * removes the name even while other readers hold the old file. No pathname
 * or legacy disposition fallback. state: 0 not committed, 1 committed,
 * 2 indeterminate. Success commits disposition, not release of ownership.
 * A committed/indeterminate owner permits only close; never retry a mutation
 * whose outcome is uncertain. Failure retains ownership for explicit close. */
/* btrc-runtime-helper:begin __btrc_windows_daemon_file_dispose */
int __btrc_windows_daemon_file_dispose(__btrc_windows_daemon_file_owner *file, uint32_t *state,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_file_dispose */

/* btrc-runtime-helper:begin __btrc_windows_daemon_log_open */
int __btrc_windows_daemon_log_open(const unsigned char *path, size_t size,
    __btrc_windows_daemon_file_owner **out, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_log_open */
/* btrc-runtime-helper:begin __btrc_windows_daemon_record_open */
int __btrc_windows_daemon_record_open(const unsigned char *path, size_t size,
    const unsigned char token[16], uint32_t supervisor_pid,
    __btrc_windows_daemon_file_owner **out, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_record_open */
/* btrc-runtime-helper:begin __btrc_windows_daemon_file_close */
int __btrc_windows_daemon_file_close(__btrc_windows_daemon_file_owner **file,
    __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_file_close */

/* btrc-runtime-helper:begin __btrc_windows_daemon_file_identity */
/* Snapshot the checked held object's full identity. It grants no authority;
 * pass it to a later relative control open to reject replacements. Failure
 * clears the snapshot and preserves the owner. No pathname is reopened. */
int __btrc_windows_daemon_file_identity(__btrc_windows_daemon_file_owner *file,
    __btrc_windows_daemon_directory_entry *identity, __btrc_windows_launch_error_t *error);
/* btrc-runtime-helper:end __btrc_windows_daemon_file_identity */

/* Windows FileSystem, FileIdentity, Platform, Locale, PipeProcess and
 * BackgroundProcess entries owned by windows_os.c (SDK-free declarations). */
/* btrc-runtime-helper:begin __btrc_win_path_exists */
int __btrc_win_path_exists(const char *path);
/* btrc-runtime-helper:end __btrc_win_path_exists */
/* btrc-runtime-helper:begin __btrc_win_describe_stream */
int __btrc_win_describe_stream(FILE *handle, long long *fields);
/* btrc-runtime-helper:end __btrc_win_describe_stream */
/* btrc-runtime-helper:begin __btrc_win_fs_check_private */
int __btrc_win_fs_check_private(void *handle, int require_protected);
/* btrc-runtime-helper:end __btrc_win_fs_check_private */
/* btrc-runtime-helper:begin __btrc_win_fs_chmod_path */
int __btrc_win_fs_chmod_path(const char *path, int mode);
/* btrc-runtime-helper:end __btrc_win_fs_chmod_path */
/* btrc-runtime-helper:begin __btrc_win_fs_close */
int __btrc_win_fs_close(void *handle);
/* btrc-runtime-helper:end __btrc_win_fs_close */
/* btrc-runtime-helper:begin __btrc_win_fs_create_symlink */
int __btrc_win_fs_create_symlink(const char *target, const char *link);
/* btrc-runtime-helper:end __btrc_win_fs_create_symlink */
/* btrc-runtime-helper:begin __btrc_win_fs_delete */
int __btrc_win_fs_delete(void *handle, int ignore_read_only);
/* btrc-runtime-helper:end __btrc_win_fs_delete */
/* btrc-runtime-helper:begin __btrc_win_fs_describe_handle */
int __btrc_win_fs_describe_handle(void *handle, long long *fields);
/* btrc-runtime-helper:end __btrc_win_fs_describe_handle */
/* btrc-runtime-helper:begin __btrc_win_fs_directory_close */
void __btrc_win_fs_directory_close(void *cursor);
/* btrc-runtime-helper:end __btrc_win_fs_directory_close */
/* btrc-runtime-helper:begin __btrc_win_fs_directory_next */
int __btrc_win_fs_directory_next(void *cursor, char **name);
/* btrc-runtime-helper:end __btrc_win_fs_directory_next */
/* btrc-runtime-helper:begin __btrc_win_fs_directory_open */
void *__btrc_win_fs_directory_open(void *directory);
/* btrc-runtime-helper:end __btrc_win_fs_directory_open */
/* btrc-runtime-helper:begin __btrc_win_fs_duplicate */
int __btrc_win_fs_duplicate(void *handle, void **copy);
/* btrc-runtime-helper:end __btrc_win_fs_duplicate */
/* btrc-runtime-helper:begin __btrc_win_fs_flush */
int __btrc_win_fs_flush(void *handle);
/* btrc-runtime-helper:end __btrc_win_fs_flush */
/* btrc-runtime-helper:begin __btrc_win_fs_flush_directory */
int __btrc_win_fs_flush_directory(void *handle);
/* btrc-runtime-helper:end __btrc_win_fs_flush_directory */
/* btrc-runtime-helper:begin __btrc_win_fs_free */
void __btrc_win_fs_free(void *pointer);
/* btrc-runtime-helper:end __btrc_win_fs_free */
/* btrc-runtime-helper:begin __btrc_win_fs_full_path */
int __btrc_win_fs_full_path(const char *path, char **full);
/* btrc-runtime-helper:end __btrc_win_fs_full_path */
/* btrc-runtime-helper:begin __btrc_win_fs_known_folder */
int __btrc_win_fs_known_folder(int which, char **path);
/* btrc-runtime-helper:end __btrc_win_fs_known_folder */
/* btrc-runtime-helper:begin __btrc_win_fs_lock */
int __btrc_win_fs_lock(void *handle, int wait);
/* btrc-runtime-helper:end __btrc_win_fs_lock */
/* btrc-runtime-helper:begin __btrc_win_fs_message */
char *__btrc_win_fs_message(int code);
/* btrc-runtime-helper:end __btrc_win_fs_message */
/* btrc-runtime-helper:begin __btrc_win_fs_mkdir_path */
int __btrc_win_fs_mkdir_path(const char *path, int mode);
/* btrc-runtime-helper:end __btrc_win_fs_mkdir_path */
/* btrc-runtime-helper:begin __btrc_win_fs_open_at */
int __btrc_win_fs_open_at(void *parent, const char *name, int purpose, int disposition,
    int shape, void *descriptor, void **handle);
/* btrc-runtime-helper:end __btrc_win_fs_open_at */
/* btrc-runtime-helper:begin __btrc_win_fs_open_barrier */
int __btrc_win_fs_open_barrier(const char *path, void **handle);
/* btrc-runtime-helper:end __btrc_win_fs_open_barrier */
/* btrc-runtime-helper:begin __btrc_win_fs_open_path */
int __btrc_win_fs_open_path(const char *path, int purpose, int disposition,
    void *descriptor, void **handle);
/* btrc-runtime-helper:end __btrc_win_fs_open_path */
/* btrc-runtime-helper:begin __btrc_win_fs_open_root */
int __btrc_win_fs_open_root(const char *path, void **handle, int *consumed);
/* btrc-runtime-helper:end __btrc_win_fs_open_root */
/* btrc-runtime-helper:begin __btrc_win_fs_open_stage_at */
int __btrc_win_fs_open_stage_at(void *parent, const char *name, int create,
    void *descriptor, void **handle);
/* btrc-runtime-helper:end __btrc_win_fs_open_stage_at */
/* btrc-runtime-helper:begin __btrc_win_fs_private_descriptor */
int __btrc_win_fs_private_descriptor(int container, void **descriptor);
/* btrc-runtime-helper:end __btrc_win_fs_private_descriptor */
/* btrc-runtime-helper:begin __btrc_win_fs_process_id */
int __btrc_win_fs_process_id(void);
/* btrc-runtime-helper:end __btrc_win_fs_process_id */
/* btrc-runtime-helper:begin __btrc_win_fs_read_at */
int __btrc_win_fs_read_at(void *handle, long long offset, char *buffer, int count, int *received);
/* btrc-runtime-helper:end __btrc_win_fs_read_at */
/* btrc-runtime-helper:begin __btrc_win_fs_read_link */
int __btrc_win_fs_read_link(const char *path, char **target);
/* btrc-runtime-helper:end __btrc_win_fs_read_link */
/* btrc-runtime-helper:begin __btrc_win_fs_real_path_dup */
char *__btrc_win_fs_real_path_dup(const char *path);
/* btrc-runtime-helper:end __btrc_win_fs_real_path_dup */
/* btrc-runtime-helper:begin __btrc_win_fs_remove_recursive_path */
int __btrc_win_fs_remove_recursive_path(const char *path);
/* btrc-runtime-helper:end __btrc_win_fs_remove_recursive_path */
/* btrc-runtime-helper:begin __btrc_win_fs_rename_at */
int __btrc_win_fs_rename_at(void *handle, void *directory, const char *name, int replace);
/* btrc-runtime-helper:end __btrc_win_fs_rename_at */
/* btrc-runtime-helper:begin __btrc_win_fs_rename_path */
int __btrc_win_fs_rename_path(const char *source, const char *destination);
/* btrc-runtime-helper:end __btrc_win_fs_rename_path */
/* btrc-runtime-helper:begin __btrc_win_fs_reserve_temporary_directory */
int __btrc_win_fs_reserve_temporary_directory(const char *template_path, char **path);
/* btrc-runtime-helper:end __btrc_win_fs_reserve_temporary_directory */
/* btrc-runtime-helper:begin __btrc_win_fs_root_length */
int __btrc_win_fs_root_length(const char *path);
/* btrc-runtime-helper:end __btrc_win_fs_root_length */
/* btrc-runtime-helper:begin __btrc_win_fs_same_name */
int __btrc_win_fs_same_name(const char *left, const char *right);
/* btrc-runtime-helper:end __btrc_win_fs_same_name */
/* btrc-runtime-helper:begin __btrc_win_fs_stat_pair */
int __btrc_win_fs_stat_pair(const char *path, int *found_out, int *mode_out,
    long long *size_out, int *uid_out, int *gid_out, long long *mtime_out,
    int *err_out, int *link_found_out, int *link_mode_out, int *link_err_out);
/* btrc-runtime-helper:end __btrc_win_fs_stat_pair */
/* btrc-runtime-helper:begin __btrc_win_fs_temporary_root */
int __btrc_win_fs_temporary_root(char **path);
/* btrc-runtime-helper:end __btrc_win_fs_temporary_root */
/* btrc-runtime-helper:begin __btrc_win_fs_ticks */
long long __btrc_win_fs_ticks(void);
/* btrc-runtime-helper:end __btrc_win_fs_ticks */
/* btrc-runtime-helper:begin __btrc_win_fs_unlink_path */
int __btrc_win_fs_unlink_path(const char *path);
/* btrc-runtime-helper:end __btrc_win_fs_unlink_path */
/* btrc-runtime-helper:begin __btrc_win_fs_unlock */
int __btrc_win_fs_unlock(void *handle);
/* btrc-runtime-helper:end __btrc_win_fs_unlock */
/* btrc-runtime-helper:begin __btrc_win_fs_valid_component */
int __btrc_win_fs_valid_component(const char *name);
/* btrc-runtime-helper:end __btrc_win_fs_valid_component */
/* btrc-runtime-helper:begin __btrc_win_fs_write_all */
int __btrc_win_fs_write_all(void *handle, const char *data, int count);
/* btrc-runtime-helper:end __btrc_win_fs_write_all */
/* btrc-runtime-helper:begin __btrc_win_fs_write_temp_and_replace */
int __btrc_win_fs_write_temp_and_replace(const char *path, const char *candidate,
    const char *data, int total);
/* btrc-runtime-helper:end __btrc_win_fs_write_temp_and_replace */
/* btrc-runtime-helper:begin __btrc_win_hostname */
char *__btrc_win_hostname(void);
/* btrc-runtime-helper:end __btrc_win_hostname */
/* btrc-runtime-helper:begin __btrc_win_preferred_languages */
size_t __btrc_win_preferred_languages(char *buf, size_t cap);
/* btrc-runtime-helper:end __btrc_win_preferred_languages */
/* btrc-runtime-helper:begin __btrc_win_find_executable */
char *__btrc_win_find_executable(const char *executable, const char *cwd,
    char **env_overrides, int env_count, char **env_unsets, int unset_count);
/* btrc-runtime-helper:end __btrc_win_find_executable */
/* btrc-runtime-helper:begin __btrc_win_pipe_open */
void *__btrc_win_pipe_open(const char *executable, char **argv, int argc,
    const char *error_log, const char *cwd, char **env_overrides, int env_count,
    char **env_unsets, int unset_count, int *error_code_out);
/* btrc-runtime-helper:end __btrc_win_pipe_open */
/* btrc-runtime-helper:begin __btrc_win_pipe_pid */
int __btrc_win_pipe_pid(void *session);
/* btrc-runtime-helper:end __btrc_win_pipe_pid */
/* btrc-runtime-helper:begin __btrc_win_pipe_write */
int __btrc_win_pipe_write(void *session, const char *data, int length);
/* btrc-runtime-helper:end __btrc_win_pipe_write */
/* btrc-runtime-helper:begin __btrc_win_pipe_read */
int __btrc_win_pipe_read(void *session, int timeout_ms);
/* btrc-runtime-helper:end __btrc_win_pipe_read */
/* btrc-runtime-helper:begin __btrc_win_pipe_copy_read_bytes */
char *__btrc_win_pipe_copy_read_bytes(void *session, int *length_out);
/* btrc-runtime-helper:end __btrc_win_pipe_copy_read_bytes */
/* btrc-runtime-helper:begin __btrc_win_pipe_close_input */
void __btrc_win_pipe_close_input(void *session);
/* btrc-runtime-helper:end __btrc_win_pipe_close_input */
/* btrc-runtime-helper:begin __btrc_win_pipe_wait */
int __btrc_win_pipe_wait(void *session, int timeout_ms);
/* btrc-runtime-helper:end __btrc_win_pipe_wait */
/* btrc-runtime-helper:begin __btrc_win_pipe_kill */
void __btrc_win_pipe_kill(void *session);
/* btrc-runtime-helper:end __btrc_win_pipe_kill */
/* btrc-runtime-helper:begin __btrc_win_pipe_release */
void __btrc_win_pipe_release(void *session);
/* btrc-runtime-helper:end __btrc_win_pipe_release */
/* btrc-runtime-helper:begin __btrc_win_bg_start */
int __btrc_win_bg_start(const char *executable, char **argv, int argc, const char *cwd,
    char **env_overrides, int env_count, char **env_unsets, int unset_count,
    int stdout_mode, int stderr_mode, int stdin_mode, int *error_code_out);
/* btrc-runtime-helper:end __btrc_win_bg_start */
/* btrc-runtime-helper:begin __btrc_win_bg_reap */
int __btrc_win_bg_reap(int child_pid, int blocking, int *raw_status_out);
/* btrc-runtime-helper:end __btrc_win_bg_reap */
/* btrc-runtime-helper:begin __btrc_win_bg_signal */
int __btrc_win_bg_signal(int child_pid, int kind);
/* btrc-runtime-helper:end __btrc_win_bg_signal */
/* btrc-runtime-helper:begin __btrc_win_bg_kill_and_reap */
void __btrc_win_bg_kill_and_reap(int child_pid);
/* btrc-runtime-helper:end __btrc_win_bg_kill_and_reap */
/* btrc-runtime-helper:begin __btrc_win_cpu_count */
int __btrc_win_cpu_count(void);
/* btrc-runtime-helper:end __btrc_win_cpu_count */
/* btrc-runtime-helper:begin __btrc_win_total_memory_bytes */
unsigned long long __btrc_win_total_memory_bytes(void);
/* btrc-runtime-helper:end __btrc_win_total_memory_bytes */
/* btrc-runtime-helper:begin __btrc_win_desktop_open */
int __btrc_win_desktop_open(const char *path, int reveal);
/* btrc-runtime-helper:end __btrc_win_desktop_open */
