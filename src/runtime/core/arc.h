#ifndef BTRC_RUNTIME_CORE_ARC_H
#define BTRC_RUNTIME_CORE_ARC_H

/* Public C11 declarations for btrc ARC zeroing weak references and
 * main-thread UI destructor affinity hooks.
 *
 * The corresponding pre-authored helper bodies live in src/runtime/core/arc.c
 * and are materialized by the compiler runtime catalog (manifest.toml). */

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Zeroing weak reference runtime API. */
void* btrc_weak_retain(void* object);
void btrc_weak_release(void* weak_handle);
void* btrc_weak_load(void* weak_handle);
void btrc_weak_store(void** slot, void* new_strong_obj);

/* Main-thread UI destructor affinity API for @ui classes. */
typedef void (*BtrcUiDestroyDispatcher)(void (*destroy_fn)(void*), void* obj);

uint64_t btrc_current_thread_token(void);
void btrc_register_ui_destructor_dispatcher(
    BtrcUiDestroyDispatcher fn, uint64_t ui_thread_token);
void btrc_clear_ui_destructor_dispatcher(void);
void btrc_destroy_on_ui_thread(void (*destroy_fn)(void*), void* obj);

#ifdef __cplusplus
}
#endif

#endif /* BTRC_RUNTIME_CORE_ARC_H */
