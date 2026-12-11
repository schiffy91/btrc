# Error-return exceptions

Status: design for Checkpoint 2, Wave 4, revised after three reviews and
amended after the step 0 measurement. The decisions D1 to D13 in
`handoff/2026-11-27-antigravity/reviews/exceptions-decisions.md` are binding
and are stated here as the design. No compiler code has changed. Every
`file:line` is against the integration tree, `9d122d763` on
`c2/integration`, which holds the native-adapter lowering split, the
package-archive port and the hosted ABI family layer.

`try`, `catch`, `finally` and `throw` keep their syntax. Today a throw is a
`longjmp` to a `setjmp` frame, and every managed local registers itself in a
thread-local cleanup stack. After this wave a throw sets a per-thread
pending-error flag and returns, each call that can leave the flag set is
followed by `if (...) goto`, and releases are emitted statically at the end
of each scope.

Three things change observably, by decision: an error that escapes a
destructor is fatal (D2), retaining an object under destruction is fatal
outside a destructor's own body (D3), and a callback that throws no longer
jumps across foreign frames (D4). Section 6.3 lists every test that moves.

## Decisions in one place

| | Decision | Sections |
| --- | --- | --- |
| D1 | Stage 4 places every guard, in statement position, with pads and labels. Stage 5 analyses and deletes. It rewrites no expression and creates no temporary. The program-wide exception bit is gone and its "on" shape is unconditional. | 2.5, 2.6, 4.2, 4.5 |
| D2 | An error that escapes `__del__` prints `Unhandled exception: <msg>` and exits 1 at the hook. Releases, drains, flushes and polls never raise. There is no program fact for throwing destructors. | 2.2, 2.7, 6.3 |
| D3 | Two retain forms. The plain form is fatal on a destroying object. The try form sets the pending error and is always followed by a guard. Stage 4 uses the try form only inside a `__del__` method and the generated destroy function (the fallback, adopted after step 0). | 2.8 |
| D4 | Address-taken may-throw functions get a foreign-entry thunk. A per-thread count records btrc frames waiting on a foreign call. Program entries check in their epilogue. `__btrc_native_thread_invoke` has a depth field. The macOS run-loop callbacks catch and stop the application. | 3 |
| D5 | Every managed slot is `NULL` or owned at every program point. | 2.5 |
| D6 | Cycle boundaries are installed in Stage 4 in both compilers. | 2.9 |
| D7 | Names, one Stage 5 order, aligned fall-through predicates, callee classification as data, `error_effect` as a validated set, an exact record grammar, diagnostic text. | 2.4, 4.3, 4.6, 4.7, 4.8 |
| D8 | Module units record constraints. The owner re-solves from bottom on every build. | 4.7 |
| D9 | Boundary fixtures are re-accepted per commit. The switch is an environment variable in every cache key. Module units and a bootstrap under the switch come before the flip. Deletion comes after. | 7 |
| D10 | `__btrc_arc_replace_edge(slot, NULL)` and `__btrc_arc_unlink_edge` are releases: no guard, no try sibling. | 2.2, 2.8 |
| D11 | Interface dispatch has one effect atom per interface method, fed by every implementation, independent of `R`. | 4.3, 4.4 |
| D12 | The traversal callback in generated visit functions is clean. | 4.3 |
| D13 | The `finally` return slot holds its own reference. | 2.7 |

Kept from the first draft: the thread-local pending flag and message,
string exceptions, and a throw in `catch` skipping the sibling `finally`.

## Invariants

- **I1 Error state.** A thread has one pending flag and one message. Only
  `__btrc_error_raise` sets the flag. Only `__btrc_error_caught`,
  `__btrc_error_guard`, a parking boundary (the drain, a generated adapter)
  and `__btrc_error_unhandled` clear it.
- **I2 Zero return.** A btrc function that returns with the flag set
  returns `0`, `NULL`, `(T){0}` or nothing, by its return type.
- **I3 Guards.** A call that can return with the flag set is the last
  evaluation of its statement, and the next statement is its guard. Stage 4
  establishes this. Stage 5 only removes guards.
- **I4 Value isolation.** The value of a guarded call lands in a compiler
  temporary or, when owned, directly in its slot. Nothing else is written
  before the guard passes.
- **I5 Slots.** Every managed slot and slot temporary holds `NULL` or a
  counted reference its frame owns, at every program point after its
  declaration.
- **I6 Pads.** A pad stage releases one slot. A guard names the stage for
  the slots declared before it. Stages run in reverse declaration order and
  end at the enclosing pad, a handler, or the frame exit.
- **I7 Clear on entry.** User code in a `catch`, a `finally`, a destructor
  hook or a generated adapter starts with the flag clear. An error still
  propagating is parked in automatic storage meanwhile.
- **I8 First error wins.** A raise while the flag is set is dropped.
- **I9 No foreign unwind.** No generated construct transfers control across
  a foreign frame. `setjmp`, `longjmp` and `jmp_buf` appear in generated C
  only where user source names them.
- **I10 Zero checks.** A function that cannot throw contains no guard and
  no label this design introduces. Its temporaries may differ from today's
  output.
- **I11 Parity.** For programs in the C-output parity manifest, both
  compilers emit byte-identical C. Both print the same effect facts for
  every corpus program (gate Z5).
- **I12 Realtime.** A realtime function contains no raise and no guard.
- **I13 Fatal retains.** A retain that fails and is not followed by a guard
  does not return.

---

## 1. Today

### 1.1 What is thrown

A btrc exception is a string. `throw expr` coerces its operand to `string`
(Python `ExceptionLowerer.lower_throw`,
`src/compiler/python/ir/lowering/exceptions.py:2329-2352`; self-hosted
`src/compiler/btrc/ir/lowering/Statements.btrc:879-906`). The analyzer type
checks the operand as an ordinary expression and nothing more
(`src/compiler/python/analyzer/statements.py:2536-2539`). The runtime copies
the text into a fixed 1024-byte thread-local buffer, truncating
(`__btrc_copy_error_message`, `src/runtime/core/trycatch.c:54-65`; called at
`:322-323`). `catch (string e)` binds a fresh owned copy of that buffer
(`exceptions.py:2302-2327`; `Statements.btrc:1624-1640`). There is no object
exception, no exception type hierarchy, and no bare `throw;`. A rethrow is
`throw e;` inside the catch.

The grammar allows a type in the catch clause
(`src/language/grammar.ebnf:581-587`) and the AST stores it
(`src/language/ast.asdl:159-161`). The binding is a `char*` either way. This
design keeps all of that.

### 1.2 Runtime entry points

Everything lives in `src/runtime/core/trycatch.c` (351 lines). The manifest
rows are the 23 `category = "trycatch"` helpers in
`src/runtime/core/manifest.toml:807-1012`.

| Symbol | `trycatch.c` | What it does | Called from |
| --- | --- | --- | --- |
| `__btrc_tls` (record) | 9-33 | `try_top`, `try_stack`, `error_msg`, `try_cap`, `launder_slot`, `cleanup_stack`, `cleanup_top`, `cleanup_cap`, plus ARC state | generated C, `cycles.c`, `threads.c`, `mutex.c` |
| `__btrc_try_frame` | 50 | `struct { jmp_buf env; }`; Darwin maps `setjmp` to `_setjmp` at 40-49 | generated `setjmp(...)` |
| `__btrc_copy_error_message` | 54-65 | bounded, overlap-safe copy | throw, finally capture |
| `__btrc_launder` | 83-86 | volatile round trip against a gcc `-O2` store-merge across `setjmp` branches | returns of class pointers inside try |
| `__btrc_push_try` | 89-113 | grow the try stack, allocate a frame | every `try`, every guard below |
| `__btrc_register_cleanup_kind`, `__btrc_register_cleanup`, `__btrc_register_direct_cleanup` | 126-200 | push `{slot, take, fn, visit, try_level, direct}` | every managed local and owned temporary |
| `__btrc_run_cleanup_guarded` | 203-220 | release one entry under its own `setjmp`; a nested throw is swallowed | `__btrc_run_cleanups` |
| `__btrc_arc_guard_hook` | 223-241 | run a callback under a `setjmp` frame, capture its message, restore the ambient message | ARC descriptors, `threads.c:24,140,219,221`, `mutex.c:40,59` |
| `__btrc_raise_captured` | 244-249 | re-raise a captured message through a `raise` callback, else print and `exit(1)` | `threads.c:159,189`, `mutex.c:123,287,344`, spawn capture disposers |
| `__btrc_flush_cycles_guarded` | 252-258 | cycle flush under a guard | `__btrc_run_cleanups` |
| `__btrc_run_cleanups` | 261-297 | take every slot at or above a try level, then release each object not already destroyed, then flush cycles, restoring the primary message after each step | `__btrc_throw` |
| `__btrc_discard_cleanups`, `__btrc_cleanup_mark`, `__btrc_discard_cleanups_to` | 300-317 | pop registrations on normal exit | every scope, every try tail |
| `__btrc_throw` | 320-333 | copy message; no frame: run all cleanups, print `Unhandled exception: %s`, `exit(1)`; else run cleanups for the level, pop, `longjmp` | throw, ARC `raise` field, `threads.c:82`, `mutex.c:232` |
| `__btrc_try_state_cleanup` | 336-350 | free the stacks at thread end | `threads.c:55,224` |

The ARC runtime raises through the same door. `__btrc_arc_raise_unlocked`
(`src/runtime/core/cycles.c:688-692`) calls the type's `raise` callback and
falls back to printing `Unhandled exception: %s` and `exit(1)`. It has twelve
call sites: retain of a destroying object (`:998`, `:1032`, `:1059`, `:1098`,
`:1129`, `:1176`, `:1201`, `:1521`, `:1530`), delete of a shared object
(`:1780`, `:1843`), and the deferred re-raise of a destructor-hook failure
(`:2743`). The lowerers set the descriptor's `raise` field to `__btrc_throw`
when the program uses exceptions
(`src/compiler/python/ir/lowering/ownership.py:2414-2457`;
`src/compiler/btrc/ir/lowering/ownership/ManagedTypes.btrc:705-730`).

The stdlib has no reference to any of these symbols. A grep of `src/stdlib`
for `__btrc_(throw|tls|push_try|run_cleanups|register_cleanup|launder)`,
`setjmp` and `longjmp` returns nothing. Stdlib code throws only with `throw`
statements, so the ABI itself needs no stdlib change. Decisions D2 and D4
do change stdlib behaviour and three stdlib files: sections 3.4 and 5.4.

### 1.3 How the two compilers lower

Both produce the same shapes.

- **`try`/`catch`.** `__btrc_push_try()`, then
  `if (setjmp(__btrc_tls.try_stack[__btrc_tls.try_top]->env) == 0) { try } else { catch }`.
  The try tail discards the level's registrations and decrements `try_top`
  (`exceptions.py:2087`, `2127-2143`, `2182-2188`, `2354-2365`;
  `Statements.btrc:1545`, `1565-1580`, `1659-1663`).
- **`finally` without `catch`.** A synthetic catch copies the message into a
  local `char __btrc_finally_error[1024]` and sets `__btrc_finally_pending`.
  The finally body follows, then a conditional `__btrc_throw` of the saved
  message (`exceptions.py:2146-2150`, `2421-2473`; `Statements.btrc:1593-1615`,
  `1796-1815`).
- **`return`, `break`, `continue` through `finally`.** A `TryJumpFrame`
  records an action code and a return slot, jumps to `__btrc_try_exit_N` or
  `__btrc_catch_exit_N`, runs the finally body once, then dispatches on the
  action (`exceptions.py:2040-2086`,
  `src/compiler/python/ir/lowering/statements.py:736-800`;
  `Statements.btrc:1513-1540`, `1748-1784`).
- **A throw inside a `catch` skips the sibling `finally`.** The corpus pins
  this in `tests/corpus/control_flow/ExceptionsInnerCatchRethrowWithFinally.btrc`.
  A throw inside a `finally` replaces the pending one
  (`ExceptionsThrowFromFinally.btrc`).
- **`return` inside `try`.** The return discards the function's open try
  levels and pops them (`Statements.btrc:929-968`), and a returned class
  pointer goes through `__btrc_launder` (`Statements.btrc:970-990`).
- **ARC unwinding.** When the program contains a `try` or `throw` anywhere,
  every scope takes a mark, every managed local and owned temporary is
  declared `volatile` and registered, and normal exit discards back to the
  mark (`ownership.py:163-190`, `855-968`, `1289-1380`; `Statements.btrc:239-260`;
  `src/compiler/btrc/ir/lowering/ownership/Lifetime.btrc:213-214`). The gate is
  one program-wide bit, `uses_trycatch`
  (`src/compiler/python/ir/lowering/lowerer.py:90-92`;
  `src/compiler/btrc/ir/lowering/Context.btrc:471`).
- **Uncaught throw.** `main` has no wrapper. `__btrc_throw` finds no frame,
  runs every cleanup, prints `Unhandled exception: <message>` to stderr and
  calls `exit(1)` (`trycatch.c:324-328`).
- **Lambdas.** A lambda is a static function with its own isolated cleanup
  and try state (`CleanupScopeState.isolated`, `ownership.py:871-880`). A
  throw inside it is an ordinary `__btrc_throw`.
- **Throw from `__del__`.** The hook runs under the descriptor's `guard`
  (`__btrc_arc_guard_hook`). The drain keeps the first failure, still destroys
  the object, finishes the queue, and re-raises that first failure at the
  release site (`cycles.c:2706-2716`, `2739-2744`). When the release was
  itself part of unwinding, `__btrc_run_cleanup_guarded` swallows the
  re-raise and `__btrc_run_cleanups` restores the primary message
  (`trycatch.c:203-220`, `281-293`).
- **Threads.** The runtime wrapper runs the entry function, the argument
  disposer and the thread's ARC cleanup each under a guard, keeping the first
  message in the handle (`src/runtime/core/threads.c:20-57`). `join` and the
  implicit free of an unjoined handle re-raise it in the joining thread
  (`threads.c:145-164`, `167-190`). A foreign thread enters through
  `__btrc_native_thread_invoke`, which refuses re-entry, discards the
  message and returns `1` (`threads.c:210-228`).
- **Callbacks passed to C.** Generated adapters wrap the btrc body in
  `native_callback_boundary`: push a frame, `setjmp`, and on failure write
  `BTRC native callback failed: <message>` and `abort()`, or run a supplied
  failure block (`exceptions.py:2367-2407`;
  `src/compiler/btrc/ir/lowering/native/Boundary.btrc:202`). A btrc function
  passed as a raw `CFunction` has no boundary, so its throw `longjmp`s over
  the foreign frames to the nearest btrc `try`. The stdlib does this on
  purpose in `src/stdlib/UI/Native/MacOS/MacOSRunLoop.btrc:52-67` and `:100-103`.

### 1.4 The safety planner and where it runs

`setjmp` makes modified automatic objects indeterminate after a `longjmp`
unless they are `volatile`, so both compilers infer `volatile`, copy mutated
parameters into volatile locals, and reject programs whose aliasing they
cannot model. That is `PointerFlow`, `_QualifierSafety`, the effect catalog
and `SetjmpUnitSolver` in `exceptions.py` (2,550 lines, of which the try and
throw lowering is lines 1880-2473), and `SetjmpEffectAnalysis`
(`src/compiler/btrc/ir/optimization/setjmp/Analysis.btrc`, 1,682 lines) with
`SetjmpSafetyPlanner` (`setjmp/Safety.btrc`, 967 lines).

The two compilers run it in different stages:

| Build | Python | Self-hosted |
| --- | --- | --- |
| Whole program | Stage 4: `apply_setjmp_volatility` at `src/compiler/python/ir/lowering/translation_unit.py:208-209` | Stage 5: `self.setjmpSafety.apply(module)` at `src/compiler/btrc/ir/optimization/Optimizer.btrc:84` |
| Module units | between the stages, in `src/compiler/python/application/modules.py:1686-1786` and `:2158-2189` | Stage 5 per unit: `applySolved` at `Optimizer.btrc:138` |

### 1.5 Emitted C today

Source (`c2-wave4-scratch/Before.btrc`, compiled with the reference compiler
at the baseline):

```btrc
int risky(int n) {
    Token t = new Token(n);
    if (n > 2) { throw "too big"; }
    return t.id;
}
int middle(int n) {
    Token held = new Token(n + 10);
    int r = risky(n);
    return r + held.id;
}
int main() {
    int total = 0;
    try { total = middle(1); total = total + middle(5); }
    catch (string e) { print(f"caught {e}"); }
    finally { print("finally"); }
    ...
}
```

Emitted, abridged only where marked:

```c
int risky(int n) {
    int __btrc_cleanup_scope_1 = __btrc_cleanup_mark();
    Token* volatile t = Token_new(n);
    (void)(__btrc_register_cleanup(((void*)(&t)), __btrc_cleanup_take_1, Token_destroy, NULL));
    if (n > 2) {
        (void)(__btrc_throw("too big"));
    }
    int __btrc_ret_3 = t->id;
    struct Token* __btrc_scope_released_2 = t;
    t = NULL;
    (void)(__btrc_arc_release_acyclic(__btrc_scope_released_2, /* descriptor */));
    (void)(__btrc_discard_cleanups_to(__btrc_cleanup_scope_1));
    return __btrc_ret_3;
}

int main(void) {
    volatile int __btrc_cleanup_scope_1 = __btrc_cleanup_mark();
    volatile int total = 0;
    (void)(__btrc_push_try());
    if (setjmp(__btrc_tls.try_stack[__btrc_tls.try_top]->env) == 0) {
        (void)((total = middle(1)));
        /* ... */
        (void)(__btrc_discard_cleanups(__btrc_tls.try_top));
        (void)((__btrc_tls.try_top--));
    } else {
        int __btrc_cleanup_scope_5 = __btrc_cleanup_mark();
        char* volatile e = __btrc_string_adopt(__btrc_strdup(__btrc_tls.error_msg));
        (void)(__btrc_register_direct_cleanup(((void*)(&e)), __btrc_cleanup_take_2, __btrc_string_release_cleanup));
        /* ... */
    }
    (void)(printf("%s\n", __btrc_string_or_empty("finally")));
    /* ... */
}
```

`middle`, which contains no `try` and no `throw`, still pays a mark, a
registration through a function pointer, and a discard. So does every
function with a managed local in any program that mentions `try` once.

---

## 2. The new ABI

### 2.1 The choice: a thread-local pending-error slot

`__btrc_tls` gains `int error_pending`, `int foreign_wait` and
`int native_entry_depth`, and keeps `char error_msg[1024]`. A may-throw
function has the C signature it has today.

| Constraint | Hidden out-parameter | Changed return type | Thread-local slot |
| --- | --- | --- | --- |
| C callback signatures that cannot change | Needs a thunk per callback, and the thunk can only park the error in thread-local state | Same | Works unchanged |
| Indirect calls: `CFunction<R, Args...>` is the only callable type and renders as a bare C function pointer (`src/compiler/python/ir/lowering/types.py:176-177`) | The call site cannot know whether to pass the parameter | The call site cannot know which type comes back | The call site tests the slot. A C callee never sets it |
| Interface dispatch through vtables (`src/compiler/python/ir/lowering/classes.py:135-240`) | Every implementation takes the parameter | Every implementation returns the wrapper | Unchanged vtables |
| Generics | Monomorphized; each instance has its own effect | Same | Same |
| `extern` C functions | Unaffected | Unaffected | Unaffected |
| Module units and archives | A stale may-throw fact is a signature mismatch | Same | A stale fact is a missing check |
| Success-path cost | one register, one branch | one branch, wider returns | one thread-local load and one branch per surviving guard |

The out-parameter is faster per check, but `CFunction` erases the effect, so
it needs the slot anyway for every indirect call and callback. One
convention in two compilers is the parity surface the wave can carry.

A missing check is not harmless: the caller would go on with a zero value
and may dereference a `NULL` result. So stale facts must be impossible, not
tolerated. Section 4.7 re-solves the facts from recorded constraints on
every build.

Checks name `__btrc_tls.error_pending` directly, as generated code names
`__btrc_tls.try_top` today. The record exists so the C compiler folds a
function's accesses into one address lookup (`trycatch.c:2-8`). A function
with no surviving guard touches no thread-local state.

### 2.2 Runtime surface

`src/runtime/core/errors.c` replaces `trycatch.c`, category `errors`.

| Helper | Signature | Behaviour |
| --- | --- | --- |
| `__btrc_tls_state` | record | Adds `error_pending`, `foreign_wait`, `native_entry_depth`. Loses `try_top`, `try_stack`, `try_cap`, `launder_slot`, `cleanup_stack`, `cleanup_top`, `cleanup_cap` at deletion (step 17). |
| `__btrc_copy_error_message` | unchanged | unchanged |
| `__btrc_error_raise` | `void (const char*)` | If the flag is set, return (I8). Else copy the message (`"Unknown exception"` for `NULL`) and set the flag. |
| `__btrc_error_caught` | `void (void)` | Handler entry, called after the handler has copied the message out. Clears the flag, then runs `__btrc_flush_cycles()`. |
| `__btrc_error_unhandled` | `_Noreturn void (void)` | Copies the message to automatic storage, clears the flag, runs `__btrc_flush_cycles()`, prints `Unhandled exception: %s\n` to stderr, `exit(1)`. |
| `__btrc_error_guard` | `int (hook, object, error, capacity)` | The capturing boundary for threads. Parks an ambient error, increments `foreign_wait`, calls `hook(object)`, decrements, copies and clears any new error, restores the ambient one. Returns `1` on failure. |
| `__btrc_arc_hook_guard` | `int (hook, object, error, capacity)` | The descriptor's `guard` for destructor hooks (D2). Calls the hook, and if the flag is set afterwards calls `__btrc_error_unhandled()`. The drain has already parked any ambient error (below), so the hook starts with the flag clear. Always returns `0`. |
| `__btrc_error_reraise` | `void (raise, message)` | Calls `raise(message)` and returns; with no `raise`, prints and exits. Replaces `__btrc_raise_captured`. |
| `__btrc_program_cycle_boundary` | `void (void)` | `__btrc_flush_cycles()`. A distinct row so Stage 5 can delete the program boundary by callee name (2.9). |

Changes outside `errors.c`:

- **Drain (D2).** `__btrc_arc_drain_deferred` drops `first_error`,
  `first_raise` and the re-raise (`cycles.c:2684-2716`, `2739-2744`). It calls
  `type->guard(type->hook, object, NULL, 0)` and then `type->destroy`. A hook
  failure never returns from the guard. When the flag is set on entry, the
  drain parks that error in automatic storage for its whole run and
  restores it on exit, so hooks, destroy functions and the foreign releases
  they make all run with the flag clear. After `type->destroy(object)` it
  tests the flag and calls `__btrc_error_unhandled()` if it is set, which
  makes an error leaving a destroy function fatal like one leaving a hook. `__btrc_flush_cycles`,
  `__btrc_poll_cycles`, `__btrc_arc_topology_cleanup`,
  `__btrc_arc_topology_complete` and `__btrc_arc_abandon_graph` therefore
  never raise.
- **Retains (D3, D10).** `__btrc_arc_retain`, `__btrc_arc_retain_edge`,
  `__btrc_arc_adopt_edge`, `__btrc_arc_unlink_edge` and
  `__btrc_arc_replace_edge` are the helpers with a "cannot retain destroying
  managed object" site (`cycles.c:998`, `1032`, `1059`, `1098`, `1129`, `1176`,
  `1201`, `1521`, `1530`). Each plain form prints
  `Unhandled exception: cannot retain destroying managed object` and exits 1
  there. Four gain a sibling row that unlocks, calls `__btrc_error_raise`
  and returns its failure value: `__btrc_arc_try_retain`,
  `__btrc_arc_try_retain_edge`, `__btrc_arc_try_adopt_edge` and
  `__btrc_arc_try_replace_edge`. `__btrc_arc_unlink_edge` is a release and
  has none. `__btrc_arc_try_replace_edge` is for a non-`NULL` replacement
  only; with `NULL` the call is a release and uses the plain helper (2.8).
- **Delete.** `__btrc_arc_destroy_slot` and `__btrc_arc_destroy_edge`
  (`cycles.c:1780`, `1843`) call `__btrc_error_raise` and return.
- **Threads.** The wrapper uses `__btrc_error_guard` for the entry only.
  Disposers and thread ARC cleanup cannot raise and run unguarded
  (`threads.c:20-57`). `raise_worker` is `__btrc_error_raise`. `join` and the
  implicit free call `__btrc_error_reraise` and return (`threads.c:145-190`).
  The wrapper increments `native_entry_depth` for the thread's life.
- **Mutex.** The value callbacks are a retain and a release. The retain is
  the plain form, the release cannot raise, so the Mutex helpers cannot
  raise. The guards and `__btrc_raise_captured` calls at `mutex.c:33-62`,
  `115-123`, `254-290`, `311-346` go.
- **Native thread invoke (D4).** Section 3.5.
- **Descriptor.** `__btrc_arc_type` keeps its layout (`cycles.c:37-50`).
  `guard` is `__btrc_arc_hook_guard` when the type has a hook. `raise` is
  `__btrc_error_raise` in every generated descriptor. Hand-written fixtures
  may install their own returning `raise`.
- **Thread token.** Adapters use `&__btrc_tls.try_top` as a thread identity
  (seven sites in `src/compiler/python/ir/lowering/native/{boundary,c,com,java}.py`;
  the matching sites in `src/compiler/btrc/ir/lowering/native/{Boundary,C,Com,Java,Objc}.btrc`).
  They switch to `&__btrc_tls.error_pending`.

**`error_effect` (D7).** A list-valued manifest field, generated into both
catalogs like `realtime_effect`. Its only member in this wave is `"raise"`:
the helper can return with the flag set.

| `error_effect` | Rows |
| --- | --- |
| `["raise"]` | the four `__btrc_arc_try_*` rows, `__btrc_arc_destroy_slot`, `__btrc_arc_destroy_edge`, `__btrc_thread_join`, `__btrc_thread_free` |
| `[]` (reaches a raise and contains it) | `__btrc_error_guard`, `__btrc_arc_hook_guard`, `__btrc_error_reraise`, `__btrc_thread_spawn`, `__btrc_native_thread_invoke` |
| absent | every other row |

The generator (`src/compiler/codegen/runtime.py`) rejects the manifest when
a row whose transitive `dependencies` reach `__btrc_error_raise` has no
`error_effect`, when a row with one does not reach it, or when
`__btrc_arc_drain` or any row that depends on it reaches
`__btrc_error_raise`. That last rule is D2 as a build check.

**One runtime, two lowerings, until deletion.** The runtime sources test
`BTRC_ERROR_RETURN`. Where behaviour differs (the plain retains, the drain,
the thread wrapper, the Mutex guards, the native-thread admission test) the
old code is the `#else` branch. Both emitters print
`#define BTRC_ERROR_RETURN 1` as the first line of every unit when the
module's `error_return` flag is set (7.2, step 6). New helpers are
`static inline`, so a default-mode unit that carries one unused raises no
warning. Step 17 removes the `#else` branches and the define.

### 2.3 IR

No new node kind.

| Change | Python `src/compiler/python/ir/nodes.py` | Self-hosted `src/compiler/btrc/ir/Model.btrc` |
| --- | --- | --- |
| Pairs a call with its guard: the label the next statement jumps to | `IRCall.unwind: str = ""` (`:202-210`) | `IRCallPayload.unwind` (`:126-139`) |
| Frame-exit label | `IRFunctionDef.error_exit: str = ""` (`:747-760`) | `IRFunction.errorExit` (`:877-900`) |
| Role, set in Stage 4: `""`, `"program_entry"`, `"foreign_entry"`, `"native_adapter"`, `"destructor_hook"`, `"destroy"`, `"visit"`, `"interface_dispatch"` | `IRFunctionDef.role: str = ""` | `IRFunction.role` |
| On an interface implementation thunk (`__btrc_interface_impl_*`, `src/compiler/python/ir/lowering/classes.py:204`; `src/compiler/btrc/ir/lowering/Declarations.btrc:1006`): the dispatcher it implements | `IRFunctionDef.implements: str = ""` | `IRFunction.implements` |
| Solved effect, set in Stage 5 | `IRFunctionDef.may_throw`, `IRFunctionDecl.may_throw` (`:432-440`) | `IRFunction.mayThrow`, `IRFunctionDecl.mayThrow` (`:985-996`) |
| Lowering mode, transitional | `IRModule.error_return: bool` | `IRModule.errorReturn` |
| Removed at step 17 | `IRCleanupSlot` (`:162-175`), `IRCall.cleanup_slot`, `IRVarDecl.cleanup_slot`, `IRFunctionDef.requires_cycle_boundary` | `IRCleanupSlot` (`:7`), `cleanupSlot` (`:128`, `:144`), `setjmpInferredVolatile` (`:149`, `:740`) |

A guard is exactly:

```
IRIf(condition = IRFieldAccess(IRVar("__btrc_tls"), "error_pending"),
     then_block = IRBlock([IRGoto(name = L)]),
     else_block = None)
```

and it follows a statement whose last evaluation is an `IRCall` with
`unwind = L`. The foreign-wait bracket is
`IRExprStmt(IRUnaryOp("++", IRFieldAccess(IRVar("__btrc_tls"), "foreign_wait")))`
before that statement and the matching `--` between it and the guard. The
emitter formats these nodes as it does now. It ignores `unwind`.

### 2.4 Names (D7)

Both compilers draw temporaries and labels from one module-wide counter
(`src/compiler/python/ir/lowering/session.py:167-170`;
`src/compiler/btrc/ir/lowering/Context.btrc:262`) and renumber per function
in Stage 5. Today renumbering covers variables only
(`src/compiler/python/ir/optimizer.py:915-980`;
`src/compiler/btrc/ir/optimization/Optimizer.btrc:1440`), and the
counters already diverge because btrcc lowers every generic-instance member
(`Model.btrc:886-890`). So:

- **Renumbering covers labels.** `IRLabel.name`, `IRGoto.name`,
  `IRCall.unwind` and `error_exit` join the existing per-function sequence.
  A name is numbered at its first occurrence in the existing traversal,
  where a goto, a label and an `unwind` each count as an occurrence at their
  statement. Source labels written by the user are not renumbered.
- **Stage 5 allocates no name.** The error-effect owners create no
  temporary (D1). The one exception is loop versioning
  (`ir/optimization/loops.py`, `Loops.btrc`), which names the labels of a
  copied loop and its hoisted data pointers from the module's temporary
  names before renumbering, so renumbering treats them like any other
  generated name.
- **Prefixes**, one per purpose:

| Prefix | What | Allocated when |
| --- | --- | --- |
| `__btrc_unwind` | one pad stage | the scope closes, innermost stage last |
| `__btrc_scope_end` | the label after a pad region | the scope closes, after its stages |
| `__btrc_catch` | handler entry | the `try` statement opens |
| `__btrc_try_end` | after the catch body | the `try` statement opens, after `__btrc_catch` |
| `__btrc_finally_entry` | error entry to a `finally` | the `try` statement opens |
| `__btrc_finally_body` | normal entry to a `finally` | after `__btrc_finally_entry` |
| `__btrc_error_exit` | frame exit | the function body closes |
| `__btrc_try_exit`, `__btrc_catch_exit`, `__btrc_finally_action`, `__btrc_finally_return`, `__btrc_finally_pending`, `__btrc_finally_error` | unchanged | unchanged (`exceptions.py:2013-2052`) |
| `__btrc_call_result`, `__btrc_call_operand` | unchanged | unchanged (`calls.py:305`, `355`) |
| `__btrc_retain_scratch` | D5 scratch | before the retain it feeds |
| `__btrc_cond_value` | value of a conditional with a guarded arm | when the conditional is lowered |
| `__btrc_loop_first` | first-iteration flag of a rewritten loop | when the loop header is placed |
| `__btrc_entry` | foreign-entry thunk, suffixed with the target's name, not a number | first reference to the target |

Because every generated name is renumbered, allocation order does not reach
the emitted C. It is fixed anyway so one compiler's IR dumps are stable.

### 2.5 Slots and pads (D5)

Every site that registers a cleanup today becomes one slot of the enclosing
scope. `CleanupScopeState` (`ownership.py:855-968`) keeps its per-scope stack
and holds the slot list in place of a runtime marker. `CleanupSlotRegistry`
(`ownership.py:150-190`) and the `__btrc_cleanup_take_N` adapters go. The
self-hosted owners are `Statements.btrc:239-260` and
`ownership/Lifetime.btrc:213-214`.

**The slot rule.** A slot is a managed local, an owned operand or result
temporary, a kept operand, a return slot, a catch binding, a partially
constructed `self`, a thread handle, a topology token, or a piece of
native adapter state (a lease, a pinned context, a JNI frame, a native
handle). Adapter state is the largest kind in the step 0 audit, 64 rows in
each lowerer, and each row keeps the release its registration names today.

1. Every slot is declared with a `NULL` initializer, or with a single call
   whose result is owned as its initializer. No slot is declared
   uninitialized, including temporaries hoisted in front of a loop for its
   condition or update. That is what breaks today for
   `do { ... } while (mk(i).id < n)`, where `__btrc_call_operand_N` is
   declared before the `do` and first assigned in the condition.
2. A borrowed value never enters a slot. `Node me = self;` lowers to
   `Node* me = NULL; Node* __btrc_retain_scratch_N = self; <retain scratch>; me = __btrc_retain_scratch_N;`.
   The lowerer already uses this shape for kept operands
   (`calls.py:315-325`). Today's `me = self; retain(me); register(&me)` goes.
3. An owned call result is assigned straight into its slot, and the guard
   follows: `slot = call(...); if (pending) goto U_k;` with the slot covered
   by `U_k`. The callee returned `NULL` if it failed (I2), and an owned
   value if the flag was already set for another reason, so the pad is right
   either way.
4. A move, handoff or release sets the slot to `NULL`, as now
   (`calls.py:327-341`, `381-391`; `ownership.py:1376-1392`).

Slots are not `volatile`. `declaration.is_volatile = True` at
`ownership.py:177`, the `volatile` on call results at `calls.py:356-360`, and
`ownership/Calls.btrc:178` go.

**The pad.** A scope with slots `s1..sn` in declaration order lowers to:

```
{
    <body>                               // guards and raises name U_k
    <normal exit releases>               // unchanged
    IRGoto(E)                            // only if the body may fall through
    IRLabel(U_n)  <take and release s_n>
    ...
    IRLabel(U_1)  <take and release s_1>
    IRLabel(U_0)  IRGoto(<continuation>)
    IRLabel(E)                           // only with the IRGoto above
}
```

- A guard or raise names `U_k` where `k` is the number of the scope's slots
  declared textually before it. Staging is needed because a jump over a
  later declaration skips its initializer. It is sound because a `goto` past
  a managed declaration is already rejected, so control reaches a guard only
  through the declarations before it, and those hold `NULL` or an owned
  value by the slot rule.
- A scope with no slot has no stages. Its guards name the parent's stage
  directly.
- Take and release is the statement group `release_scope` emits for an early
  return (`ownership.py:1149-1180`): copy, set the slot to `NULL`, release
  the copy. The release is the one the slot's registration names today:
  ARC release, `__btrc_string_release`, `__btrc_thread_free`,
  `__btrc_arc_abandon`, a native release function, or
  `__btrc_arc_topology_cleanup`. Releases cannot raise (D2), so a pad
  contains no guard.
- Stage order is reverse declaration order. For temporaries this differs
  from today's reverse registration order. Both are valid: every slot is
  independently owned.
- `U_0` continues at the parent scope's stage for the parent slots declared
  before this scope opened, at the handler label for the outermost scope of
  a `try` body, or at the frame exit.
- The frame exit is `IRLabel(error_exit)` followed by `IRReturn` of the zero
  value. In a `program_entry` function it is
  `IRExprStmt(IRCall("__btrc_error_unhandled"))`.
- "May fall through" is the aligned predicate of section 4.6.

**Barrier bodies.** A jump out of an `IRObjectiveCAutoreleasePool`,
`IRObjectiveCExceptionBoundary` or `IRCxxExceptionBoundary` body is rejected
(`src/compiler/python/ir/verifier.py:195-196`;
`src/compiler/btrc/ir/Emitter.btrc:1568`). Such a body is a scope whose `U_0`
is a label at the end of the body, with no goto. The statement after the
barrier is a guard to the enclosing stage.

**Variable-length arrays.** Both lowerers already nest the rest of a
statement list, cleanup included, in a block opened at a variably modified
declaration (`nodes.py:1081-1104`;
`src/compiler/btrc/ir/lowering/ControlFlow.btrc:27-44`). The nested block is
a scope with its own pad, so no jump enters an array's scope.

**The exception bit's readers.** `uses_trycatch`, `program_has_exceptions`,
`exception_cleanup_active()`, `cross_function_enabled` and
`exceptionsAreEnabled()` are deleted. Each reader takes its "on" branch
unconditionally, with registration replaced by slot declaration:

| Reader | Today when on | After |
| --- | --- | --- |
| `calls.py:360,369-391`; `ownership/Calls.btrc:71,179,187-200` | owned result gets a volatile temp, a registration and a handoff temp | owned result gets a `NULL`-initialized slot temp and the handoff; no `volatile` |
| `expressions.py:266,309,1911,3550`; `Expressions.btrc:740,890,2142,2334` | owned intermediate values are protected | always a slot |
| `collections.py:167,170,176,889`; `ownership/CycleBoundaries.btrc:641-682` | collection boundary registers `__btrc_cycle_owner` or the topology token | always a slot; the mark and discard go |
| `gpu.py:605,1997` | owned GPU projections and results are registered | always a slot |
| `ownership.py:862-912,1292,1328,1351,1515,1525,2159,2167,2650`; `ownership/Lifetime.btrc:516-549,794`; `Statements.btrc:1323,1707,1716` | scope marks, registrations, finally return slot protection | slot lists; the return slot is a slot of the `try` statement's scope |
| `ownership.py:2437`; `ownership/ManagedTypes.btrc:726` | descriptor `raise` is `__btrc_throw` | `raise` is always `__btrc_error_raise` |
| `lowerer.py:96-98,114,134,225`; `translation_unit.py:756-800`; `Context.btrc:47,72,150,469,471`; `Lowerer.btrc:191-196`; `Declarations.btrc:2203` | computes and threads the bit | deleted |
| `modules.py:1219`; `ModuleUnits.btrc:1240` | `trycatch` program-fact section | deleted, with no replacement |

So every program with an owned call result changes text, in both compilers
alike.

### 2.6 Guard placement in Stage 4 (D1)

Stage 4 puts every guarded call into statement position and emits its
guard. The owner is `ExceptionLowerer` (`ir/lowering/exceptions.py`;
`ir/lowering/Exceptions.btrc`, extracted at step 8).

**Which calls are guarded.** The classification is data (4.3). Stage 4
guards a call unless its callee is a catalog row without `"raise"`, a hosted
row that is not callback-capable, a `realtime_safe_externals` name, or the
call sits in a realtime function.

**What expression lowering must produce.** Three obligations on the typed
lowerers, all extensions of what they do when the exception bit is on:

- **G1.** A guarded call whose value is used is an element of a comma
  sequence of the form `t = call`, where `t` is a declared compiler
  temporary (`CallBoundaryLowerer._append_typed_result`, `calls.py:353-391`;
  `ownership/Calls.btrc`), or it is the initializer of an `IRVarDecl`. A
  guarded call whose value is unused is a bare element or a bare
  `IRExprStmt`.
- **G2.** A conditional whose non-first operand contains a guarded call
  (`a && b`, `a || b`, `c ? x : y`, null coalescing, optional chaining) is
  lowered with its value in a declared `__btrc_cond_value_N`:
  the element `IRTernary(c, (v = x), (v = y))` with its value unused,
  followed by `v`. For `&&` and `||` the first element is `v = !!(a)` and
  the second is `IRTernary(v, (v = !!(b)), 0)` or its negation.
- **G3.** Every operand evaluated before a guarded call in the same full
  expression, if it has a side effect, is already in a temporary. The
  operand evaluation both lowerers use for calls does this
  (`OperandEvaluation`, `calls.py:224-341`).

**Placement.** After a statement is lowered, and only if it contains a
guarded call, `ExceptionLowerer.place` rewrites it into a statement list.
The walk is defined on C evaluation order as the emitter prints it:
post-order, children left to right in print order. That fixes the one
traversal difference between the compilers (Python visits a declaration's
`init` before `array_size`, `nodes.py:815-816`; btrc the reverse,
`Emitter.btrc:1613-1656`): placement visits `array_size` first, as printed.

| Input | Output |
| --- | --- |
| `IRStmtExpr(decls, result)` | each declaration as an `IRVarDecl` statement, in order; then `result` is placed |
| comma element `t = call` with `unwind = L`, owned or not | `IRExprStmt(t = call)`; guard to `L` |
| comma element or statement that is a bare guarded call | `IRExprStmt(call)`; guard |
| comma element `IRTernary(c, x, y)` with unused value and a guarded call inside | `c` placed; `IRIf(c', then = x placed, else = y placed)`; a literal arm places to nothing |
| any other comma element | placed recursively; emitted as an `IRExprStmt` if it has a side effect |
| last comma element | placed; its residue is the sequence's value |
| any other node with a child that produced statements | children placed left to right; the node keeps the residues. An earlier sibling whose residue has a side effect (a call, an assignment, `++`, `--`) is an internal error, because G3 was violated |
| `&&`, `\|\|`, `?:` whose non-first operand would produce statements, outside the G2 form | internal error |
| `IRVarDecl(T x = E)` | statements of `E`, then the declaration with the residue. With `E` a guarded call directly: the declaration, then the guard |
| `IRExprStmt`, `IRAssign`, `IRReturn`, the condition of `IRIf`, the value of `IRSwitch` | statements of the operand before the statement; the residue in place |
| `while (C)` with a guarded call in `C` | `while (1) { <C placed> if (!C') break; body }` |
| `for (I; C; U)` with a guarded call in `C` only | `I; for (;; U) { <C placed> if (!C') break; body }` |
| `do body while (C)` with a guarded call in `C` | `bool f = true; for (;;) { if (!f) { <C placed> if (!C') break; } f = false; body }` |
| `for (I; C; U)` with a guarded call in `U` | `I; bool f = true; for (;;) { if (!f) { <U placed> U'; } f = false; <C placed> if (!C') break; body }` |

`f` is `__btrc_loop_first_N`. The loop forms need no label and leave
`break` and `continue` meaning what they meant. A statement with no guarded
call is not touched.

Around a guarded indirect call or a guarded call to a callback-capable
foreign function, placement also emits the foreign-wait bracket (2.3).

Placement creates no temporary for a call value. G1 already put it in a
typed one. That is why an untyped pass suffices.

Gate P1 (6.4) runs one table of source snippets, one row per line above,
through both compilers and compares the C.

### 2.7 Lowering each construct

**`throw e`.** The operand is prepared as a `string` (unchanged). If owned,
its temporary is a slot. Then
`IRExprStmt(IRCall("__btrc_error_raise", [operand]))` and `IRGoto(U_k)`. The
pad releases the operand after the runtime has copied the text.

**`try { B } catch (string e) { C }`.**

```
IRBlock [
    B'                                   // B's outermost U_0 is IRGoto(L_catch)
    IRGoto(L_end)                        // if B' may fall through
    IRLabel(L_catch)
    IRBlock [ IRVarDecl("char*", e, __btrc_string_adopt(__btrc_strdup(__btrc_tls.error_msg)))
              IRExprStmt(IRCall("__btrc_error_caught"))
              C' ]                       // e is a slot of the catch scope
    IRLabel(L_end)
]
```

The binding copies the message before `__btrc_error_caught` clears the flag
and flushes cycles, because a destructor run by that flush may raise and
catch internally and overwrite the buffer. Guards and raises in `C'` unwind
to the handler enclosing the whole statement. They never name `L_catch` or
the sibling `finally`.

**`try { B } finally { F }`.** The `__btrc_finally_error[1024]` and
`__btrc_finally_pending` locals stay (`exceptions.py:2421-2432`).

```
B'                                       // U_0 is IRGoto(L_fin_err)
IRGoto(L_fin)
IRLabel(L_fin_err)
IRAssign(pending_local, true)
IRExprStmt(__btrc_copy_error_message(finally_error, sizeof finally_error, __btrc_tls.error_msg))
IRExprStmt(IRCall("__btrc_error_caught"))
IRLabel(L_fin)
F'                                       // flag clear (I7)
IRIf(pending_local) [ IRExprStmt(__btrc_error_raise(finally_error)); IRGoto(<enclosing U_k>) ]
<return/break/continue dispatch, unchanged>
```

A throw in `F'` unwinds to the enclosing handler and so replaces the parked
error, as `ExceptionsThrowFromFinally.btrc` requires.

**`try`/`catch`/`finally`.** The catch form, then `F'` and the dispatch.
Errors from `C'` leave without running `F'`.

**`return`, `break`, `continue` through `finally`.** `TryJumpFrame`, the
action variable, the return slot and the two exit labels are unchanged
(`exceptions.py:2040-2086`; `Statements.btrc:1513-1540`). The managed return
slot is already declared `= NULL` before the try
(`exceptions.py:2057-2069`). One thing changes (D13): today a `return` of a
branch local stores the local's pointer in the return slot without a count
(`ownership.py:2640`; `Statements.btrc:1315`), so for a moment two slots hold
one reference. Under the slot rule the return slot holds its own reference:
the branch local is moved into it, with the local set to `NULL` in the same
statement group, or the value is retained through a scratch temporary when
the local must stay live. Gone: `pop_try_frames`
(`exceptions.py:2409-2419`), `_emit_return_try_pop` (`ownership.py:2749`),
`emitReturnTryPop` and `emitTryPopDepth` (`Statements.btrc:943-968`), both
launder functions (`ownership.py:2791`; `Statements.btrc:980-990`), and the
impossible-edge `abort()` (`exceptions.py:2286-2299`;
`Statements.btrc:1817-1822`).

**Destructors (D2).** `__del__` is lowered like any function, with role
`destructor_hook`. If an error reaches its frame exit, it returns with the
flag set and `__btrc_arc_hook_guard` exits the process with
`Unhandled exception: <msg>`. A hook that must survive a failure catches it
itself. Nothing propagates into the releasing frame, in normal execution or
during unwinding.

**`main` and `btrc_main`.** Role `program_entry`. Section 3.3.

**Threads.** The spawned entry returns to `__btrc_thread_wrapper`, whose
`__btrc_error_guard` captures the message into the handle. `join` and the
implicit free re-raise it in the joining thread and return; both carry
`"raise"`, so both sites are guarded. Capture disposers become plain
releases: the per-capture guards and first-error logic at
`src/compiler/python/ir/lowering/concurrency.py:394-467` and
`src/compiler/btrc/ir/lowering/Concurrency.btrc:63-131` go.

### 2.8 Retains (D3 as amended, D10)

Stage 4 chooses between two forms at every retain it emits.

| Form | Helper | On a destroying object | Guard |
| --- | --- | --- | --- |
| plain | `__btrc_arc_retain`, `__btrc_arc_retain_edge`, `__btrc_arc_adopt_edge`, `__btrc_arc_replace_edge` | prints `Unhandled exception: cannot retain destroying managed object`, exits 1 | none; the call is clean |
| try | `__btrc_arc_try_retain`, `__btrc_arc_try_retain_edge`, `__btrc_arc_try_adopt_edge`, `__btrc_arc_try_replace_edge` | raises, returns failure | always, and Stage 5 never deletes it |

**The rule.** Stage 4 emits the try form only while it is lowering the body
of a `__del__` method or a generated destroy function, that is, in a
function whose role is `destructor_hook` or `destroy`. Everywhere else it
emits the plain form. A function a hook calls is "everywhere else". The
choice is lexical: it reads the role of the function being lowered and
nothing more.

**Releases are not retains (D10).** `__btrc_arc_unlink_edge`, and
`__btrc_arc_replace_edge` when the replacement operand is the literal
`NULL`, are releases. They have no try sibling, carry no guard, and are
emitted in the plain form in every function, hooks included. The try form
of `replace_edge` exists only for a replacement that is not the literal
`NULL`. The failure sites inside these helpers that a release can still
reach (`cycles.c:1176`, `1201`, `1530`) are fatal like any plain form.

Memory safety does not depend on any analysis. A failed plain retain does
not return (I13). A failed try retain is followed by a guard that Stage 4
placed and nothing removes. With the slot rule the retain goes into a
scratch temporary, so the pad never sees a reference that was not counted.

**An error that leaves a hook or a destroy function is fatal (D2).** The
hook returns to `__btrc_arc_hook_guard`. A destroy function returns to the
drain, which tests the flag after `type->destroy(object)` and calls
`__btrc_error_unhandled()` (2.2). So a try retain is catchable only by a
`try` written in the hook itself.

**Hook reachability is gone.** The first revision computed a set `H` of
declarations reachable from hooks and used it to choose the form. Nothing
needs it now: not the retain form, not the effect clauses, not the
module-unit key. No analyzer fact is added, the `hook-reach` program-facts
section does not exist, and `--emit-error-effects` does not print it.

What the pinned cases do under this rule:

- A hook that writes `self.field = ...` and catches the failure itself still
  catches it
  (`test_assignment_lifetime_contract.py::test_arc_field_publication_keeps_owned_replacement_armed_until_commit`,
  and `precommitMatrix` in `test_managed_compound_update_c11.py`).
- A hook whose retain failure escapes is fatal, whether the retain is in
  the hook (try form, then D2) or in a function it calls (plain form)
  (`LifecycleResurrectionRuntime.btrc`).
- `Mutex(self)` in a hook retains through the Mutex value callback. That is
  the plain form and fatal (`MutexRetainFailureRuntime.btrc`).
- The cross-thread race in
  `tests/unit/python/fixtures/arc_concurrency_regressions.c:394-407` calls
  `__btrc_arc_retain`, the plain form. With it, "delete wins" becomes a
  process exit. The fixture is hand-written C and chooses its own helper:
  it is re-pinned to call `__btrc_arc_try_retain` and to test the returned
  failure in place of its `setjmp`, which keeps both race outcomes
  recoverable.

**Measured cost: none.** In the 15 programs of step 0, no hook body
contains a retain-family call, and with D10 no generated destroy function
does either. The rule adds no may-throw function to any of them. The
earlier rule, following direct calls from hooks, added 566 functions to the
compiler, because `Vector.get`, `iterGet`, `remove`, `clear` and `free` are
reachable from hooks in every instantiation.

### 2.9 Cycle boundaries (D6)

Both compilers install every cycle boundary in Stage 4. None can raise, so
none carries a guard. Placement and temporaries are identical by rule.

- **Per-function batched boundary.** Python installs it in Stage 5 today
  from `requires_cycle_boundary` (`optimizer.py:137-139`, `1163-1265`); btrc
  in Stage 4 (`src/compiler/btrc/ir/lowering/Functions.btrc:309-314`). Python
  moves to Stage 4, in the function lowerer, at the point btrc does it.
  The flag `requires_cycle_boundary` goes.
- **Collection boundary.** Already Stage 4 in both
  (`src/compiler/python/ir/lowering/collections.py:154-172`;
  `ownership/CycleBoundaries.btrc:641-682`). Its owner or topology token is
  an unconditional slot (2.5).
- **Program boundary.** Stage 4 installs it in every `program_entry`
  function, as a call to `__btrc_program_cycle_boundary`. Stage 5 deletes
  those calls when the program releases no cyclable value, the fact both
  optimizers compute today (`optimizer.py:1279-1293`;
  `CycleBoundaries.btrc:193-207`, `Optimizer.btrc:147`) and module units already aggregate
  (`program_release`).
- **Shape at a return.** `return v;` becomes
  `T __btrc_cycle_return_N = v; <boundary call>; return __btrc_cycle_return_N;`
  with the declaration flagged `is_cycle_return_temp`, and a bare `return;`
  gets the call before it. This is the shape at `optimizer.py:1186-1208`. An
  owned return value needs no pad, because the boundary cannot unwind. The
  frame-exit return is not a boundary return: an error exit flushes at the
  handler.

### 2.10 Emitted C after

What the emitter prints for the program of section 1.5, hand-derived from
the rules. Names are illustrative.

```c
int risky(int n) {
    Token* t = Token_new(n);
    if (n > 2) {
        __btrc_error_raise("too big");
        goto __btrc_unwind_1;
    }
    int __btrc_ret_2 = t->id;
    struct Token* __btrc_scope_released_3 = t;
    t = NULL;
    (void)(__btrc_arc_release_acyclic(__btrc_scope_released_3, /* descriptor */));
    return __btrc_ret_2;
__btrc_unwind_1: ;
    struct Token* __btrc_scope_released_4 = t;
    t = NULL;
    (void)(__btrc_arc_release_acyclic(__btrc_scope_released_4, /* descriptor */));
    return 0;
}

int middle(int n) {
    Token* held = Token_new((n + 10));
    int r = risky(n);
    if (__btrc_tls.error_pending) goto __btrc_unwind_1;
    /* ... normal exit ... */
__btrc_unwind_1: ;
    /* take and release held */
    return 0;
}

int main(void) {
    int total = 0;
    {
        int __btrc_call_result_1;
        __btrc_call_result_1 = middle(1);
        if (__btrc_tls.error_pending) goto __btrc_catch_2;
        total = __btrc_call_result_1;
        /* ... */
        goto __btrc_try_end_3;
    __btrc_catch_2: ;
        {
            char* e = __btrc_string_adopt(__btrc_strdup(__btrc_tls.error_msg));
            __btrc_error_caught();
            /* ... */
        }
    __btrc_try_end_3: ;
    }
    (void)(printf("%s\n", __btrc_string_or_empty("finally")));
    /* ... */
    if (__btrc_tls.error_pending) __btrc_error_unhandled();
    return 0;
}
```

`Token_new` cannot throw, so Stage 5 deleted the guard Stage 4 placed after
it. A function with no surviving guard has no label and no check. It keeps
the statement shape placement gave it.

---

## 3. Foreign boundaries (D4)

`docs/design/native-interop-ownership.md:508-530` (F1) says no btrc
`longjmp` crosses a foreign frame. After this wave nothing jumps at all.

### 3.1 Every entry from foreign code

Paths beginning `native/` are under `src/compiler/python/ir/lowering/` and
`src/compiler/btrc/ir/lowering/`.

| Entry | Mechanism today | Rule after |
| --- | --- | --- |
| Per-call C callbacks, callback tables, stored contexts (`failure = "abort"` is the only accepted value: `src/compiler/python/frontend/packages.py:2150-2151`) | `native_callback_boundary` (`exceptions.py:2367-2407`), called at `native/boundary.py:335`, `671`, `847` and `native/c.py:1290`, `1361`; `nativeCallbackBoundary` (`native/Boundary.btrc:202`), called at `native/Boundary.btrc:190`, `388`, `492` and `native/C.btrc:395`, `435` | Role `native_adapter`. The adapter parks an ambient error if the flag is set, runs the body, and on failure prints `BTRC native callback failed: <message>` and calls `abort()`. Otherwise it restores the ambient error. Same text, same termination. An adapter entered while another frame is unwinding, for example from a native release in a pad, therefore runs normally. |
| Objective-C blocks, delegates, target/action, subclass invokers, super-admission thunks | the same boundary at `native/objc.py:1673`, `1694`, `1834`, `2708`; `native/Objc.btrc:1121`, `1134`, `1199`, `1745` | Same rule. The super-admission thunk keeps its deferred abort: it copies `error_msg` to `entry->error`, sets `entry->failed`, clears the flag, and the later `_failed` thunk aborts. |
| COM sinks | `native/com.py:526`, `599`; `native/Com.btrc:336`, `379` | Same rule. |
| JNI natives | `native/java.py:769`, `1419`, `1452`; `native/Java.btrc:480`, `858`, `870`, `872` | `failure = "abort"` as above. `failure = "throw"` runs `context_leave`, formats `error_msg`, clears the flag, pops the JNI frame, calls `btrcJavaThrow(env, "java/lang/RuntimeException", message)` and returns zero. Both JNI validators (`verifier.py:285-476`; `JavaAdapterValidator`, `src/compiler/btrc/ir/optimization/Cleanup.btrc:194`) accept the new shape. |
| Realtime audio callbacks | no boundary; the analyzers and IR backstops forbid throwing (`src/compiler/python/analyzer/realtime.py:412-413`; `src/compiler/btrc/analyzer/Realtime.btrc:477-478`, `629-630`; `verifier.py:830-858`; `src/compiler/btrc/ir/optimization/Realtime.btrc:111-130`) | No boundary, no guard (I12). |
| Thread start | `__btrc_thread_wrapper` under a guard (`threads.c:20-57`) | `__btrc_error_guard`; delivered at `join` or the implicit free. |
| Foreign thread | `__btrc_native_thread_invoke` | Section 3.5. |
| Destructor hooks | `type->guard` (`cycles.c:2710`) | `__btrc_arc_hook_guard`: fatal (D2). |
| Raw `CFunction`: a btrc function or lambda used as a value | none; a throw `longjmp`s over the foreign frames | Foreign-entry thunk, section 3.2. |
| Program entry, including from a foreign host (`src/stdlib/UI/Native/Android/AndroidShim.c:238`; `src/stdlib/UI/Native/IOS/UIKitShim.m:785`) | `main` has no wrapper | Section 3.3. |

### 3.2 Foreign-entry thunks and the wait count

**Which references.** A foreign-callable reference is a function value the
source wrote: a function name, a static method name or a lambda used as a
value (`src/compiler/python/ir/lowering/expressions.py:2209-2210`,
`2645-2654`, `functions.py:450-577`;
`src/compiler/btrc/ir/lowering/Expressions.btrc:1034`, `2921-2925`,
`Callables.btrc`), and a function name found in macro replacement text,
which both reachability passes already root (`optimizer.py:560-564`;
`Optimizer.btrc:790-801`). References the compiler creates for its own
tables are not: descriptor `destroy`, `visit` and `hook`, vtable entries,
spawn entries. Their callers are the runtime under a guard or generated
dispatch under a Stage 4 guard.

**The thunk.** For each target `F` of a foreign-callable reference, Stage 4
emits one static function `__btrc_entry_F` with `F`'s signature and role
`foreign_entry`, and every such reference names it:

```
R __btrc_entry_F(params) {
    if (__btrc_tls.error_pending) return <zero>;          // A: entered with an error pending
    R r = F(params);                                       // unwind = L
    if (__btrc_tls.error_pending) goto L;                  // guard of the call
    return r;
L:  if (__btrc_tls.foreign_wait == 0) __btrc_error_unhandled();   // B
    return <zero>;
}
```

- **A.** A thunk entered with the flag already set does not run `F`. An
  earlier callback on this thread failed and the foreign code has not yet
  returned to the frame that will observe it.
- **B.** A thunk that exits with the flag set and no btrc frame waiting
  reports the error as unhandled and exits 1. That is today's outcome for a
  throw with no `try` on the thread (`trycatch.c:324-328`), and it is what a
  foreign thread or a foreign-pumped loop gets.
- With a frame waiting, the thunk returns zero and leaves the flag for that
  frame's guard.

**The wait count.** `__btrc_tls.foreign_wait` counts btrc frames on this
thread that are inside a call whose callee may be foreign and that will
test the flag when it returns. Stage 4 brackets every guarded indirect call
and every guarded call to a callback-capable foreign function with `++` and
`--` (2.3, 2.6). `__btrc_error_guard` brackets its callback the same way, so
a thunk reached under a thread wrapper leaves the error to be captured.

**Only may-throw targets keep a thunk.** Stage 5 decides `mayThrow(F)`.
When it is false the guard after `F` is dead and so is all of `L`; the
thunk would be a forwarder. Stage 5 deletes it and, in its existing
renaming step, renames references to `__btrc_entry_F` to `F`. When it is
true the thunk stays whole, A included. A clean callback entered with a
stale flag simply runs; it has no check to trip.

**What this fixes.** A stale flag now has one owner at all times: the
waiting frame's guard, or B. A later callback cannot catch an earlier
callback's error, because A skips it. A foreign thread's error is reported
at once. A comparator that throws under `qsort` returns zero for the rest
of the sort; the array is left in an unspecified order, as it is today when
the comparator jumps out, and the catch runs when `qsort` returns.

A raw callback reached from a native release during unwinding is skipped
by A. Generated adapters are not skipped (3.1), and they are how foreign
code releases btrc contexts.

By-name calls from native package sources into btrc functions get no
thunk. Only `main` is called that way in the tree (`AndroidShim.c:238`,
`UIKitShim.m:733`). Such a callee must be a generated binding.

### 3.3 Program entries

`main` and `btrc_main` (`optimizer.py:54-55`) have role `program_entry`.

- Their frame exit is `__btrc_error_unhandled()`: every pad has run by
  then, innermost first, so the order is destructors, then
  `Unhandled exception: <message>` on stderr, then exit status 1, as
  `__btrc_throw` does today.
- Before each normal `return`, Stage 4 emits
  `IRIf(pending, [IRExprStmt(IRCall("__btrc_error_unhandled"))])`. This
  catches a flag no guard observed.
- Stage 5 deletes the epilogue checks only when the program contains no
  raise source at all (fact `E`, 4.4). Then nothing can set the flag, and a
  program with no exceptions keeps a `main` with no thread-local access.

No corpus golden contains an uncaught throw: the runner requires exit
status 0 (`tests/harness/runner.py:351-354`). The contract is pinned by
`tests/unit/btrc/test_cleanup_reentrancy.py:128-132`, re-pinned in 6.3
because its fixture's destructor throws.

### 3.4 macOS run loop

`[NSApp run]` does not return while the application lives, so no guard
after it can deliver a callback's error. Three callbacks throw into Core
Foundation today, relying on the `longjmp`:

| Callback | Throws |
| --- | --- |
| `MacOSRunLoopState.perform` through `deliver()` | `src/stdlib/UI/Native/MacOS/MacOSRunLoop.btrc:52-67` |
| `MacOSRunLoopState.deadlineFired` | `MacOSRunLoop.btrc:100-103` |
| `MacOSTrayWake.perform`, through `postNotificationName` | `src/stdlib/UI/Native/Tray/MacOS/MacOSTray.btrc:38-43` |

In this wave each catches everything, records it, and stops the
application:

- `MacOSRunLoopState` (`MacOSRunLoop.btrc:12-131`) has no reference to the
  application's failure state. It gains a failure sink at construction: one
  method taking the error string.
- For the application the sink is `MacOSApplicationEvents.failWork`
  (`src/stdlib/UI/Native/MacOS/MacOSApplication.btrc:146-149`), which
  records the failure and requests quit; `requestQuit` reaches
  `MacOSRunLoopSignal.stopApplication` (`MacOSRunLoop.btrc:182-191`). The
  signal is constructed before the failure record today
  (`MacOSApplication.btrc:359-362`); the order is swapped.
- `run()` already ends with
  `if (self._events.workFailed()) { throw self._events.workFailure(); }`
  (`MacOSApplication.btrc:463`), which delivers the error to the caller of
  `GUI.run()`. The `try` around `self._application.run()` at `:457-461`
  existed only to receive the `longjmp` and is removed.
- For the tray the sink sets `TrayCommands.failure` and calls `quit()`
  (`MacOSTray.btrc:148`, `156-159`). `run()` and `pump` already rethrow it
  (`:274-298`).
- `continueTurn` and `finishCooling` (`MacOSRunLoop.btrc:83-95`) do not
  throw and are unchanged.

The three callbacks are then clean, so their thunks are deleted. The change
is valid under both lowerings and lands before the flip (step 14).

### 3.5 `__btrc_native_thread_invoke`

Today it refuses entry when `try_top != -1 || cleanup_top != -1`
(`threads.c:215-216`), because it tears down the thread's ARC state when it
finishes. `native_entry_depth` replaces that test:

- `__btrc_native_thread_invoke` refuses entry, returning `1` and leaving
  `*result` alone, when `native_entry_depth != 0` or `error_pending` is set.
  Otherwise it increments the depth, runs the action under
  `__btrc_error_guard`, runs the thread's ARC cleanup, decrements, and
  returns `1` on failure. The message is discarded, as now.
- `__btrc_thread_wrapper` holds the depth at 1 for the life of a btrc
  thread, so a call from a btrc-spawned thread is refused.
- A nested call from inside a running action is refused: mode 2 of
  `tests/unit/python/test_runtime_helpers_c11.py:91-155`.

A direct call from the main thread inside btrc frames was refused only
when a `try` or a registration happened to be active. It is not refused
now. `docs/design/native-interop-ownership.md:819-823` is updated to state
the contract as: refuses nested entry and entry from a btrc-owned thread.
The helper's hosted row is not callback-capable: it contains what it calls.

---

## 4. Effect analysis

### 4.1 Where it lives

Stage 5 in both compilers, package `ir/optimization/exceptions/`.

| | Python | Self-hosted |
| --- | --- | --- |
| Clauses and solve | `src/compiler/python/ir/optimization/exceptions/effects.py`, `ErrorEffectAnalysis` | `src/compiler/btrc/ir/optimization/exceptions/Effects.btrc`, `ErrorEffectAnalysis` |
| Deletion and verification | `.../exceptions/guards.py`, `ErrorGuardPruner` | `.../exceptions/Guards.btrc`, `ErrorGuardPruner` |
| Driver | `src/compiler/python/ir/optimization/optimizer.py` (moved from `ir/optimizer.py`) | `src/compiler/btrc/ir/optimization/Optimizer.btrc` |

The Python compiler stops doing this work in Stage 4 and in the application
layer, which ends the asymmetry of section 1.4. Stage 4 consumes no analysis: the retain form is chosen by the role of the
function being lowered (2.8).

### 4.2 The stage split (D1)

- **Stage 4** lowers `throw`, `try`, `catch` and `finally`, declares slots,
  emits pads, handlers and frame exits, linearizes every call that is not
  known clean from data alone, and emits its guard. Its output is complete
  and correct C on its own. It is conservative: it guards every btrc call.
- **Stage 5** builds the effect clauses, solves them, and deletes: dead
  guards with their brackets, statements no edge reaches, gotos to the next
  statement, labels with no incoming edge, forwarder thunks, dead program
  boundary calls and dead epilogue checks. It rewrites no expression and
  creates no temporary. The one non-deletion is renaming a deleted thunk's
  references to its target, done in the renaming step Stage 5 already has.

Because Stage 4's output is correct by itself, deletion can be turned off
and the program must behave the same (gate Z2).

The price is shape. Stage 4 does not know which calls are clean, so every
statement with a btrc call is linearized and every loop whose header calls
a btrc function is rewritten, in programs that never throw. The promise is
I10: no guard and no label, not identical text. Emitted-C pins are
regenerated.

### 4.3 Callee classification as data (D7)

Stage 4 and Stage 5 classify a callee with the same table and no code
judgement:

| Callee | How it is recognized | Stage 4 | Live in Stage 5 when |
| --- | --- | --- | --- |
| Runtime helper | the callee string or `helper_ref` names a catalog row. Python sets `helper_ref` at 85 sites and btrc at 3, so the rule reads the callee string too | guarded iff the row has `"raise"` | always |
| Hosted function | a `[[functions]]` row in `src/language/hosted_abi.toml` | guarded iff the row has `callback_capable = true` | `R` |
| Realtime-safe external | a name in `realtime_safe_externals` | not guarded | n/a |
| btrc function | a name with a definition in the program, in this unit or another | guarded | `mayThrow(g)` |
| Foreign function | any other direct callee: a declaration with no definition anywhere in the program, a native-imported function, an Objective-C message, a C++ call | guarded, with the bracket | `R` |
| Interface dispatch (D11) | an indirect call inside a function whose role is `interface_dispatch` | guarded, with the bracket | `I:<dispatcher>` |
| Traversal callback (D12) | an indirect call inside a function whose role is `visit` | not guarded: the callee is the runtime's own visitor and cannot raise after D2 | n/a |
| Indirect, any other | the callee is an expression | guarded, with the bracket, unless `realtime_provenance = "typed-realtime-function"` | `R` |

`callback_capable` is a new optional boolean key on a `[[functions]]` row of
`hosted_abi.toml`, in the style of that schema's `realtime_effect` and
`return_effect` keys: written on the concrete row, defaulted when absent
(the defaults are stated at `:7663`), validated by
`src/compiler/codegen/hosted_abi.py`, and rendered into both hosted-ABI
tables. A family does not set it. The schema version moves from 5 to 6. It
is `true` for `qsort`, `bsearch` and `glob` (`:10344`, `:8558`, `:9608`) and
for `raise`, `kill`, `fork` and `forkpty` (`:10367`, `:9783`, `:9394`,
`:9400`), which run btrc handlers synchronously. It is `false` for
`__btrc_native_thread_invoke` (`:7765`), and absent means `false`.

### 4.4 Clauses and the fixed point

Stage 5 turns each reachable function into Horn clauses over boolean
atoms. Whole-program builds and module units use the same construction;
module units record the clauses (4.7).

Atoms:

- `T:f`: an error can leave function `f`.
- `L:f#k`: the `k`-th handler of `f` (a `catch` entry or a `finally` error
  entry, numbered in body order) is reached.
- `R`: some foreign-entry thunk's target may throw.
- `I:d`: some implementation of the interface method whose dispatcher is
  `d` may throw (D11).
- `E`: the program contains a raise source.
- `1`: true.

Each error edge in `f` is a raise jump (the `IRGoto` after an
`__btrc_error_raise` statement) or a guard. An edge has a condition, by its
callee (4.3): `1` for a raise jump or a `"raise"` helper, `T:g`, `I:d`, or
`R`. It
has a region: `1` at the top level, or `L:f#k` when the edge sits in code
only handler `k` reaches, meaning a catch body or the rethrow after a
`finally`. And it has a target: follow the pad gotos from its label until a
handler label or `error_exit`.

| Edge | Clause |
| --- | --- |
| reaches `error_exit` | `T:f <= condition, region` |
| reaches handler `k'` | `L:f#k' <= condition, region` |
| thunk `__btrc_entry_F` exists | `R <= T:F` |
| function `m` has `implements = d` | `I:d <= T:m` |
| any raise jump or `"raise"` helper call in `f` | `E <= 1` |

All atoms start false. The solve is unit propagation to the least fixed
point, which is unique and independent of order. Handler atoms keep a
`throw` inside a dead catch body, or a `finally` rethrow nothing reaches,
from making its function may-throw.

`I:d` exists because interface implementations are not foreign-callable
references and so do not feed `R`. With a single `R`, a program that takes
no function's address would delete a dispatcher's guard even when an
implementation throws. Step 0 found that in three stdlib programs
(`CryptoPrimitives`, `HttpClientExchange`, `TLSRecords`). The dispatcher's
guard now survives exactly when one of its implementations may throw.

### 4.5 Deletion and verification

Given the solution, `ErrorGuardPruner` applies these rules to each function
until none applies:

1. **Dead guard.** A guard whose condition or region is false is deleted,
   with its bracket, and the call's `unwind` is cleared.
2. **Unreached statements.** After a statement that cannot fall through,
   statements up to the next label with an incoming edge are deleted. This
   removes pad stages nothing names, dead handlers with their bodies, and a
   dead frame exit.
3. **Goto to next.** An `IRGoto` whose target label is the next statement
   is deleted.
4. **Unreferenced label.** A generated label with no incoming goto is
   deleted and its statements stay. Both verifiers reject an unreferenced
   label today (`verifier.py:198-199`; `Emitter.btrc:1570-1572`), and
   `-Wunused-label` is an error in the gates.
5. **Forwarder thunk.** A `foreign_entry` function whose target is not
   may-throw is deleted and its name recorded as an alias of the target.
6. **Program boundary.** Calls to `__btrc_program_cycle_boundary` are
   deleted when the program releases no cyclable value.
7. **Epilogue.** The epilogue checks of `program_entry` functions are
   deleted when `E` is false.

Then it sets `may_throw` on every definition and declaration, and verifies.
A failure is an internal compiler error (4.8):

- a call has `unwind = L` if and only if the next statement, after an
  optional `foreign_wait` decrement, is a guard to `L`;
- every generated label has an incoming edge, and every goto has a label;
- no realtime function contains a raise or a guard;
- no guard follows a plain retain, and every try retain has one;
- a try retain appears only in a `destructor_hook` or `destroy` function,
  and no `visit` function contains a guard;
- every `foreign_entry` function left has a may-throw target.

I10 follows: a function with every guard dead loses its guards by rule 1,
its pads, handlers and frame exit by rule 2, and its skip gotos and labels
by rules 3 and 4.

### 4.6 One Stage 5 order, and one fall-through predicate (D7)

Both optimizers run, in this order:

1. realtime verification (unchanged, `Optimizer.btrc:82`);
2. function and global reachability, including GPU kernels;
3. error effects: build clauses, solve, delete, verify;
4. extern and type-declaration pruning;
5. unused parameters, prototype order, adapter numbering, alias renaming,
   renumbering of temporaries and labels;
6. runtime helper materialization and headers.

Today Python prunes externs and types after rematerializing helpers
(`optimizer.py:128-160`), and btrc prunes them inside `eliminateUnreachable`
before anything else (`Optimizer.btrc:292-298`). So a prototype referenced
only from a deleted pad would survive in one and not the other. btrc splits
`eliminateUnreachable` into steps 2 and 4. Python reorders to match when its
optimizer moves. Step 3 always runs. Steps 2 and 4 are skipped under
`--no-dce`. Both structure tests pin the order: the
btrc pin exists at `tests/unit/btrc/test_compiler_structure_contract.py:1197-1200`,
and Python gains one.

**Fall-through.** Three decisions use it: the skip goto before a pad
region, the goto before a handler, and rule 2 above. A statement list may
fall through unless its last statement is one of: `IRReturn`, `IRGoto`,
`IRBreak`, `IRContinue`; a statement that evaluates a call with
`never_returns`, wherever it sits (expression statement, declaration
initializer, comma element, statement expression); an `IRBlock` that cannot
fall through; an `IRIf` with an else where neither branch can; an
`IRSwitch` with a default where no case can and none breaks; a `for (;;)`
or `while (1)` containing no `break`. That is btrc's predicate
(`ControlFlow.btrc:46-99`). Python's
(`nodes.py:1106-1136`) ignores never-returning calls in initializers, comma
expressions and statement expressions, and is aligned first (step 1).

### 4.7 Module units and archives (D8)

A unit's Stage 4 output does not depend on any other unit's effects, and
since the retain form is lexical it depends on no whole-program exception
fact at all. Only Stage 5 deletion consumes solved facts. That shapes the
protocol:

1. Each unit is lowered (Stage 4) and its clauses are extracted. The record
   stores the clauses.
2. The owner collects the clauses of every unit, cached or fresh, and
   solves them from all-false on every build. No recorded solution is an
   input to the solve, so a unit that stopped throwing cannot leave a stale
   `true` behind.
3. Each unit is finished (Stage 5 deletion) with the solution.
4. A cached unit's C is reused only when every fact its deletion read has
   the same value in the fresh solution. The record lists those atoms and
   the values read. This compares inputs against a least solution computed
   from scratch. It is the only comparison there is: nothing tests a
   recorded solution against another recorded solution.

Step 4 is needed for correctness, because a cached unit's C has guards
deleted according to the facts of the build that produced it.

**Record version 7.** `btrc-module-unit-record\t7` (`modules.py:239,297`;
`ModuleUnits.btrc:279,364`). Changes against version 6
(`modules.py:236-287`):

- `flags` has five fields, in order: `kept`, `releases_cyclable`,
  `defines_entry`, `program_release`, `has_raise`. `has_setjmp` and
  `effects_solved` go. `has_raise` is the unit's `E` clause.
- `@exported-effects` and `@consulted-effects` go.
- `@effect-clauses\t<n>`, then `n` rows `head\tbody1\tbody2`, sorted
  bytewise. An atom is `T:<symbol>`, `L:<symbol>#<k>`, `I:<symbol>`, `R` or `1`. A
  one-atom body repeats `1` in the second position. A static function's
  symbol is prefixed with the unit name and `/`.
- `@effect-reads\t<n>`, then `n` rows `atom\t0|1`, sorted bytewise: the
  atoms deletion read and the value it read. The cyclable-release fact is
  read through the existing `program_release` flag.
- The other lists and sections keep their names and order. `@graph-edges`
  is unchanged and is not used for effects: it mixes callees, function
  references and variable names (`modules.py:121-129`).

When several units take the same external function's address, each lowers
a candidate with the same C symbol. The first referring unit in program
order defines it. The others declare it. A change of owner invalidates both
affected outputs. The incoming-error check of this thunk (section 3.2 A)
is its first handler, `L:__btrc_entry_F#1`. The owner solves whether a
reachable handler in F, or in one of its callees, can observe the flag.
This lets every referring unit fold a clean forwarder to the same address.

The interchange test (`tests/unit/python/test_module_record_interchange.py`)
pins the text in both compilers.

**Keys.** `btrc-module-unit-v8` becomes `v9` (`modules.py:1126-1131`;
`ModuleUnits.btrc:1022-1027`). The context frame gains the lowering switch
while it exists (`modules.py:1109-1124`; `ModuleUnits.btrc:1003-1020`). The
program-facts section `trycatch` (`modules.py:1150`, `1219`;
`ModuleUnits.btrc:1213`, `1240`) is deleted and nothing replaces it.

**The solve.** `_solve_setjmp`, `_setjmp_levels` and `_summary_cycles`
(`modules.py:1637-1786`, `1997-2049`) and `solveSetjmp` and `setjmpLevels`
(`ModuleUnits.btrc:1605-1830`) are deleted. The owner's solve is the same
unit propagation as in a whole-program build, over the union of the
records' clauses. It needs no levels and no worker round trips. The worker
request kind `setjmp` goes; `finish` carries the solved values of the atoms
the unit mentions.

**Stage B.** `docs/design/stage-b-reuse-keys.md:422-426` lists the setjmp
effect among per-declaration summaries. It becomes the declaration's effect
clauses.

**Archives** are compiled without their consumers: the stdlib archive in
the Python compiler, and package archives in both
(`src/compiler/python/artifacts/package_archive.py`;
`src/compiler/btrc/artifacts/PackageArchive.btrc`). They are solved
open-world: `R` is true, `I:d` is true for every exported interface method,
and a callee with no definition in the archive may throw. The consumer
still lowers the full source
(`src/compiler/python/application/pipeline.py:1167-1211`) and solves its own
program closed-world for its own code, which is sound because those facts
describe what the linked program can do, and the archive's extra guards
never fire. Manifests record the exported clauses. Their schemas move:
`StdlibArchiveManifest.SCHEMA` 6 to 7
(`src/compiler/python/artifacts/stdlib.py:87`),
`PackageArchiveManifest.SCHEMA` 1 to 2
(`src/compiler/python/artifacts/package_archive.py:92`; `schema()` at
`src/compiler/btrc/artifacts/PackageArchive.btrc:70`).

### 4.8 Diagnostics (D7)

Text is identical in both compilers. Where several sites qualify, the first
in function-definition order, then statement order, is reported. In
module-unit builds the owner prints the same text.

| Condition | Text |
| --- | --- |
| A realtime function reaches a throwing call | the existing form, `IR realtime backstop rejected <function> via <a> -> <b>` (`verifier.py:829-858`; `Realtime.btrc:108-131`) |
| Placement would reorder a side effect (G3 violated) | `internal compiler error: guard placement would reorder evaluation in '<function>'` |
| A conditional operand needs statement position (G2 violated) | `internal compiler error: conditional operand in '<function>' needs statement position` |
| A call's `unwind` has no guard, or a guard has no call | `internal compiler error: unpaired error guard '<label>' in '<function>'` |
| A generated label has no incoming edge after deletion | `internal compiler error: unreferenced error label '<label>' in '<function>'` |
| A realtime function holds a raise or a guard | `internal compiler error: realtime function '<function>' has an error edge` |
| The switch with `--module-units`, steps 6 to 14 | `error: BTRC_ERROR_RETURN does not support --module-units yet` |
| `try` under the switch, steps 9 and 10 | `error: BTRC_ERROR_RETURN does not support try yet` |

Both compilers gain `--emit-error-effects`, which prints, sorted bytewise,
the may-throw symbols, the true `I` atoms, `R` and `E`. It is the only way
to compare the analysis across compilers, because the IR dumps differ in
format (`nodes.py:1282-1305`; `Model.btrc:1151-1163`).

---

## 5. What is deleted

Deletion happens in one commit, step 17, after the bootstrap under the
switch (step 15) and the flip (step 16).

### 5.1 Compiler

| Deleted | Replacement |
| --- | --- |
| `src/compiler/btrc/ir/optimization/setjmp/Analysis.btrc` (`SetjmpEffectAnalysis`, `SetjmpPointerFlow`, `SetjmpFunctionEffect`, `SetjmpCallEffects`) | `ir/optimization/exceptions/Effects.btrc` |
| `src/compiler/btrc/ir/optimization/setjmp/Safety.btrc` (`SetjmpSafetyPlanner`) | nothing: no storage is indeterminate after a branch |
| `src/compiler/btrc/ir/optimization/Cleanup.btrc`, which by then holds only `CleanupSlotValidator`. `JavaFrameState` and `JavaAdapterValidator` (`:170`, `:194`) move to `ir/optimization/JavaAdapters.btrc` at step 13 | `ErrorGuardPruner` verification |
| In `exceptions.py`: the classes at `:145-1338` (`SetjmpCallEffects`, `Storage`, `PointerOrigin`, `ParameterEffect`, `FunctionEffect`, `FunctionEffectCatalog`, `PointerFlowResult`, `_MutationCollector`, `JumpContinuation`, `PointerFlow`, `PointerTypeFacts`, `_QualifierSafety`, `_LexicalVisibilityPass`), the setjmp methods of `ExceptionLowerer` at `:1728-1882`, `setjmp_success_condition`, `pop_try_frames`, and `SetjmpUnitSolver` at `:2476-2550` | `ExceptionLowerer` keeps the try plan and gains placement, pads and thunks |
| `CleanupSlotRegistry` and the take adapters (`ownership.py:150-190`), `cleanup_registration`, `register_cleanup_slot`, `register_named_cleanup`, `register_direct_cleanup`, `reissue_cleanup`, `protect_temporary` (`:1289-1375`), `_emit_return_try_pop`, `_emit_return_cleanup_discard`, `_maybe_launder_return` (`:2749-2791`), the take-adapter family in the optimizer (`optimizer.py:73-78`) | slots and pads |
| Self-hosted: `Statements.btrc:239-260`, `929-990`, the try-level code in `lowerTryCatchInner`, `Lifetime.btrc:213-214`, the registration calls in `ownership/CycleBoundaries.btrc:578-674`, the `__btrc_discard_cleanups_to` scan at `ControlFlow.btrc:21` | same |
| Cleanup-slot checks (`verifier.py:760-780`, `862-870`) and the `setjmp` region logic in both jump verifiers (`verifier.py:231`; `Emitter.btrc:1578-1583`) | `ErrorGuardPruner` verification |
| Cycle-boundary installation in Stage 5 (`optimizer.py:136-140`, `1163-1294`; `Optimizer.btrc:93`, `147`) | Stage 4 (2.9), at step 4 |
| The exception bit and every reader (table in 2.5) | unconditional |
| The setjmp plumbing in `modules.py` and `ModuleUnits.btrc` | 4.7 |
| Bench phase names `setjmp-analysis`, `o-setjmp` (`Pipeline.btrc:1003`; `Optimizer.btrc:85`) and the `setjmp` worker request | `error-effects`, `o-errors` |
| The switch: the environment read, `IRModule.error_return`, the emitted define, the two transitional diagnostics | nothing |

### 5.2 Runtime, manifest, ABI

- `src/runtime/core/trycatch.c`. `__btrc_tls_state` and
  `__btrc_copy_error_message` move to `errors.c`.
- 21 of the 23 `trycatch` rows (`manifest.toml:807-1012`):
  `__btrc_try_level`, `__btrc_trycatch_globals`, `__btrc_try_capacity`,
  `__btrc_launder_state`, `__btrc_launder`, `__btrc_push_try`,
  `__btrc_cleanup_types`, `__btrc_cleanup_capacity`,
  `__btrc_register_cleanup_kind`, `__btrc_register_cleanup`,
  `__btrc_register_direct_cleanup`, `__btrc_run_cleanup_guarded`,
  `__btrc_arc_guard_hook`, `__btrc_raise_captured`,
  `__btrc_flush_cycles_guarded`, `__btrc_run_cleanups`,
  `__btrc_discard_cleanups`, `__btrc_cleanup_mark`,
  `__btrc_discard_cleanups_to`, `__btrc_throw`, `__btrc_try_state_cleanup`.
- The `#else` branches under `BTRC_ERROR_RETURN` in `cycles.c`, `threads.c`
  and `mutex.c`.
- The destroyed-set machinery, whose only reader is `__btrc_run_cleanups`
  (`trycatch.c:283-294`): `__btrc_destroyed_tracking`,
  `__btrc_destroyed_tracking_scope`, `__btrc_is_destroyed`,
  `__btrc_destroyed_capacity`, `__btrc_mark_destroyed` (`cycles.c:160-251`),
  its calls (`mutex.c:224`; `src/compiler/python/ir/lowering/classes.py:670-674`;
  `Declarations.btrc:830-833`, `1367`), and the record fields `tracking`,
  `destroyed`, `destroyed_count`, `destroyed_cap`. This rests on I5. The
  step 0 audit found one uncounted slot, which D13 fixes, and lesser cases
  to close before the flip (8, Q1).
- `__btrc_string_release_cleanup` (`manifest.toml:269`), if reachability
  confirms pads use `__btrc_string_release`.
- The `[[header_features]]` row mapping `setjmp.h` to `BTRC_RT_NEEDS_SETJMP`
  (`manifest.toml:107-109`), `setjmp` and `longjmp` in `[freestanding]`
  (`:20`, `:32`), `#include <setjmp.h>` at `src/runtime/core/btrc_rt.h:46`,
  the `BTRC_RT_SETJMP_HEADER` block at `btrc_rt.h:131-139`, the Darwin
  mapping at `trycatch.c:40-49`, and the setjmp entry at
  `src/runtime/link_plan/hosted_platform.py:118`, `:254`.
- Archive helper groups `try_stack` and `cleanup_stack` with their API
  roots (`pipeline.py:112-123`, `152-157`); one group `error_state` replaces
  them.
- Hosted ABI: the `setjmp`, `longjmp` and `jmp_buf` rows stay for user C.
  The `arithmetic_types` classification, read only by `exceptions.py` and
  `setjmp/Safety.btrc`, goes if a grep at step 17 confirms no other reader.

### 5.3 Tests that only tested the retired machinery

| Deleted | Why | Coverage that replaces it |
| --- | --- | --- |
| `tests/unit/python/test_setjmp_call_effect_adversarial.py` (15), `test_setjmp_continuation_contracts.py` (11), `test_setjmp_goto_flow.py` (10), `test_setjmp_pointer_depth.py` (10) | pointer provenance, volatile inference, alias rejection | none needed; the programs they rejected now compile and join gate E5 |
| `tests/unit/btrc/test_setjmp_call_effect_adversarial.py` (8), `test_setjmp_call_write_effects.py` (9), `test_setjmp_continuation_contract.py` (7), `test_setjmp_qualifier_state_contract.py` (5), `fixtures/SetjmpFlowRootsDriver.btrc` | same | same |
| `tests/unit/python/test_setjmp_cleanup_ir_contracts.py` (7) | hoist order against `setjmp`, `IRCleanupSlot` | gate P1 |
| `tests/unit/python/test_exception_codegen_contracts.py` (24) | volatile shapes, registration order | new `test_error_return_codegen_contracts.py`: pad order, zero return, slot initializers, binding ownership. Named in `.github/ci/tiers.toml:60` and `tests/unit/python/test_qualification_bundle.py:417`; both change with it |
| `tests/unit/python/test_exception_cleanup_strict_c11.py` (7) | `longjmp` survival at `-O2`/`-O3` | gates E1 to E4 at `-O2` |
| `tests/unit/python/test_cleanup_runtime_reentrancy.py`, `test_trycatch_cleanup_address_reuse.py` and its C fixture | hand-written C over `__btrc_run_cleanups` and the destroyed set | the API no longer exists; destructor behaviour is pinned through btrc fixtures (6.3, gate A3) |
| `tests/unit/python/test_exception_feature_scan.py` (3), `test_generator_trycatch_whitebox.py` (9), `test_codegen_trycatch_detect.py` (1), `TestSetjmpInclude` in `test_s0_analyzer.py:179` | the `uses_trycatch` scan and the `setjmp.h` include | new `test_error_effect_analysis.py`, both compilers |
| `tests/unit/python/test_destroyed_helper_split.py` (7) | destroyed-set helpers | none; the helpers are gone |

### 5.4 Stdlib source that changes

- The three run-loop callbacks and their plumbing (3.4):
  `src/stdlib/UI/Native/MacOS/MacOSRunLoop.btrc`,
  `MacOSApplication.btrc`, `src/stdlib/UI/Native/Tray/MacOS/MacOSTray.btrc`.
- `src/stdlib/System/Concurrency/BackgroundJobExecutor.btrc:294-299` and
  `:708-711` catch a destructor error and turn it into
  `BACKGROUND_JOB_FAILED` or a failed worker. Under D2 such an error never
  arrives. The catches stay, because they still catch ordinary throws from
  the job, and the two cases that depended on a throwing work destructor
  are re-pinned (6.3).
- Thirty stdlib files have a `__del__` with a literal `throw`, in two
  patterns: "destroyed before close completed" (all of `UI/Native/MacOS/*`
  and `UI/Native/Shim/*`, `ControlEventQueue.btrc:1030`,
  `ApplicationPublisher.btrc:284-286`, `Interop/Callback/Callback.btrc:158`,
  `328-339`, `BackgroundJobExecutor.btrc:726`, `858`, `Media/Audio/*`) and
  "destroyed while still open" (`RealtimeAudioRouter.btrc:449`,
  `AudioDevice.btrc:522-525`, `745`). They are not edited. Each becomes a
  fatal exit with the same message. No test catches one today; the tests
  that trigger one assert a non-zero exit and a substring, which still
  holds (6.3, unaffected list).

---

## 6. Frozen boundaries, pins, goldens, gates

### 6.1 Boundary manifest

`tests/fixtures/compiler_boundaries/manifest.toml` holds 348 records. A
deliberate change is captured with
`python3 -m src.compiler.codegen.main boundary-capture`, the candidate bytes
are copied into `artifacts/accepted/`, and the record gains `accepted_path`,
`accepted_sha256`, `reason` and `regressions`
(`src/compiler/codegen/verification.py:150-175`, `560-600`). A removed helper
keeps its record with a JSON `null` artifact, and a removed asset with an
empty file (`verification.py:724`). The asset lists are hard-coded at
`verification.py:790`, `:1288`, `:1390`, `:1415`.

Each step in section 7 re-accepts the records it changes, in the same
commit. In total:

| Record | Changed at step | Change |
| --- | --- | --- |
| `managed.python.raw-ir.artifact`, `managed.python.optimized-ir.artifact` (manifest lines 794, 823) | 4 | cycle boundaries appear in raw IR |
| new row record for `__btrc_program_cycle_boundary`; `metadata.0000` (1524); `order.python` (4722), `order.btrc` (4736) | 4 | one new helper |
| all 270 runtime-metadata records | 5 | every row gains the `error_effect` field |
| new row records for `__btrc_error_raise`, `__btrc_error_caught`, `__btrc_error_unhandled`, `__btrc_error_guard`, `__btrc_arc_hook_guard`, `__btrc_error_reraise`, and the four `__btrc_arc_try_*` rows | 5 | ten new helpers |
| `asset.errors_c` (new, with the channel list at `manifest.toml:188`), `asset.trycatch_c` (1510), `asset.cycles_c`, `asset.threads_c` (1496), `asset.mutex_c` (1454) | 5 | new asset; record fields added; `BTRC_ERROR_RETURN` branches |
| `surface.python.raw-ir.artifact`, `surface.python.optimized-ir.artifact` (625, 653) and the two `managed` IR records | 6 | the Python dump prints every field, so the new IR fields appear |
| the `surface` and `managed` C-output records of both compilers, and the four IR records | 16 | the flip: slots, linearized calls |
| the 21 deleted rows: 0030, 0068, 0069, 0070, 0084, 0085, 0099, 0118, 0119, 0156, 0157, 0158, 0159, 0160, 0167, 0168, 0209, 0214, 0215, 0216, 0217 | 17 | accepted `null` |
| the two kept rows 0076, 0232; the thread and mutex rows 0138, 0139, 0142, 0143, 0144, 0146, 0202, 0204, 0205, 0206, 0231; the destroyed-set rows | 17 | new asset, dependencies, digest; or `null` |
| `asset.trycatch_c` (empty), `asset.errors_c`, `asset.cycles_c`, `asset.threads_c`, `asset.mutex_c`, `asset.btrc_rt_h` (1388), `metadata.0000`, both order records, the four IR records | 17 | `#else` branches, `setjmp.h` and registry fields removed |

### 6.2 Pins and goldens

- `tests/fixtures/c_output_parity/identical.txt`: 783 programs emit
  byte-identical C from both compilers
  (`tests/unit/btrc/test_c_output_parity.py`). Six of the 35 control-flow
  exception programs are not in it today. Every program with a btrc call
  changes text at the flip. Regenerate with
  `python3 -m tests.harness.runner parity survey --btrcc <btrcc> --write-manifest`;
  a program that drops off is a parity defect, and the six should join.
- Corpus goldens (`expected/*.stdout`): none changes. No corpus program has
  a destructor that can throw.
- `tests/fixtures/benchmarks/baseline.json` (`RunExceptions` metrics, the
  phase keys `setjmp-analysis_ms`, `o-setjmp_ms`): `make bench-baseline` at
  the flip.
- `tests/fixtures/benchmarks/timing/btrcc-forked.stderr`,
  `btrcpy-forked.stderr`, the parsers at
  `tests/benchmarks/perf.py:161,254,1290`, `test_budget_bench.py:203`,
  `test_perf_tool.py`: the `setjmp` request kind and counters go.
- Unit tests that pin emitted text or structure and keep their behaviour:
  `test_module_units.py` (imports `:36,39`, `has_setjmp`, request kinds
  `:1222`), `test_runtime_helper_registry.py:285-386`,
  `test_runtime_helpers_c11.py:19-40`, `test_stdlib_archive.py:347,358`,
  `test_stdlib_archive_shared_state.py` and its fixture,
  `test_thread_lowering.py`, `test_runtime_dependencies.py:160-285`,
  `test_cli_flags.py:61-69,307-328`, `test_cycle_boundaries.py`,
  `test_lowering_architecture.py`, `test_optimizer.py:87,112`,
  `test_optimizer_declarations.py:317-332`, `test_ir_jumps.py:88-114`,
  `test_jni_adapter_verifier.py` with `fixtures/JniAdapterVerifier.btrc`,
  `test_module_record_interchange.py` with `fixtures/ModuleRecordDriver.btrc`,
  `test_throw_operand_ownership.py`, `test_hosted_abi_contract.py:1141`,
  `test_boundary_manifest.py:534`, `test_mutex_lowering.py:433-480`,
  `test_arc_ownership_contracts.py:661`, `test_generated_symbol_calls.py`,
  `test_raw_managed_slot_storage.py`, `test_gpu_output_result_lifetime.py`,
  `test_gpu_projection_lifetime.py`,
  `test_collection_literal_ownership.py:221`,
  `test_generic_emitter_source.py:70`; self-hosted
  `test_compiler_structure_contract.py:95-99,219-223,504,1086-1229`,
  `test_jump_dispatch_coverage.py:176-192`, `test_ir_payload_semantics.py`,
  `test_helper_mirrors.py:305-307`, `test_structured_ir_contract.py:337-344`,
  `test_runtime_dependency_closure.py`, `test_gpu_boundary.py`,
  `test_jump_ir.py:38` with `fixtures/JumpIRDriver.btrc:20`,
  `test_cleanup_reentrancy.py:67-69`,
  `test_exception_cross_function_cleanup.py:22-25`,
  `test_exception_feature_cleanup.py:66`,
  `test_polymorphic_exception_cleanup.py:22-30`.
- Drivers that construct the planner:
  `tests/unit/btrc/fixtures/JumpValidationDriver.btrc:15-16,120`,
  `fixtures/ModuleRecordDriver.btrc`,
  `tests/native/objective_c/ObjectiveCEmitter.btrc:11-13,52`.
- Hand-written C over the old helpers:
  `tests/unit/python/fixtures/thread_archive_cross_tu_program.c:8-23`,
  `thread_archive_cross_tu_archive.c:12,23`.
- Tests asserting `volatile` on managed slots
  (`test_delete_take_clear.py:123,127`,
  `test_assignment_lifetime_contract.py:653`,
  `test_managed_compound_update_c11.py:469,487`,
  `test_lvalue_update_contract.py:316`,
  `test_opaque_call_result_contract.py:147-151`) follow the slot change.

### 6.3 Expected results that change because of D2, D3 and D4

"Fatal" means: exit status 1, stderr ends with `Unhandled exception: <msg>`,
and nothing after the failing release runs. The harnesses these tests use
assert exit status 0 (`tests/unit/btrc/dual_frontend_harness.py:110`,
`selfhost_snippet_harness.py:107`, `runtime_ownership_harness.py:234`), so
each is re-pinned to the fatal outcome. Where one fixture runs several
cases in one process, the destructor case moves to a fixture of its own and
the others keep running.

| Test (fixture) | By | Old expected | New expected |
| --- | --- | --- | --- |
| `test_cleanup_reentrancy.py::test_throwing_cleanup_preserves_primary_in_both_compilers` (`CleanupReentrancyRuntime.btrc:22`) | D2 | hook error during unwinding swallowed; primary caught; `cleanupTrace==321`; exit 0; `PASS: cleanup reentrancy` | fatal, `cleanup failure`, after hook 3 and at hook 2 |
| `test_cleanup_reentrancy.py::test_unhandled_throw_runs_level_minus_one_in_both_compilers` (`CleanupUnhandledRuntime.btrc:62`) | D2 | exit 1; stderr `cleanup:3\ncleanup:2\ncleanup:1\nUnhandled exception: unhandled primary\n` | exit 1; stderr `cleanup:3\ncleanup:2\nUnhandled exception: cleanup failure\n`. A second fixture whose destructors do not throw pins the original line order for 3.3 |
| `test_collection_throwing_teardown.py::test_throwing_free_is_strict_and_has_dual_frontend_parity`, `::test_throwing_free_is_sanitizer_clean` (`CollectionThrowing{Vector,Array,List,Map,Set}Runtime.btrc`) | D2 | `free()` error caught; all elements destroyed; exit 0 | fatal: `vector-first`, `array-first`, `list-first`, `map-key-first`, `set-failure` |
| `test_delete_take_clear.py::test_delete_takes_and_clears_before_throwing_destructor` (`DeleteTakeClearRuntime.btrc:9`) | D2 | `delete` error caught as `destructor failed`; `PASS: delete take-clear` | fatal, `destructor failed`. The C-ordering pins at `:25-30` stay |
| `test_arc_lifecycle_state_runtime.py::test_arc_lifecycle_state_has_strict_dual_compiler_parity`, `::test_arc_lifecycle_teardown_is_sanitizer_clean` (`LifecycleThrowingOwnerRuntime`, `LifecycleThrowingCycleRuntime`, `LifecycleFifoErrorsRuntime`, `LifecycleEmptyErrorRuntime`, `LifecycleConstructorAbandonRuntime`) | D2 | hook errors caught: `owner hook failure`, `owner cycle failure`, `first child failure`, empty, `constructor failure`; exit 0 | fatal: `owner hook failure`; `owner cycle failure`; `first child failure`; an empty message; `child teardown failure` (raised while `constructor failure` unwinds) |
| same two tests (`LifecycleResurrectionRuntime.btrc:20,31`) | D3, D2 | `cannot retain destroying managed object` caught at `:52`, `:67`; exit 0 | fatal with that message, whether the retain is lowered in the hook (try form, uncaught, D2) or in the function it calls (plain form) |
| `test_arc_hidden_lifecycle_boundaries.py::test_hidden_arc_boundaries_free_wrappers_before_rethrow` (`MutexThrowingCycleBoundaryRuntime.btrc:22`, `ThreadThrowingCycleBoundaryRuntime.btrc:22`) | D2 | `mutex cycle hook failure` and `thread cycle hook failure` caught | fatal with each message |
| `::test_worker_arc_cleanup_error_transfers_after_reclaiming_results` (`ThreadWorkerCleanupErrorRuntime.btrc`) | D2 | `join()` re-raises `worker cleanup failure` | fatal on the worker thread, `worker cleanup failure` |
| `::test_worker_entry_and_capture_errors_transfer_after_full_cleanup` (`ThreadWorkerEntryErrorRuntime.btrc`) | D2 | body error `worker body failure` wins over hook errors; later phases expect `capture cleanup failure`, `final drain failure` | fatal in the first phase, `capture cleanup failure`. A phase with a throwing body and clean destructors keeps pinning `worker body failure` at `join` |
| `::test_mutex_set_forces_old_cycle_and_preserves_callback_error` (`MutexSetCycleBoundaryRuntime.btrc:24,27`) | D2 | `owner.set()` caught as `first mutex set failure` | fatal with the message of whichever hook the drain runs first; the fixture is reduced to one throwing hook |
| `::test_guarded_thread_mutex_failures_release_all_resources` (`ThreadMutexEmptyErrorRuntime.btrc:16`, `MutexRetainFailureRuntime.btrc:37,54,90`) | D2, D3 | empty error caught twice; `cannot retain destroying managed object` caught three times | fatal with an empty message; fatal with `cannot retain destroying managed object` at the first case (`Mutex(self)` is the plain form) |
| `test_production_readiness_contract.py::test_throwing_return_and_initialization_paths_reclaim_every_allocation` (`ProductionThrowingCleanupRuntime.btrc:24`) | D2 | `return cleanup failed` caught | fatal, `return cleanup failed` |
| `test_string_coercion_contract.py::test_target_string_coercion_is_exactly_owned_across_both_compilers` (`StringCoercionExceptionRuntime.btrc:43`) | D2 | `return cleanup` and `fstring cleanup` caught | fatal, `return cleanup` |
| `test_assignment_lifetime_contract.py::test_managed_compound_physical_slots_commit_once_and_unwind_safely` (hook `:1029-1033`) | D2 | `destructor failed` caught; `holder.item.id == 71` | fatal, `destructor failed` |
| `test_consuming_ownership_contract.py::test_consuming_handoff_is_cleared_before_a_throwing_call` (hook `:257`) | D2 | `boom` caught; exit 0 | fatal, `boom` |
| `test_mutex_exception_ownership_contract.py` (three tests, hooks `:33`, `:99`, `:164`) | D2 | `return cleanup`, `argument cleanup`, `receiver cleanup` caught | fatal with each message |
| `test_opaque_call_result_contract.py::test_result_storage_preserves_throwing_suffix_and_owned_result_cleanup` (hook `:113`) | D2 | `argument cleanup` caught; `trace==2` | fatal, `argument cleanup` |
| `tests/unit/python/test_interface_runtime_boundaries.py::test_nullable_interface_query_unwinds_failed_temporary_cleanup` (hook `:546`) | D2 | `cleanup failed` caught three times | fatal, `cleanup failed` |
| `test_managed_compound_update_c11.py::test_arc_field_publication_is_strict_c11_and_unwind_safe`, `::test_arc_field_publication_is_sanitizer_clean` (hook `:265`) | D2 | `simplePostcommitMatrix` catches `destructor failed` | fatal, `destructor failed`. `precommitMatrix` (hook `:286-301`, catches inside the hook) is unchanged |
| `test_module_units.py::test_collection_release_boundaries_preserve_reentrant_throwing_destructors` (hook `:5261`), `::test_collection_return_owner_survives_throwing_epilogue` (hook `:5412`) | D2 | `destructor` and `pending cycle` caught; stdout `PASS\n` | fatal with each message |
| `test_native_callbacks.py::test_native_callback_result_cleanup_when_receiver_destructor_throws` (hook `:537`); `test_native_managed_resources.py::test_borrowed_resource_result_precedes_throwing_argument_cleanup` (hook `:758`) | D2 | `receiver destruction` caught; exit 0 | fatal, `receiver destruction` |
| `test_native_objective_c_blocks.py::test_objective_c_block_callback[result-cleanup]` | D2 | `destructor failure` caught; empty stderr | fatal, `destructor failure` |
| `test_native_objective_c_super_admission.py::test_scoped_super_admission[24, 25]` (hook `:303-308`) | D2 | mode 24: exit -6, stdout `receiver released\nnative released\n`, stderr has `receiver destruction failure`. Mode 25: exit -6, stderr has `after failure` and not `receiver destruction failure` | both: exit 1, stderr `Unhandled exception: receiver destruction failure`, stdout stops after `receiver released\n` |
| `test_background_jobs_runtime.py::test_bounded_background_jobs_on_both_frontends_and_c_compilers`, `::test_background_jobs_managed_callbacks_with_sanitizers` (`tests/native/background_jobs/BackgroundJobsConformance.btrc:11-14`, golden `background_jobs_conformance.expected`) | D2 | the hook error becomes `BACKGROUND_JOB_FAILED` 64 times; exit 0 | fatal on the worker thread, `temporary cleanup failed`. The case moves out of the conformance program; the golden loses its lines |
| `::test_background_jobs_sdk_failures_and_retry` (`BackgroundJobsFailures.btrc:13`) | D2 | `CLOSE_WORKER_FAILED`; `PASS: background jobs failure recovery` | fatal, `work disposal failed`; the case moves to its own fixture |
| `test_native_ui_core_macos.py::test_macos_ui2_scoped_worker_signal[UI2MacOSButtonCloseFailure]` (hook `:13`) | D2 | `button receiver cleanup failed` caught; a `PASS:` marker; then exit -6 with `Callback scope released before cancellation completed` | exit 1, `Unhandled exception: button receiver cleanup failed`; no marker, no -6 |
| `test_arc_concurrency_regressions.py::test_arc_concurrency_regressions_are_strict_c11_clean`, `::..._thread_sanitizer_clean` (`fixtures/arc_concurrency_regressions.c:394-407`, `434-475`, `531`) | D3 | calls `__btrc_arc_retain`; "delete wins" is observed through a custom `raise` that `longjmp`s | the fixture calls `__btrc_arc_try_retain` and tests its failure return; both race outcomes stay recoverable. Its `raise` callbacks return instead of jumping |
| `test_runtime_helpers_c11.py::test_foreign_thread_boundary_cleans_tls_and_contains_exceptions` (`:91-155`) | D4 | asserts `try_top`, `try_stack`, `cleanup_top`, `cleanup_stack`; mode 2 pins nested rejection through them; mode 3 expects a throwing cleanup during unwinding to be swallowed | asserts `error_pending == 0`, `foreign_wait == 0`, `native_entry_depth == 0`; mode 2 pins rejection through the depth; mode 3 is removed with the registration API it drives |
| no test | D4 | a throw from `deliver()`, `deadlineFired` or the tray wake jumps to the `try` around `[NSApp run]` | the failure is recorded and the application stops; `run()` rethrows it. Gate B6 adds the first tests |

Unaffected, checked: tests that expect a non-zero exit and a substring from
a stdlib destructor (`test_callback_registration_contract.py:1144,1971,2113`,
`test_core_audio_device_runtime.py:208,228-229`,
`test_native_linux_providers.py:372-373`); the `failure = "abort"` tests
(`test_native_callbacks.py:341-372`, `test_native_callback_tables.py:160-168`,
super-admission modes 8, 9, 10, 23, 26); every corpus program;
`tests/corpus/threads/NativeThreadInvoke.btrc`; the tests that throw through
a `CFunction` called by btrc code
(`test_callback_registration_contract.py:443-458,586-615,2048-2096`,
`tests/native/gui/MacOSDirectoryPickerConformance.btrc:7-23`,
`MacOSFilePickerConformance.btrc:7-20`), which keep propagating through the
thunk and the caller's guard. No test throws from a callback that foreign C
invokes.

Boundary records and pins that change for these decisions alone:
`asset.cycles_c` (drain without re-raise; plain and try retains),
`asset.threads_c` (depth field, entry-only guard), `asset.mutex_c` (no
guards), the hosted-ABI tables and `test_hosted_abi_contract.py`
(`callback_capable`), and `docs/design/native-interop-ownership.md:819-823`.

### 6.4 Gate tests

Each runs through both compilers and builds with gcc and clang at `-O0` and
`-O2`, strict C11, `-Wall -Wextra -Werror`. Stress cases also run under
AddressSanitizer and UndefinedBehaviorSanitizer where the host has them.

- **P1 placement table.** One snippet per row of the table in 2.6, plus
  nested combinations. Both compilers emit identical C, and each program
  prints an evaluation-order log that matches.
- **E1** the 35 `control_flow` exception programs, 10 in `memory`, 5 in
  `functions`, 3 in `threads`, and `GenericMethodExceptions`, goldens
  unchanged.
- **E2** nested stress: `try`/`catch`/`finally` to depth 8, each body one of
  {throws, returns, breaks, continues, falls through}, generated from one
  template; the oracle is a log compared with a table computed from 1.3.
- **E3** uncaught throws from `main`, a constructor, a lambda, a generic
  method, a `finally`, and `btrc_main`: destructor output, then the line,
  then exit 1.
- **E4** message edge cases: empty, 1023, 1024 and 4096 bytes; a throw of
  the catch binding; a throw of a string the pad then releases.
- **E5** every program the deleted adversarial tests rejected: compiles,
  and keeps aggregate and pointer values across a caught throw.
- **A1** leak and double-free freedom for every `memory` exception program
  and the `*Throw*`, `*Exception*`, `*Cleanup*` fixtures that survive 6.3.
- **A2** a throw at each position of an expression with four owned
  temporaries, and in a `do`/`while` condition and a `for` update on the
  first iteration: each temporary released exactly once.
- **A3** destructors: every row of 6.3; a hook that catches its own
  failure and returns; a hook failing during unwinding; a hook failing at
  the program-entry cycle flush (exit 1, the message).
- **A4** constructor throws with partially initialized fields.
- **A5** retains: `Node me = self;` in `__del__` with and without a catch
  in the hook (caught; fatal); a retain of a destroying object in a
  function the hook calls (fatal, plain form); `self.field = null` and an
  unlink in a hook (releases: no guard in the emitted C).
- **B1** `test_native_callbacks.py:346-372` and
  `test_native_callback_tables.py:160-168` unchanged.
- **B2** a `qsort` comparator that throws on the third call, inside a
  `try`: the catch runs, later comparator calls do not run its body, the
  array is a permutation of its input.
- **B3** a raw callback invoked from a C harness on a foreign thread with
  no btrc caller: exit 1, `Unhandled exception: <msg>`.
- **B4** two raw callbacks under one foreign call, the first throws, the
  second contains a `try`: the second's body does not run and its `catch`
  does not see the first's error.
- **B5** a generated adapter entered from a native release while a frame
  is unwinding: it runs, and the original error reaches its `catch`.
- **B6** macOS: `deliver()`, `deadlineFired` and the tray wake each made to
  fail: the application stops and `run()` throws the recorded message.
- **B7** a thread whose entry throws, joined and unjoined;
  `__btrc_native_thread_invoke` modes 0, 1, 2 and a call from a btrc
  thread.
- **B8** `nm` on a linked exception program shows no `setjmp`, `_setjmp` or
  `longjmp`.
- **Z1** zero checks: for each corpus program with no `throw`, no `delete`,
  no thread and no `__del__` that retains, the emitted C contains no
  `error_pending` and none of the generated label prefixes of 2.4.
- **Z2** differential: with deletion disabled through an internal option of
  `IROptimizer`, reachable only from the test drivers, E1 to E4 and A1 to A5
  produce the same stdout and exit status.
- **Z3** module units: an edit that makes a callee throw, and an edit that
  makes it stop, each match a clean build byte for byte
  (`test_an_effect_changing_edit_matches_a_clean_build`,
  `test_module_units.py:1992`, retargeted and doubled).
- **Z4** the solve is order independent: shuffled clause order gives the
  same solution.
- **Z5** `--emit-error-effects` output is identical from both compilers for
  every corpus program. One program has an interface whose only throwing
  implementation is in another module, and takes no function's address:
  the dispatcher's guard survives.

Then the full matrix once: `make test`, `make test-c11`, `make bootstrap`,
lint, format, generated-source, extension and hygiene gates.

---

## 7. Implementation order (D9)

File paths and line numbers in this section are against the integration
tree, `9d122d763` on `c2/integration`. "py" is `src/compiler/python`, "bt"
is `src/compiler/btrc`. Native adapter lowering lives in
`ir/lowering/native/` in both trees: `{boundary,c,com,cpp,java,objc}.py`
and `{Boundary,C,Com,Cpp,Java,Objc}.btrc`.

### 7.1 Step 0, done

**Measurement.** Without any try retain, 48.0% of the compiler's 11,119
reachable functions may throw (5,335), and 23% to 52% in the twelve stdlib
programs measured. Throw statements alone account for 41.6% of the
compiler: 644 functions contain one, and `Vector` holds 579 of the 1,161
throw sites. The first retain rule, following direct calls from hooks, took
the compiler to 53.1%. The amended rule (2.8) adds nothing in any of the 15
programs. `R` is true for the compiler and both GUI programs. In the
compiler it kept 2,337 of 84,170 guarded sites live, 2,129 of them the
traversal callback in generated visit functions, which D12 now classifies
clean. The measurement also found interface dispatch unsound under a single
`R` in three stdlib programs, which D11 fixes with one atom per interface
method. The numbers come from the Python compiler's optimized IR. BTRSmith
was not measured.

**Audit.** The registration and write-before-register sites are listed in
`~/.cache/btrc/clones/c2-wave4-scratch/step0/audit/`:
`python-sites.tsv` (149 registration rows, 87 write-before-register rows),
`btrc-sites.tsv` (175 and 73), and a notes file for each. The largest kind
in both is native adapter state, 64 rows each. The write-before-register
rows are 43 owned-initializer, 25 borrow-then-retain and 6 hoisted
uninitialized in Python (37, 24 and 5 in btrc), which slot rules 3, 2 and 1
cover in that order, plus 13 and 7 other shapes the notes describe. One
slot is uncounted in both lowerers: the `finally` return slot, fixed by D13
in step 9. Steps 9 to 13 work through the lists; a row is closed when its
site declares a slot by the rules of 2.5.

### 7.2 The steps

One commit per step. Each step needs only this document and the commits of
the steps before it. Counts are the two structure inventories after the
step: Python files, then btrc files. They are 96 and 104 today. The pins
change in the same commit: `tests/unit/python/test_python_compiler_structure.py:17,19`,
`tests/unit/btrc/test_compiler_structure_contract.py:518` and its file and
owner lists, `tests/unit/python/test_lowering_architecture.py:24,82`,
`docs/design/compiler-structure.md:7,108,253`.

The switch is the environment variable `BTRC_ERROR_RETURN=1`, read at both
process entries from step 6. Until step 16 the default lowering is today's,
and the C-output parity pin holds without regeneration. "Parity on S"
means both compilers emit byte-identical C for the named programs, through
the parity harness on that list. "Builds" means the emitted C compiles with
gcc and clang at `-O2 -std=c11 -Wall -Wextra -Werror` and prints the
program's golden output.

| # | Step | Files, py | Files, bt and shared | Boundary records re-accepted | Counts | Cheap check |
| --- | --- | --- | --- | --- | --- | --- |
| 1 | Align the fall-through predicate (4.6) | `ir/nodes.py` (`IRStatementSequence.may_fall_through`, `:1106`) | none | none expected; the four IR records and the C records if bytes move | 96, 104 | parity on six new snippets with a never-returning call in an initializer, a comma expression and a statement expression; builds |
| 2 | Renumbering covers labels (2.4) | `ir/optimizer.py` (`_renumber_temporaries`, `:915`) | `ir/optimization/Optimizer.btrc` (`renumberTemporaries`, `:1440`) | none (no boundary fixture has a label) | 96, 104 | parity on `ExceptionsFinallyControlFlowEscape`, `ExceptionsFinallyContinueEscape`, `ExceptionsControlEscapeFrameCleanup`, `TryFinally`; builds |
| 3 | One Stage 5 order (4.6); the Python optimizer moves | `ir/optimizer.py` becomes `ir/optimization/optimizer.py`; new `ir/optimization/__init__.py`; its importers in `application/pipeline.py`, `application/modules.py` | `ir/optimization/Optimizer.btrc` (split `eliminateUnreachable`, `:292-298`) | the two optimized-IR records if bytes move | 97, 104 | parity on the `basics` and `algorithms` corpus directories; the order pin in both structure tests |
| 4 | Cycle boundaries in Stage 4 (2.9) | `ir/lowering/functions.py`, `ir/lowering/ownership.py`, `ir/lowering/collections.py`, `ir/optimization/optimizer.py` (installers at `:1163`, `:1283` removed; boundary deletion added), `ir/nodes.py`, `runtime/generated.py` | `ir/lowering/Functions.btrc`, `ir/lowering/ownership/CycleBoundaries.btrc`, `ir/optimization/Optimizer.btrc:93,147`, `generated/runtime/Catalog.btrc`; `src/runtime/core/cycles.c`, `src/runtime/core/manifest.toml` | `managed` raw-IR and optimized-IR; the new row; `metadata.0000`; both order records | 97, 104 | parity on the `memory` corpus programs whose names contain `Cycle`; builds; a program with no cyclable release emits no boundary call |
| 5 | Runtime, additive (2.2): `errors.c`, record fields, four try retains, the drain's park and destroy test, `BTRC_ERROR_RETURN` branches, `error_effect`, `callback_capable` | `runtime/generated.py`, `runtime/catalog.py`, `abi/generated.py`, `abi/hosted.py` | `src/runtime/core/{errors.c,trycatch.c,cycles.c,threads.c,mutex.c,manifest.toml}`, `src/language/hosted_abi.toml` (schema 5 to 6), `src/compiler/codegen/{runtime.py,manifest_fields.py,hosted_abi.py,verification.py}`; bt `generated/runtime/Catalog.btrc`, `generated/hosted_abi/Tables.btrc`, `ir/runtime/Catalog.btrc`, `analyzer/HostedAbi.btrc` | all 270 metadata records; ten new rows; `asset.errors_c`, `asset.trycatch_c`, `asset.cycles_c`, `asset.threads_c`, `asset.mutex_c`; `metadata.0000`; both order records | 97, 104 | the runtime assets alone compile with gcc and clang at `-O2 -Wall -Wextra -Werror`, with and without `-DBTRC_ERROR_RETURN=1`; a C harness drives raise, caught, guard, hook guard, both retain forms, `replace_edge` with `NULL`, and the depth field; the generator rejects a manifest whose drain row reaches the raise |
| 6 | The switch and the IR fields (2.3) | `main.py`, `cli/compiler.py`, `application/pipeline.py`, `application/modules.py` (`_cache_context`, `:1111`), `artifacts/cache.py`, `ir/nodes.py`, `ir/verifier.py`, `backend/c_emitter.py` | bt `BtrccMain.btrc`, `cli/WindowsMain.btrc`, `cli/MacOSMain.btrc`, `cli/Driver.btrc` (cache identity, `:1774`), `pipeline/Models.btrc`, `pipeline/Pipeline.btrc`, `pipeline/ModuleUnits.btrc:1005`, `ir/Model.btrc`, `ir/Emitter.btrc`; `tests/harness/cache.py` | the four Python IR records | 97, 104 | default-mode C is byte-identical to step 5 for the parity list's first 50 programs; with the variable set, each unit starts with the define and builds; `--module-units` with the variable prints the stated error in both |
| 7 | Stage 5 package (4.4, 4.5), inert while no call has `unwind`; `--emit-error-effects` | new `ir/optimization/exceptions/{__init__,effects,guards}.py`; `ir/optimization/optimizer.py`; `cli/compiler.py` | new bt `ir/optimization/exceptions/{Effects,Guards}.btrc`; `ir/optimization/Optimizer.btrc`, `ir/Stage.btrc`, `pipeline/Pipeline.btrc`, `cli/Driver.btrc` (usage, `:201`) | none | 100, 106 | new `test_error_effect_analysis.py`: hand-built IR in both compilers, the seven deletion rules one by one, an interface with a throwing and a clean implementation (D11), shuffled clause order (Z4) |
| 8 | Extract `ir/lowering/Exceptions.btrc`: a move, default lowering unchanged | none | new bt `ir/lowering/Exceptions.btrc` from `ir/lowering/Statements.btrc` (the throw case at `:879-906`, `emitReturnTryPop` to `escapesContinue` at `:929-1040`, `lowerTryCatch` and `lowerTryCatchInner` at `:1461-1830`); `ir/lowering/Statements.btrc`, `ir/lowering/Lowerer.btrc`, `ir/Stage.btrc` | none | 100, 107 | one `btrcc` build; its C for the 35 `control_flow` exception programs is byte-identical to the previous binary's |
| 9 | Under the switch: slots (2.5), pads, `throw`, frame exit, program entries (3.3), the `finally` return slot's own reference (D13). `try` prints the stated error | `ir/lowering/{exceptions,ownership,calls,statements,control_flow,functions,classes,collections,iteration,gpu,storage,declarations,lowerer,session,translation_unit}.py`; the foreign-failure throws in `ir/lowering/native/{c,com,cpp,java,objc}.py` | bt `ir/lowering/{Exceptions,Statements,ControlFlow,Functions,Declarations,Context,Lowerer,Types}.btrc`, `ir/lowering/ownership/{Lifetime,Calls,CycleBoundaries,ManagedTypes,Operands}.btrc`, `ir/lowering/native/{C,Com,Cpp,Java,Objc}.btrc`, `ir/runtime/References.btrc` | none (default unchanged) | 100, 107 | under the switch: parity on 12 new snippets (a throw at each scope depth, owned temporaries, a constructor throw, an uncaught throw, a `return` of a branch local through `finally`); builds; E3 output; default-mode parity on the 35 exception programs |
| 10 | Under the switch: guard placement (2.6), G1 to G3 | `ir/lowering/{exceptions,calls,expressions,statements,control_flow}.py` | bt `ir/lowering/{Exceptions,Expressions,Calls,Statements,ControlFlow}.btrc`, `ir/lowering/ownership/Calls.btrc` | none | 100, 107 | gate P1 under the switch; A2 |
| 11 | Under the switch: retain forms by role (2.8), `try`/`catch`/`finally` (2.7) | `ir/lowering/{exceptions,ownership,statements,expressions,classes}.py` | bt `ir/lowering/{Exceptions,Statements,ControlFlow,Declarations}.btrc`, `ir/lowering/ownership/{Lifetime,ManagedTypes}.btrc` | none | 100, 107 | under the switch: parity and builds on the 35 `control_flow` exception programs with their goldens; E2 at depth 3; A5 |
| 12 | Under the switch: thunks and the wait bracket (3.2), threads, descriptors, the roles `visit`, `destroy`, `interface_dispatch` and `implements` (D11, D12) | `ir/lowering/{exceptions,expressions,functions,concurrency,ownership,calls,classes}.py` | bt `ir/lowering/{Exceptions,Expressions,Callables,Concurrency,Declarations}.btrc`, `ir/lowering/ownership/ManagedTypes.btrc` | none | 100, 107 | under the switch: B2, B3, B4 and B7 as small programs with C harnesses; the `threads` corpus builds with goldens; `--emit-error-effects` matches between compilers on six snippets, three with interfaces |
| 13 | Under the switch: generated adapters (3.1), the thread token; rehome `JavaAdapterValidator` | `ir/lowering/exceptions.py` (`native_callback_boundary`, `:2367`), `ir/lowering/native/{boundary,c,com,java,objc}.py`, `ir/verifier.py` (the JNI adapter validator) | bt `ir/lowering/native/{Boundary,C,Com,Java,Objc}.btrc`; new `ir/optimization/JavaAdapters.btrc` holding `JavaFrameState` and `JavaAdapterValidator` (from `ir/optimization/Cleanup.btrc:170`, `:194`); `ir/optimization/Optimizer.btrc:87,140`; `tests/unit/btrc/fixtures/JniAdapterVerifier.btrc`, `tests/native/objective_c/ObjectiveCEmitter.btrc` | none | 100, 108 | under the switch: B1 and B5 with C harnesses; the sources of `test_native_callbacks.py` and `test_native_callback_tables.py` emit identical C from both compilers in default mode |
| 14 | Stdlib: the macOS run-loop callbacks (3.4). Valid under both lowerings | none | `src/stdlib/UI/Native/MacOS/{MacOSRunLoop,MacOSApplication}.btrc`, `src/stdlib/UI/Native/Tray/MacOS/MacOSTray.btrc` | none | 100, 108 | both compilers emit identical C for `tests/native/gui/NativeApplication.btrc` and `NativeGUI.btrc`; B6 on a macOS host |
| 15 | (8a) Module units and archives under the switch (4.7); the `--module-units` refusal goes | `application/{modules,pipeline}.py`, `artifacts/{stdlib,package_archive,cache}.py` | bt `pipeline/{ModuleUnits,Pipeline}.btrc`, `artifacts/PackageArchive.btrc`, `cli/Driver.btrc`; `tests/benchmarks/perf.py`; `tests/unit/btrc/fixtures/ModuleRecordDriver.btrc` | none | 100, 108 | the record interchange test on version 7; Z3 under the switch; then one `make bootstrap` with `BTRC_ERROR_RETURN=1`, alone on the machine, reaching the fixed point |
| 16 | (8b) Flip: the variable defaults on, `BTRC_ERROR_RETURN=0` selects the old lowering. Re-pin 6.3. Regenerate the parity list and the bench baseline | the default in `cli/compiler.py`; tests | bt the default in `cli/Driver.btrc`; `tests/fixtures/c_output_parity/identical.txt`, `tests/fixtures/benchmarks/baseline.json`, every test and fixture in 6.3 | the `surface` and `managed` C-output records of both compilers; the four IR records | 100, 108 | `make bootstrap`; Z1, Z2, Z5; the E, A and B gates |
| 17 | Delete (section 5): the old lowering, the planner, the registry, 21 rows, the `#else` branches, the switch, the retired tests | everything in 5.1 and 5.3; `ir/lowering/*.py`, `ir/lowering/native/*.py`, `ir/optimization/optimizer.py`, `ir/verifier.py`, `ir/nodes.py`, `application/modules.py`, `backend/c_emitter.py` | bt delete `ir/optimization/setjmp/{Analysis,Safety}.btrc`, `ir/optimization/Cleanup.btrc`; `ir/Model.btrc`, `ir/Emitter.btrc`, `ir/optimization/Optimizer.btrc`, `pipeline/Pipeline.btrc`, `pipeline/ModuleUnits.btrc`, `ir/lowering/**`; `src/runtime/core/*`, `btrc_rt.h`, `src/language/hosted_abi.toml`, `src/runtime/link_plan/hosted_platform.py`, both generated catalogs; `.github/ci/tiers.toml`, `tests/unit/python/test_qualification_bundle.py`; the drivers in 6.2 | the 21 `null` rows; the kept and dependent rows; all five assets and `asset.btrc_rt_h`; `metadata.0000`; both order records; the four IR records | 100, 105 | parity on the first 50 programs of the list and the 35 exception programs is unchanged against step 16 except for the define line; `nm` (B8); the generated-source check |
| 18 | Documents | none | `AGENTS.md` (Stage 4 and 5 descriptions, package list, asset list, record count), `docs/design/compiler-structure.md`, `compiler-parity.md`, `separate-compilation.md`, `artifact-publication.md`, `stage-b-reuse-keys.md`, `arc-runtime.md`, `native-interop-ownership.md`, `hosted-abi-families.md`, `compile-performance.md`, `src/language/package-manifest.md` | none | 100, 105 | the documentation link and inventory checks |
| 19 | Gate | | | | | the full matrix once |

Counts, explained. Python: 96, plus `ir/optimization/__init__.py` at step 3
(the optimizer move is neutral), plus three files at step 7. btrc: 104, plus
`Effects.btrc` and `Guards.btrc` at step 7, plus `Exceptions.btrc` at step
8, plus `JavaAdapters.btrc` at step 13, minus `Analysis.btrc`,
`Safety.btrc` and `Cleanup.btrc` at step 17.

Mirror. After the wave `ir/optimization/optimizer.py` mirrors
`ir/optimization/Optimizer.btrc`, `ir/optimization/exceptions/` exists in
both, `ir/lowering/exceptions.py` mirrors `ir/lowering/Exceptions.btrc`,
and `ir/lowering/native/` is already one to one. `ir/verifier.py` still
maps to `Realtime.btrc`, `JavaAdapters.btrc` and `IRJumpVerifier` in
`ir/Emitter.btrc:1553`; D9 does not ask for that to change.

Steps 8 to 13 each need one `btrcc` build for their check, under the
`btrcc-build` lock. No step runs the full suite. Step 15 runs one bootstrap
and step 16 another, each alone on the machine.

---

## 8. Open questions

Step 0 closed the first question of the previous revision. The retain rule
is the amended one in 2.8, and hook reachability is gone.

**Q1. The audit's remaining shapes.** The step 0 notes list 13
write-before-register shapes in Python and 7 in btrc that are none of
owned-initializer, borrow-then-retain or hoisted-uninitialized, and some
lesser ownership cases beside the `finally` return slot (D13). Each must be
closed against the slot rule in steps 9 to 13. A row that cannot be made
`NULL` or owned blocks the deletion of the destroyed set in 5.2 and is
reported before step 16.

**Q2. BTRSmith and btrcc were not measured.** The step 0 numbers come from
the Python compiler's optimized IR for the compiler, two GUI programs and
twelve stdlib programs. Recommend reading `--emit-error-effects` for
BTRSmith at step 12, when both compilers can print it, and comparing the
two compilers' output for the compiler itself there.

**Q3. Half the compiler may throw.** 48.0% of the compiler's functions may
throw with no retain rule at all, and 41.6% from throw statements alone,
most of them bounds checks in `Vector` and `Map`. I10 holds for the other
half. This is what the language means today, not a defect of the lowering.
It is recorded so that the step 16 measurement has a number to compare.

**Q4. Stdlib destructors that throw.** Thirty files (5.4). They become
fatal exits with their message. Recommend leaving them this wave: no test
catches one, and the message is preserved.

**Q5. One program-wide `R`.** After D11 and D12, `R` governs indirect calls
through function values and callback-capable foreign calls only. In the
compiler that was 208 of 84,170 guarded sites. In the GUI programs it is
about 28% of guarded sites, mostly foreign calls. Recommend shipping it.

**Q6. By-name calls from native sources.** A native package source that
calls a may-throw btrc function by name gets no thunk (3.2). Recommend a
manifest rule that such callees are declared as bindings, checked when the
package is built.

**Q7. Read the flag through the record, or cache its address?** Recommend
the record field. Cache only if the step 16 measurement shows repeated
lookups.

**Q8. Catch type annotation.** The self-hosted lowerer records the
annotated type (`Statements.btrc:1625-1627`), Python always uses `string`
(`exceptions.py:2313`). The C is the same. Recommend noting it in
`compiler-parity.md`.

**Q9. A throw in `catch` skips the sibling `finally`.** Kept, by decision.
The language question is separate.

---

## 9. Review resolution

"Parity" is `exceptions-parity.md`, "Bound" is
`exceptions-breaker-boundaries.md`, "Sem" is
`exceptions-breaker-semantics.md`.

| Finding | Resolution | Section |
| --- | --- | --- |
| Parity B1: labels are not renumbered; no naming source | A Names section: prefixes, allocation moment, renumbering extended to labels, gotos, `unwind` and `error_exit`. Stage 5 allocates no name | 2.4, step 2 |
| Parity B2: Stage 5 cascades differ | One normative order; btrc splits `eliminateUnreachable`; Python reorders when its optimizer moves; both structure tests pin it | 4.6, step 3 |
| Parity B3: cycle boundaries inserted after Stage 4, in different stages | D6: all boundaries in Stage 4 in both. D2: they cannot raise, so they carry no guard. The program boundary is deleted in Stage 5 by callee name. The exception-bit gate becomes an unconditional slot | 2.9, 2.5, step 4 |
| Parity B4: the exception bit shapes output and no branch was chosen | The "on" branch, unconditional. A table of every reader in both trees. I10 covers guards and labels only, and every program with an owned call result changes text | 2.5, Invariants |
| Parity B5: placement order left open | D1 moves placement to Stage 4. It is defined on emitter print order, with obligations G1 to G3, a row per construct, and an internal error where it would reorder. Gate P1 is the shared table | 2.6, 6.4 |
| Parity S1: unreferenced labels rejected; barrier bodies | Deletion rules 2 to 4 remove unreached stages and unreferenced labels. Verification pairs every `unwind` with its guard. Barrier bodies end their pad inside the body | 4.5, 2.5 |
| Parity S2: fall-through predicates differ | One rule, written out; Python is aligned first | 4.6, step 1 |
| Parity S3: classification should be data | A table keyed on catalog rows, hosted rows with an explicit `callback_capable` column, and program definitions. A declaration with no definition is foreign. Macro-text names count as references. A role field is set in Stage 4 | 4.3, 2.3, 3.2 |
| Parity S4: record version 7 by content only | The exact grammar: flag order, the two new sections, atom syntax, sorting. `@graph-edges` is not used | 4.7 |
| Parity S5: boundary re-acceptance deferred | Each step lists the records it re-accepts | 6.1, 7 |
| Parity S6: one runtime cannot serve both lowerings | The runtime tests `BTRC_ERROR_RETURN`; emitters print the define when the module flag is set; new helpers have new names and are `static inline` | 2.2, steps 5, 6 |
| Parity S7: the switch has no mechanism | An environment variable read at both entries, inherited by workers, in the module-unit context and both artifact caches and the test harness fingerprint; refused with `--module-units` until step 15; a fixed error for `try` at step 10 | 7 step 6, 4.8 |
| Parity S8: step 8 combines too much; bootstrap runs last | Step 15 is module units under the switch plus a bootstrap with it on. Step 16 is the flip. Deletion is step 17 | 7 |
| Parity S9: file inventory wrong | Counts per step. `JavaAdapterValidator` is rehomed at step 13, before `Cleanup.btrc` goes. The Python optimizer moves at step 3; `Exceptions.btrc` is extracted at step 8. The verifier mapping is stated and left | 7 |
| Parity S10: diagnostics need exact text | A table of texts, the ordering rule, the owner prints the same in module units | 4.8 |
| Parity note: IR dumps not comparable | `--emit-error-effects` in both; gate Z5 | 4.8, 6.4 |
| Parity note: I11 overstates parity | Reworded to programs in the manifest; the six missing exception programs are named as a target | Invariants, 6.2 |
| Parity note: `result_type` | Removed. Stage 4 lowerers are typed and Stage 5 creates no temporary | 2.3, 2.6 |
| Parity note: variable-length arrays | The existing nesting owners are named | 2.5 |
| Bound 1: `[NSApp run]` does not return | D4: the three callbacks catch, record and stop the application; plumbing specified | 3.4, step 14 |
| Bound 2: nothing owns a stale flag | D4: thunks with entry skip and exit report, the wait count, epilogue checks in both program entries | 3.2, 3.3 |
| Bound 3, Sem 3: Stage 5 inserts raising calls | D2 makes flushes unable to raise; D6 moves installation to Stage 4. A hook failing at the entry flush is fatal with its message (gate A3) | 2.9, 2.2 |
| Bound 4, Sem 4: `error_effect` cannot be single-valued | A set, validated against manifest dependencies. After D2 no drain has an effect, and the generator rejects a drain row that reaches the raise | 2.2 |
| Bound 5: the retain rule contradicts a pinned test | D3 as amended. The race fixture calls the plain form today; it is re-pinned to the try form and keeps both outcomes | 2.8, 6.3 |
| Bound 6, Sem note 10: native thread invoke loses nested rejection | `native_entry_depth`, held by the helper and by the thread wrapper | 3.5 |
| Bound 7: module units do not reach the least fixed point | D8: records hold clauses; the owner solves from all-false every build; reuse compares the facts a unit read against that solution | 4.7 |
| Bound 8: one runtime, two lowerings | As Parity S6 | 2.2 |
| Bound 9: the switch is in no cache key; Z2 needs a switch after deletion | The variable is in every key. Z2 uses an internal optimizer option reachable from test drivers, which outlives the switch | 7 step 6, 6.4 |
| Bound 10: the step order gates too late | Per-commit boundaries; bootstrap under the switch at step 15; delete at step 17 | 7 |
| Bound note 11: re-entry by other routes | `callback_capable` is explicit and includes `raise`, `kill`, `fork`, `forkpty`. By-name calls from native sources are outside the contract (Q5) | 4.3, 3.2 |
| Bound note 12: adapters entered during a pad would abort | Adapters park an ambient error instead of treating it as their failure; the hook guard parks too | 3.1, 2.2 |
| Bound note 13: runtime-invoked references counted as address-taken | Thunks, and so `R`, come only from references the source wrote. A throwing thread body or hook no longer implies `R` | 3.2 |
| Bound note 14: deletion and audit lists incomplete; "memory safe" claim | Lists extended (`hosted_platform.py:118`, the destroyed set, the named tests). The step 0 audit lists every site. The claim is withdrawn: a missing check is unsafe, which is why facts are re-solved | 5.2, 6.2, 7.1, 2.1 |
| Sem 1: a slot can hold a borrowed pointer | D5 rule 2: retain into a scratch temporary, then assign | 2.5 |
| Sem 2: hoisted temporaries uninitialized | D5 rule 1: every slot has an initializer. Staging stays, by declaration position, and the text says why | 2.5 |
| Sem 5: I4 and the stale-flag claim contradict | D5 rule 3: an owned result goes straight into its slot before the guard. I4 is reworded | 2.5, Invariants |
| Sem 6: dead handlers not pruned | Handler atoms in the clauses; deletion rule 2 removes a handler nothing reaches; a throw in a dead catch body does not count | 4.4, 4.5 |
| Sem 7: hook reachability misses callbacks through foreign code | D3 as amended: there is no reachability set. Outside a hook's own body the plain form is used, which is fatal (I13) | 2.8 |
| Sem 8: the destructor fact is already true for the compiler | D2 removes the fact. Step 0 measured the same concern for the retain rule and the amended rule costs nothing | 2.2, 2.8, 7.1 |
| Sem note 9: the stage split changes hard rule 1 | D1: Stage 4 places, Stage 5 deletes. No rule changes | 4.2 |
| Sem note 11: guard-hook cost | The hook guard copies the message only when the flag is set | 2.2 |
| Step 0: the first retain rule adds 566 may-throw functions to the compiler | D3 amended: the try form only in a `__del__` method and the generated destroy function. Adds none | 2.8, 7.1 |
| Step 0: `replace_edge(slot, NULL)` counted as a retain | D10: it and `unlink_edge` are releases, with no guard and no try sibling | 2.2, 2.8 |
| Step 0: interface dispatch unsound under a single `R` | D11: one atom per interface method, fed by every implementation | 4.3, 4.4 |
| Step 0: the visit callback guarded under `R` | D12: classified clean by the `visit` role | 4.3 |
| Step 0: the `finally` return slot aliases a branch local without a count | D13: the slot holds its own reference | 2.7, step 9 |
| Step 0: native adapter state is the largest registration kind | Named as a slot kind; each row keeps its release | 2.5, 7.1 |
