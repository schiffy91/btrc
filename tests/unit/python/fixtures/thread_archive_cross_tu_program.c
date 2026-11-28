#include "btrc_stdlib.h"

__btrc_thread_t* archive_spawn_worker_probe(int mode);
int archive_worker_probe_counts(void);

static int caught_body_error(void) {
    if (!__btrc_tls.error_pending || strcmp(__btrc_tls.error_msg, "archive worker body failure") != 0) return 0;
    __btrc_error_caught();
    return 1;
}

int main(void) {
    if (__btrc_thread_join(archive_spawn_worker_probe(1)) || !caught_body_error()) return 10;
    __btrc_thread_free(archive_spawn_worker_probe(2));
    if (!caught_body_error()) return 20;
    if (archive_worker_probe_counts() != 22) return 30;
    __btrc_cycle_state_cleanup();
    return 0;
}
