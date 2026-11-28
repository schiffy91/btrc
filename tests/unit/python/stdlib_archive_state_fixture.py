"""C consumer fixture for stdlib-archive shared-state integration tests."""

PROGRAM_SOURCE = r"""
#include "btrc_stdlib.h"

int archive_grow_shared_state(void);
int archive_verify_program_growth_and_reset(void);
char* archive_make_managed_string(void);
size_t archive_observed_string_live_count(void);
void archive_retain_managed_string(char* value);
void archive_release_managed_string(char* value);

static void noop_destroy(void* object) {
    (void)object;
}

static void no_children(
        void* object, __btrc_field_visit_fn visit_slot, void* context) {
    (void)object;
    (void)visit_slot;
    (void)context;
}

static const __btrc_arc_type suspect_type = {
    .visit = no_children,
    .destroy = noop_destroy,
    .hook = NULL,
    .guard = NULL,
    .raise = NULL,
};
static __btrc_arc_header suspect_node = {
    .rc = 1,
    .edge_rc = 1,
    .live_witness = NULL,
    .type = &suspect_type,
    .incoming = NULL,
    .deferred_next = NULL,
    .suppress_hook = 0,
    .state = __BTRC_ARC_LIVE,
};

int main(void) {
    (void)&__btrc_thread_spawn;
    if (__btrc_string_live_count() != 0
            || archive_observed_string_live_count() != 0) return 30;
    char* archive_value = archive_make_managed_string();
    if (!archive_value || strcmp(archive_value, "archive-owned") != 0) {
        return 31;
    }
    if (__btrc_string_live_count() != 1
            || archive_observed_string_live_count() != 1) return 32;
    (void)__btrc_string_retain(archive_value);
    archive_release_managed_string(archive_value);
    if (strcmp(archive_value, "archive-owned") != 0
            || __btrc_string_live_count() != 1) return 33;
    __btrc_string_release(archive_value);
    if (archive_observed_string_live_count() != 0) return 34;

    char* program_value = __btrc_strcat("program", "-owned");
    archive_retain_managed_string(program_value);
    __btrc_string_release(program_value);
    if (strcmp(program_value, "program-owned") != 0
            || archive_observed_string_live_count() != 1) return 35;
    archive_release_managed_string(program_value);
    if (__btrc_string_live_count() != 0
            || archive_observed_string_live_count() != 0) return 36;

    int status = archive_grow_shared_state();
    if (status != 0) return status;
    if (!__btrc_tls.error_pending || strcmp(__btrc_tls.error_msg, "archive error") != 0) return 5;
    if (__btrc_suspect_count != 1 || __btrc_suspect_cap < 1) return 8;
    __btrc_error_caught();
    if (__btrc_tls.error_pending || __btrc_suspect_count != 0) return 9;
    __btrc_suspect(&suspect_node, no_children, noop_destroy);
    __btrc_error_raise("program error");
    status = archive_verify_program_growth_and_reset();
    if (status != 0) return status;
    return 0;
}
"""
