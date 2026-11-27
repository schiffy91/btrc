# Error-return exceptions

Status: design for Checkpoint 2, Wave 4. No compiler code has changed.
Baseline: `12fe46dbf` on `c2/exceptions-design`. Every `file:line` below is
against that tree.

`try`, `catch`, `finally` and `throw` keep their syntax and their observable
behaviour. What changes is how they reach C. Today a throw is a `longjmp` to a
`setjmp` frame, and every managed local registers itself in a thread-local
cleanup stack so the runtime can release it when a jump passes over it. After
this wave a throw sets a per-thread pending-error flag and returns, each call
that can leave that flag set is followed by an ordinary `if (...) goto`, and
the releases are emitted statically at the end of each scope.

## Decisions in one place

1. **ABI.** One thread-local pending-error slot: `__btrc_tls.error_pending`
   plus the existing `__btrc_tls.error_msg[1024]`. No signature changes. A
   function that leaves with the error pending returns the zero value of its
   return type.
2. **Lowering (Stage 4).** `throw` raises and jumps to the scope's unwind pad.
   Each call that might return with the error pending carries an `unwind`
   label in the IR. Scopes with managed slots end in a staged pad that releases
   the slots with the statements the early-return path already uses.
3. **Analysis (Stage 5, `ir/optimization/exceptions/` in both compilers).** A
   least-fixed-point may-throw analysis over the lowered IR strips the guard
   from every call that provably cannot leave the error pending, puts the
   remaining guards into statement position as explicit checks, and prunes
   the pads nothing reaches.
4. **Foreign boundaries.** Nothing jumps. Generated adapters test the flag
   after the btrc body and apply the binding's `failure`. Runtime-owned
   entries (threads, destructor hooks, mutex callbacks) capture the message.
   A raw `CFunction` callback returns to its foreign caller with the error
   still pending, and the btrc frame that made the foreign call observes it.
5. **Retired.** `setjmp`/`longjmp` in the runtime and generated C, the setjmp
   safety planner in both compilers, `__btrc_launder`, the try stack and the
   dynamic cleanup stack.

## Invariants

Reviewers should hold the design to these. Each is checked by a named
verifier or gate test in sections 4 and 6.

- **I1 Error state.** A thread has one pending flag and one message. Only
  `__btrc_error_raise` sets the flag. Only `__btrc_error_caught`,
  `__btrc_arc_guard_hook` and `__btrc_error_unhandled` clear it.
- **I2 Zero return.** A btrc function that returns with the error pending
  returns `0`, `NULL`, `(T){0}` or nothing, according to its return type.
- **I3 Guarded calls.** In optimized IR, a call that can return with the
  error pending is the last evaluation of its statement and the next
  statement is the check.
- **I4 Value isolation.** The result of a guarded call lands in a compiler
  temporary. Nothing reads it, and nothing observable is written, before the
  check passes.
- **I5 Slots.** At every raise and every guarded call, each cleanup slot the
  chosen pad entry covers holds `NULL` or a counted reference this frame
  owns.
- **I6 Pad order.** A pad releases each slot of its scope once, in reverse
  declaration order, then continues at the enclosing scope's pad, the
  handler, or the frame exit.
- **I7 Handlers run clear.** User code in a `catch`, a `finally`, a
  destructor hook or a thread disposer starts with the flag clear. An error
  that is still propagating is parked in automatic storage for that time.
- **I8 First error wins.** A raise while the flag is set is dropped.
- **I9 No foreign unwind.** No generated construct transfers control across
  a foreign frame. `setjmp`, `longjmp` and `jmp_buf` appear in generated C
  only where user source names them.
- **I10 Zero checks.** A function contains a check only where the analysis
  could not prove the call clean. A function with no such call contains no
  check, no pad and no extra temporary.
- **I11 Parity.** Both compilers build the same IR graph and compute the
  same least fixed point, so the emitted C stays byte-identical.
- **I12 Realtime.** A realtime function contains no raise and no guard.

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
statements, so no stdlib source changes for the ABI itself.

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
  `src/compiler/btrc/ir/lowering/Declarations.btrc:520-533`). A btrc function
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

`__btrc_tls` gains `int error_pending` and keeps `char error_msg[1024]`. A
may-throw function has the same C signature it has today.

The three candidates, against the constraints in the plan:

| Constraint | Hidden out-parameter | Changed return type | Thread-local slot |
| --- | --- | --- | --- |
| C callback signatures that cannot change (`qsort`, `pthread_create`, CFRunLoop sources, signal handlers) | Needs a thunk per callback, and the thunk has nowhere to put the error except thread-local state | Same | Works unchanged |
| Indirect calls: `CFunction<R, Args...>` is the only callable type and renders as a bare C function pointer (`src/compiler/python/ir/lowering/types.py:176-177`), holding btrc functions and C functions alike | The call site cannot know whether to pass the parameter | The call site cannot know which type comes back | The call site tests the slot. A C callee never sets it |
| Interface dispatch through a vtable of function pointers (`src/compiler/python/ir/lowering/classes.py:135-240`) | Every implementation must take the parameter, throwing or not | Every implementation must return the wrapper | Unchanged vtables |
| Generics | Monomorphized, so each instance has its own effect either way | Same | Same |
| `extern` C functions | Unaffected | Unaffected | Unaffected |
| Module units and archives, where the caller is compiled without the callee's body | A stale may-throw bit is a signature mismatch: undefined behaviour at the call | Same | A stale bit is a missing check. The error is delivered late, memory stays safe, and section 4.5 makes the reuse key catch it |
| Cost on the success path | one register, one predictable branch | one branch, wider returns | one thread-local load and one branch per guarded call |

The out-parameter is faster per check, but `CFunction` erases the effect, so
it needs the thread-local slot anyway for every indirect call and callback.
Two conventions in two compilers is more parity surface than the wave can
carry. The slot alone is uniform, and it makes the may-throw bit a fact that
governs where checks go rather than a fact that changes a calling
convention.

`Expect.throws(CFunction<void> action, ...)`
(`src/stdlib/Testing/Testing.btrc:108-113`) calls a btrc function through a
bare pointer and catches what it throws. It keeps working with no change.

Cost. The existing runtime comment at `trycatch.c:2-8` explains why every
per-thread variable is a field of one record: the C compiler folds the
accesses in a function into one address lookup. Checks name
`__btrc_tls.error_pending` directly, as generated code names
`__btrc_tls.try_top` today. Functions with no guarded call touch no
thread-local state at all, which is strictly less than today's mark,
register and discard.

### 2.2 Runtime surface

`src/runtime/core/trycatch.c` is replaced by `src/runtime/core/errors.c`,
category `errors`.

| Helper | Signature | Behaviour |
| --- | --- | --- |
| `__btrc_tls_state` | record | Drops `try_top`, `try_stack`, `try_cap`, `launder_slot`, `cleanup_stack`, `cleanup_top`, `cleanup_cap`. Adds `int error_pending`. Keeps `error_msg`. |
| `__btrc_copy_error_message` | unchanged | unchanged |
| `__btrc_error_raise` | `void (const char*)` | If the flag is set, return (I8). Otherwise copy the message, `"Unknown exception"` for `NULL`, and set the flag. Returns. |
| `__btrc_error_caught` | `void (void)` | Handler entry. Runs `__btrc_flush_cycles_guarded()`, clears the flag. `error_msg` is intact afterwards. |
| `__btrc_error_unhandled` | `_Noreturn void (void)` | Runs `__btrc_flush_cycles_guarded()`, prints `Unhandled exception: %s\n` to stderr, `exit(1)`. |
| `__btrc_arc_guard_hook` | unchanged: `int (hook, object, error, capacity)` | Parks the ambient flag and message in automatic storage, clears the flag, calls the hook, copies and clears any new error, restores the ambient state. Returns `1` if the hook failed. No `setjmp`. |
| `__btrc_raise_captured` | `void (raise, message)` | Calls `raise(message)` and returns. With no `raise`, prints and exits as today. No longer `_Noreturn`. |
| `__btrc_flush_cycles_guarded` | unchanged | Same park and restore around `__btrc_flush_cycles`. |

The ARC descriptor keeps its `guard` and `raise` fields
(`cycles.c:37-50`). `raise` becomes `__btrc_error_raise`, which returns.
`__btrc_arc_raise_unlocked` (`cycles.c:688-692`) loses `_Noreturn`, and each
of its twelve call sites returns its failure value after the call. Every
site already releases its locks first, and `:1521-1531` already has the
`return -1`. `threads.c:159,189` and `mutex.c:123,287,344` return after
`__btrc_raise_captured` the same way.

`__btrc_native_thread_invoke` refuses re-entry when `error_pending` is set,
in place of the `try_top`/`cleanup_top` test at `threads.c:215-216`.
`__btrc_try_state_cleanup` has nothing left to free and is deleted with its
two calls (`threads.c:55,224`).

The generated adapters use `&__btrc_tls.try_top` as a thread identity token
(`src/compiler/python/ir/lowering/functions.py:1348,1475,1596,1714,2276,2596,3963`;
`Declarations.btrc:428,504,687,765,1755,1914,2005`). They switch to
`&__btrc_tls.error_pending`. Any field address identifies the thread
equally.

The manifest gains one field per helper, `error_effect`, written once in
`src/runtime/core/manifest.toml` and generated into both catalogs like
`realtime_effect` is today:

| `error_effect` | Meaning | Helpers |
| --- | --- | --- |
| absent | cannot leave the error pending | everything else |
| `"raise"` | can raise on its own | `delete` of a managed object, `__btrc_thread_join`, `__btrc_thread_free`, the `Mutex` create, get, set and destroy helpers |
| `"retain"` | raises only for a destroying object or owner | the retain, retain-edge and publishing-assign helpers (`cycles.c:987-1201`, `:1521-1531`) |
| `"release"` | raises only by re-raising a destructor-hook failure after a drain | the release helpers and the explicit cycle flush |

### 2.3 IR nodes

No new node kind. Existing kinds gain fields, and the registry fields go.

| Change | Python (`src/compiler/python/ir/nodes.py`) | Self-hosted (`src/compiler/btrc/ir/Model.btrc`) |
| --- | --- | --- |
| Guard: "after this call returns, if the error is pending, continue at this label" | `IRCall.unwind: str = ""` (class at `:202-210`) | `IRCallPayload.unwind` (class at `:126-139`) |
| C type of a guarded call's value | `IRCall.result_type: CType \| None` | `IRCallPayload.resultType` |
| C type of a conditional whose arm holds a guarded call | `IRTernary.result_type: CType \| None` (class at `:321`) | the ternary payload's `resultType` (`IRK_TERNARY`, `:36`) |
| Frame-exit pad label, set in Stage 4 | `IRFunctionDef.error_exit: str = ""` (class at `:747-760`) | `IRFunction.errorExit` (class at `:877-900`) |
| Solved effect, set in Stage 5 | `IRFunctionDef.may_throw`, `IRFunctionDecl.may_throw` (`:432-440`) | `IRFunction.mayThrow`, `IRFunctionDecl.mayThrow` (`:985-996`) |
| Removed | `IRCleanupSlot` (`:162-175`), `IRCall.cleanup_slot`, `IRVarDecl.cleanup_slot` | `IRCleanupSlot` (`:7`), `cleanupSlot` (`:128`, `:144`), `setjmpInferredVolatile` (`:149`, `:740`) |

Control flow uses `IRIf`, `IRGoto`, `IRLabel`, `IRBlock`, `IRReturn`,
`IRVarDecl` and `IRAssign` (`nodes.py:811-913`; `IRK_GOTO`, `IRK_LABEL` at
`Model.btrc:66-67`). The pending read is
`IRFieldAccess(obj=IRVar("__btrc_tls"), field="error_pending")`, built the
way `try_top` is built today (`exceptions.py:2134`; `Statements.btrc:954`).
A check is exactly:

```
IRIf(condition = IRFieldAccess(IRVar("__btrc_tls"), "error_pending"),
     then_block = IRBlock([IRGoto(name = <unwind label>)]),
     else_block = None)
```

The emitter formats these nodes as it does now and gains no logic.

### 2.4 Scopes, slots and pads

This replaces the dynamic cleanup stack with compile-time structure. Every
site that registers a slot today becomes one pad entry. `CleanupScopeState`
(`ownership.py:855-968`) keeps its per-scope stack but holds a slot list in
place of a runtime marker. `CleanupSlotRegistry` (`ownership.py:150-190`)
and the generated `__btrc_cleanup_take_N` adapters go. The self-hosted
owners are the scope marker code at `Statements.btrc:239-260` and
`ManagedLifetime` registration at `ownership/Lifetime.btrc:213-214`.

A scope with slots `s1..sn`, in declaration order, lowers to:

```
{
    <body>                         // guards and raises here name U_k
    <normal exit releases>         // unchanged from today
    IRGoto(E)                      // only if the body can fall through
    IRLabel(U_n)  <take and release s_n>
    ...
    IRLabel(U_1)  <take and release s_1>
    IRLabel(U_0)  IRGoto(<continuation>)
    IRLabel(E)
}
```

- **Staged entry.** A guard or raise that follows the declaration of `k`
  slots of this scope names `U_k`. Slots declared later are not touched, so
  no slot needs hoisting or a zero initializer for its own sake.
- **Take and release** is the statement group `ManagedLifetimeLowerer.release_scope`
  already emits for an early return: copy the slot to a temporary, set the
  slot to `NULL`, release the copy (`ownership.py:1149-1180`). Thread handles
  use `__btrc_thread_free`, strings `__btrc_string_release`, partially
  constructed objects `__btrc_arc_abandon`, as their registrations name
  today. Releases inside a pad carry no guard. A failure there is a
  secondary error and I8 drops it, which is what `__btrc_run_cleanups` does
  by restoring the primary message.
- **Temporaries.** An owned operand or call result that is assigned on only
  some paths of an expression is declared with a `NULL` initializer. The
  `IRStmtExpr` contract already permits zero-literal initializers
  (`nodes.py:402-411`). The
  register-once flag (`ownership.py:1289-1308`) is no longer needed: the
  slot's own value says whether it is live.
- **Continuation.** `U_0` jumps to the parent scope's `U_j`, where `j` is the
  number of parent slots declared before this scope opened. The outermost
  scope of a `try` body jumps to the handler label. The outermost scope of a
  function jumps to the frame exit.
- **Frame exit.** One label per function, recorded in `error_exit`, followed
  by `IRReturn` of the zero value. In `main` it is
  `IRExprStmt(IRCall("__btrc_error_unhandled"))`.
- **Variably modified types.** C forbids a jump into the scope of a variable
  length array from outside it. When a scope declares one after an earlier
  guard, Stage 4 opens a nested `IRBlock` at that declaration for the rest
  of the statement list, so the outer pad sits outside the array's scope.
  The nested block is a scope with its own pad.

Slots are no longer `volatile`. `declaration.is_volatile = True` at
`ownership.py:177` goes, with the `volatile` on call results at
`src/compiler/python/ir/lowering/calls.py:356-360` and the matching
self-hosted code at `src/compiler/btrc/ir/lowering/ownership/Calls.btrc:178`.

I5 is the invariant today's registry already needs, because today any call
may `longjmp`. The lowering that keeps slots `NULL` after a move, a handoff
or a release (`calls.py:327-341`, `381-391`; `ownership.py:1376-1392`) is
unchanged.

### 2.5 Lowering each construct

**`throw e`.** Prepare the operand as a `string` (unchanged). If it is
owned, its temporary is a slot of the current scope. Then:

```
IRExprStmt(IRCall("__btrc_error_raise", [operand], helper_ref="__btrc_error_raise"))
IRGoto(U_k)
```

The pad releases the operand after the runtime has copied the text.

**A call.** Stage 4 sets `unwind = U_k` and `result_type` on every call
whose callee is not locally known to be clean:

| Callee | Guard set in Stage 4 |
| --- | --- |
| a btrc function, method, constructor, lambda body or generated adapter, called directly | yes |
| any call through a function-pointer value, including interface dispatch and a spawned lambda's captured entry | yes |
| a runtime helper with an `error_effect` | yes |
| a foreign function that can call back: any callee that is not a module function, a runtime helper or a hosted-ABI row, and the hosted rows with a function-pointer parameter (`qsort`, `bsearch`, `glob`: `src/language/hosted_abi.toml:15414`, `:12877`, `:14367`) | yes |
| any other hosted-ABI function, any helper without an `error_effect`, any name in `realtime_safe_externals` | no |
| any call inside a pad, a realtime function, or a generated destroy or visit function | no |

Generated destroy and visit functions run inside the ARC drain, possibly
while an error is already propagating, so a check there could fire on the
stale flag and abandon a half-destroyed object. They need none: a release
inside a drain only queues work, because a nested drain returns at once
(`cycles.c:2661`), and the one re-raise happens when the outermost drain
ends (`cycles.c:2739-2744`), outside every destroy function. Thread capture
disposers keep their per-capture guard and first-error logic
(`src/compiler/python/ir/lowering/concurrency.py:394-467`;
`src/compiler/btrc/ir/lowering/Concurrency.btrc:63-131`) for the same
reason.

Stage 5 decides which guards survive (section 4). Raw IR therefore says, for
every call, where control goes if that call fails. It makes no claim about
whether the call can fail.

**`try { B } catch (string e) { C }`.**

```
IRBlock [
    B'                                      // B's outermost U_0 is IRGoto(L_catch)
    IRGoto(L_end)                           // if B' can fall through
    IRLabel(L_catch)
    IRExprStmt(IRCall("__btrc_error_caught"))
    IRBlock [ IRVarDecl("char*", e, __btrc_string_adopt(__btrc_strdup(__btrc_tls.error_msg)))
              C' ]                          // e is an owned slot of the catch scope
    IRLabel(L_end)
]
```

Guards and raises inside `C'` unwind to the handler that encloses the whole
`try` statement. They do not name `L_catch`, and they do not name the
sibling `finally`, which keeps the pinned behaviour of section 1.3.

**`try { B } finally { F }`.** The existing `__btrc_finally_error[1024]` and
`__btrc_finally_pending` locals stay (`exceptions.py:2421-2432`).

```
B'                                          // U_0 is IRGoto(L_fin_err)
IRGoto(L_fin)
IRLabel(L_fin_err)
IRAssign(pending_local, true)
IRExprStmt(__btrc_copy_error_message(finally_error, sizeof finally_error, __btrc_tls.error_msg))
IRExprStmt(IRCall("__btrc_error_caught"))
IRLabel(L_fin)
F'                                          // runs with the flag clear (I7)
IRIf(pending_local) [ IRExprStmt(__btrc_error_raise(finally_error)); IRGoto(<enclosing U_k>) ]
<return/break/continue dispatch, unchanged>
```

A throw inside `F'` unwinds to the enclosing handler directly, so it
replaces the parked error, as `ExceptionsThrowFromFinally.btrc` requires.

**`try`/`catch`/`finally`.** The catch form above, followed by `F'` and the
dispatch. Errors from `B'` go to the catch. Errors from `C'` leave the
statement without running `F'`.

**`return`, `break`, `continue` through `finally`.** `TryJumpFrame`, the
action variable, the return slot and the two exit labels are unchanged
(`exceptions.py:2040-2086`; `Statements.btrc:1513-1540`). What goes is
everything about try levels: `pop_try_frames` (`exceptions.py:2409-2419`),
`_emit_return_try_pop` (`ownership.py:2749`), `emitReturnTryPop` and
`emitTryPopDepth` (`Statements.btrc:943-968`), and both launder functions
(`ownership.py:2791`; `Statements.btrc:980-990`). The impossible-edge
`abort()` after a terminating try/catch (`exceptions.py:2286-2299`;
`Statements.btrc:1817-1822`) goes too, because there is no `setjmp`
conditional left for a C compiler to misjudge.

**Rethrow.** `throw e;` in a catch is an ordinary throw. Its operand is the
catch binding, a slot of the catch scope, released by that scope's pad.

**Destructors.** A `__del__` hook is lowered like any function. If its body
can leave the error pending, its frame exit returns with the flag set, and
the runtime's guard captures it (section 3). Behaviour is the same as today:
destruction completes, the first hook failure is re-raised at the release
site once the drain ends, and a failure during unwinding is dropped.

**`main`.** Its frame exit is `__btrc_error_unhandled()`. The pads of every
frame have run by then, innermost first, so the order "destructors, then
`Unhandled exception: <message>`, then exit status 1" is the order
`__btrc_throw` produces today (`trycatch.c:324-328`). No corpus golden
contains an uncaught throw, because the runner requires exit status 0
(`tests/harness/runner.py:351-354`). The contract is pinned by
`tests/unit/btrc/test_cleanup_reentrancy.py:128-132`: exit status 1, empty
stdout, and stderr `cleanup:3`, `cleanup:2`, `cleanup:1`,
`Unhandled exception: unhandled primary`. That test must pass unchanged.

**Threads.** The spawn wrapper returns to `__btrc_thread_wrapper`, whose
guard captures the message into the handle. `join` and the implicit free
call `__btrc_raise_captured`, which now sets the flag in the joining thread
and returns. Both helpers carry `error_effect = "raise"`, so the join site
is guarded.

### 2.6 Emitted C after

What the emitter prints for the program in section 1.5, hand-derived from
the rules above. Names are illustrative.

```c
int risky(int n) {
    Token* t = Token_new(n);
    if (n > 2) {
        __btrc_error_raise("too big");
        goto __btrc_unwind_1;
    }
    int __btrc_ret_3 = t->id;
    struct Token* __btrc_scope_released_2 = t;
    t = NULL;
    (void)(__btrc_arc_release_acyclic(__btrc_scope_released_2, /* descriptor */));
    return __btrc_ret_3;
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
        int __btrc_guard_value_2 = middle(1);
        if (__btrc_tls.error_pending) goto __btrc_catch_1;
        total = __btrc_guard_value_2;
        /* ... */
        goto __btrc_try_end_1;
    __btrc_catch_1:
        __btrc_error_caught();
        {
            char* e = __btrc_string_adopt(__btrc_strdup(__btrc_tls.error_msg));
            /* ... */
        }
    __btrc_try_end_1: ;
    }
    (void)(printf("%s\n", __btrc_string_or_empty("finally")));
    /* ... */
}
```

`Token_new` cannot leave the error pending, so the call in `risky` has no
check. A function that calls only clean functions is the C it would be in a
program with no `try` at all.

---

## 3. The C callback boundary

The rule in `docs/design/native-interop-ownership.md:508-530` (F1) already
says no btrc `longjmp` crosses a foreign frame. After this wave it holds by
construction, including for the raw callbacks that break it today.

| Entry from foreign code | Mechanism today | Rule after |
| --- | --- | --- |
| Per-call C callbacks, callback tables, stored contexts (`[native.bindings.callbacks.*]`, `failure = "abort"` is the only accepted value: `src/compiler/python/frontend/packages.py:2150-2151`) | `native_callback_boundary` (`exceptions.py:2367-2407`) at `functions.py:1733`, `1387`, `1458`, `5356`, `5591`; `Declarations.btrc:508`, `717`, `757`, `3274`, `3407` | The adapter's prologue tests the flag. If an error is already pending on this thread, that is the failure. Otherwise it runs the body, then tests the flag. On failure: `fputs("BTRC native callback failed: ")`, `fputs(__btrc_tls.error_msg)`, `abort()`. Same text, same termination. The callee's pads have run first, as its cleanups do today. |
| Objective-C blocks, delegates, target/action, subclass invokers, super-admission thunks | the same boundary at `functions.py:6987`, `7008`, `7144`, `8014`; `Declarations.btrc:4396`, `4409`, `4474`, `5020` | Same rule. The super-admission thunk keeps its deferred abort: on failure it copies `error_msg` into `entry->error`, sets `entry->failed`, calls `__btrc_error_caught()`, and lets the later `_failed` thunk abort (`functions.py:6995-7030`). |
| COM sinks | `functions.py:2357`, `2430`; `Declarations.btrc:1797`, `1840` | Same rule. A slot that returns `HRESULT` still aborts. No error crosses as a status. |
| JNI natives | `functions.py:4052`, `4698`, `4731`; `Declarations.btrc:2042`, `2420`, `2432` | `failure = "abort"` as above. `failure = "throw"` (the only kind that accepts it, `packages.py:3266-3267`) runs `context_leave`, formats `error_msg`, calls `__btrc_error_caught()`, pops the JNI frame and calls `btrcJavaThrow(env, "java/lang/RuntimeException", message)`, returning zero. Unchanged except for how the failure is detected. |
| Realtime audio callbacks | no boundary. The analyzers reject `try`, `throw` and unknown calls in a realtime body (`src/compiler/python/analyzer/realtime.py:412-413`; `src/compiler/btrc/analyzer/Realtime.btrc:477-478`, `629-630`), and the IR backstops reject any call that is not a module function or a safe external (`src/compiler/python/ir/verifier.py:830-858`; `src/compiler/btrc/ir/optimization/Realtime.btrc:111-130`) | No boundary and no check (I12). Stage 4 sets no guard inside a realtime function. Stage 5 fails the compile if a realtime function is may-throw or calls one. |
| Thread start | `__btrc_thread_wrapper` under `__btrc_arc_guard_hook` (`threads.c:20-57`) | The same runtime code with the new guard. The error is delivered at `join` or at the implicit free. |
| Foreign thread through `__btrc_native_thread_invoke` | guard, message discarded, returns `1` (`threads.c:210-228`) | Unchanged contract. |
| Destructor hooks and `Mutex` value callbacks, called by the runtime | `type->guard` (`cycles.c:2710`), `mutex.c:33-62` | The same code with the new guard. |
| Raw `CFunction`: a btrc function passed to `qsort`, stored in a C struct, registered as a CFRunLoop source or timer, or installed with `sigaction` | none. A throw `longjmp`s over the foreign frames, or exits if no btrc `try` is active | See below. |
| Program entry from a foreign host (Android `nativeMain` calls `main` at `src/stdlib/UI/Native/Android/AndroidShim.c:238`; iOS starts the program thread at `src/stdlib/UI/Native/IOS/UIKitShim.m:785`) | `main` has no wrapper; an uncaught throw exits | Unchanged: `main`'s frame exit is `__btrc_error_unhandled()`. |

**Raw callbacks.** A raw callback is the btrc function itself, with no
adapter, and the same pointer is also what btrc code calls through. The
rule:

1. The callback unwinds its own frames and returns the zero value to its
   foreign caller with the error pending.
2. The foreign code runs on. If it calls a btrc callback again before
   returning, that callback runs with the flag set and leaves at its first
   check. A raise inside it is dropped (I8).
3. The btrc frame that made the foreign call tests the flag when the call
   returns, because Stage 4 guards every foreign call that can call back
   (section 2.5), and Stage 5 keeps those guards whenever the program takes
   the address of a may-throw function (fact R in section 4.2).
4. If no btrc frame made the foreign call, the error stays pending on that
   thread. The next generated adapter entered on the thread aborts with it,
   the thread wrapper captures it at thread end, and `main` reports it as
   unhandled if the thread is the main thread.

For a comparator that throws under `qsort` inside a `try`, the catch still
runs. The difference from today is that `qsort` returns first. For
`MacOSRunLoop.btrc:67` and `:102`, the throw surfaces at the btrc call that
pumps the run loop, after Core Foundation has unwound itself.

Case 4 is the weak one: the error is not lost, but it is reported late. A
raw callback that foreign code invokes with no btrc caller beneath it should
be a generated binding, which gives it a `failure` policy. Open question Q5
covers making that a diagnostic.

A check that fires on a stale flag never leaks, because of I4 and I5: an
owned call result is assigned into its slot before the check, so the pad
releases it.

---

## 4. Effect analysis

### 4.1 Where it lives

Both compilers: Stage 5, package `ir/optimization/exceptions/`.

| | Python | Self-hosted |
| --- | --- | --- |
| Analysis | `src/compiler/python/ir/optimization/exceptions/effects.py`, class `ErrorEffectAnalysis` | `src/compiler/btrc/ir/optimization/exceptions/Effects.btrc`, class `ErrorEffectAnalysis` |
| Guard planning | `.../exceptions/guards.py`, class `ErrorGuardPlanner` | `.../exceptions/Guards.btrc`, class `ErrorGuardPlanner` |
| Invoked from | `IROptimizer.optimize`, after `_prune_program_reachability` (`src/compiler/python/ir/optimizer.py:128-160`, `539-591`) | `IROptimizer.optimize` and `optimizeModuleUnit`, in the slot `setjmpSafety` holds now (`Optimizer.btrc:84`, `138`), moved after `eliminateUnreachable` |

This ends the asymmetry of section 1.4. The Python compiler stops doing the
work in Stage 4 and in the application layer.

### 4.2 The stage tension, and its resolution

The plan puts the analysis in Stage 5 and the check emission in Stage 4.
An analysis cannot run before the IR it analyses exists, and a Stage 4 that
waited for it would no longer be one pass.

The resolution: **Stage 4 decides everything about the error path and
records it in the IR. Stage 5 decides only which guards are needed, and
normalizes the ones it keeps.**

- Stage 4 output is semantically complete. Every call names its unwind
  label. Every pad, handler and frame exit exists. `throw`, `try`, `catch`
  and `finally` are fully lowered. No Stage 5 pass needs ownership or scope
  knowledge.
- Stage 5 removes guards (a deletion, like dead-code elimination), rewrites
  each surviving guard into statement position (a normalization, like
  `normalizeUnusedParameters`), and prunes unreachable pads (dead code
  again). It installs nothing that Stage 4 did not describe. This is less
  than what Stage 5 already does when it installs cycle boundaries with a
  lowering-owned class (`CycleReturnBoundaryLowerer`, invoked from the
  optimizer).
- The emitter formats existing node kinds.

The alternative that keeps Stage 5 to pure deletion is for Stage 4 to place
every check itself and linearize around every call. That is correct, but it
restructures every loop whose condition calls a btrc function, in every
program, and Stage 5 cannot undo it. I10 would hold for checks and fail for
shape. Open question Q9 asks for sign-off on the reading chosen here.

### 4.3 Inputs, outputs, the fixed point

Input: the module's function definitions and declarations after
reachability pruning, the runtime catalog's `error_effect` column, and in
module-unit builds the solved facts for other units.

Definitions, all over reachable functions:

- An **error edge** is a raise jump (the `IRGoto` that follows an
  `__btrc_error_raise` statement) or a guard that is live.
- Pad labels form a forest: each pad segment ends in one `IRGoto` or in the
  frame-exit `IRReturn`. An edge **escapes** if its label reaches the
  function's `error_exit` in that forest.
- `mayThrow(f)`: some error edge of `f` escapes.
- `A`: functions whose address is taken (any `IRFunctionRef` that is not the
  callee of a direct call, including vtable and descriptor initializers).
- `R`: some function in `A` is may-throw.
- `H`: functions reachable from any destructor hook body, following direct
  calls, and following every function in `A` once an indirect call is
  reachable. `H` depends only on the call graph.
- `D`: some destructor hook is may-throw.

A guard is **live** by the kind of its callee:

| Callee | Live when |
| --- | --- |
| module function `g`, defined or declared | `mayThrow(g)` |
| indirect call | `R` |
| foreign function that can call back | `R` |
| helper with `error_effect = "raise"` | always |
| helper with `error_effect = "retain"` | the enclosing function is in `H` |
| helper with `error_effect = "release"` | `D` |

Start with every `mayThrow` false and iterate to the least fixed point.
Every rule is monotone, so the result is unique and independent of
iteration order (I11).

Why the retain rule is sound: an object is in the destroying state only
while the drain runs its hook and its destroy function
(`cycles.c:2701-2717`). On that thread, the only user code running in that
window is the hook and what it calls, which is `H`. Outside `H`, a retain
of a destroying object means another thread holds a pointer it does not
own. For that case the retain helpers exit with
`Unhandled exception: cannot retain destroying managed object` when
`__btrc_tls.arc_draining` is clear, which is what they do today in a
program without exceptions (`cycles.c:690-691`). Inside a drain they raise.
The fixtures that catch this error all trigger it from a hook
(`tests/unit/btrc/fixtures/LifecycleResurrectionRuntime.btrc:18-22`,
`MutexRetainFailureRuntime.btrc:33-56`).

Outputs:

1. `may_throw` on every function definition and declaration.
2. **Strip.** `unwind` and `result_type` are cleared on every guard that is
   not live.
3. **Place.** For each surviving guard, `ErrorGuardPlanner` rewrites the
   containing statement so the call is its last evaluation, and inserts the
   check after it:
   - If the call's value is used, declare `T __btrc_guard_value_N` with
     `T = result_type`, assign the call to it, check, and use the temporary
     in place of the call.
   - A comma sequence at any depth is flattened in order. Hoisting a prefix
     out of an operand of an unsequenced operator, an argument list or an
     assignment picks an order C already permits.
   - `a && b` and `a || b` with a guard in `b` become an `int` temporary and
     an `IRIf`. `c ? x : y` with a guard in an arm becomes a temporary of
     the ternary's `result_type` and an `IRIf`.
   - `while (c)` with a guard in `c` becomes `while (1)` with the linearized
     condition and a `break`. `do`/`while` and `for` with a guard in the
     condition or update do the same, with a label before the condition or
     update and the loop's own `continue` statements rewritten to jump to
     it.
   - `IRStmtExpr` declarations become ordinary declarations before the
     statement, which is where the emitter puts them today
     (`src/compiler/python/backend/c_emitter.py:828-836`;
     `src/compiler/btrc/ir/Emitter.btrc:1337`).
4. **Prune.** A pad segment no surviving edge reaches is deleted, with its
   skip `IRGoto` and end label when the whole region is dead, and with the
   frame exit when nothing reaches it.
5. **Verify.** `ErrorGuardPlanner.verify` fails the compile with an internal
   error unless: every remaining `unwind` is followed by its check; no check
   exists without a preceding guarded call; every `IRGoto` to a pad label
   has a live source; no realtime function has a raise or a guard; every
   ternary that needed a `result_type` had one.

Rule 2 and rule 4 together are I10. A function all of whose guards are
stripped has no check (rule 2), no temporary (temporaries are created only
in rule 3), and no pad (rule 4), so it is the function Stage 4 would have
emitted had it known the answer.

### 4.4 Indirect calls

`CFunction` carries no effect, and the IR does not mark a callee as foreign
(`IRCall` has `callee`, `args`, `helper_ref`, `realtime_provenance`,
`never_returns`: `nodes.py:202-210`). So every indirect call shares one
program-wide answer, `R`. A call tagged
`realtime_provenance = "typed-realtime-function"` is never guarded.

Interface dispatch is an indirect call inside a generated dispatch function.
The implementations are in `A` through the vtable initializers, so `R`
covers them. A per-interface-method fact would be tighter. It is left out of
this wave (Q6).

### 4.5 Reachability and module units

The analysis runs after the reachability prune so that an unreachable
throwing function in an imported module does not set `R` or `D`. Stripping
and pruning drop references to release helpers and destroy functions, so
the existing runtime-support prune and helper rematerialization run after
it (`optimizer.py:128-160` steps 4-5; `Optimizer.btrc:292-298`).

Module units keep the protocol the setjmp effects use now, with a smaller
payload.

- **What is recorded.** `ModuleUnitRecord`
  (`modules.py:158-191`; `ModuleUnits.btrc:206-237`) replaces `has_setjmp`,
  `effects_solved`, and the `FunctionEffect` lists in `@exported-effects`
  and `@consulted-effects` with: one may-throw bit per exported function;
  the unit's contribution to `R` and to `D`; the may-throw bits it consulted;
  and the values of `R`, `D` and `H ∩ unit` it was finished with. The header
  moves from `btrc-module-unit-record\t6` to `\t7` (`modules.py:239,297`;
  `ModuleUnits.btrc:279,364`) and the key from `btrc-module-unit-v8` to `v9`
  (`modules.py:1126-1131`; `ModuleUnits.btrc:1022-1027`).
- **The solve.** `_solve_setjmp` and `_setjmp_levels`
  (`modules.py:1637-1786`) and `solveSetjmp` and `setjmpLevels`
  (`ModuleUnits.btrc:1605-1830`) become the error-effect solve. Bits only
  grow, so iterating units against each other's exports reaches the same
  least fixed point as a whole-program run, which is the argument the
  current docstring makes (`modules.py:1694-1705`). `H` flows from callers
  to callees, so the owner computes it over the cross-unit call graph the
  records already carry (`@graph-edges`) and sends each unit its share with
  the `finish` request. The worker request kind `setjmp` becomes `effects`.
- **Reuse.** A cached unit is reused only if its consulted bits and its
  recorded `R`, `D` and `H ∩ unit` equal the current solve, the same
  after-solve comparison that exists today (`modules.py:1372-1380`;
  `ModuleUnits.btrc:2177-2188`). This matters because the language interface
  elides bodies (`modules.py:708-715`): an edit that makes a callee throw
  does not change its callers' keys, and only the consulted-facts check
  relowers them.
- **Program facts.** The syntactic `trycatch` section
  (`modules.py:1150`, `1219`; `ModuleUnits.btrc:1213`, `1240`) is deleted.
  Stage 4 no longer depends on whether the program mentions `try`.
- **Stage B.** `docs/design/stage-b-reuse-keys.md:422-426` lists the setjmp
  effect among per-function summaries. It becomes `summary.may-throw`.

Archives (`--build-stdlib`, `--build-package`; Python only) are compiled
without their consumers, so they use the open-world assumption: `R` and `D`
true, `H` everything, an undefined external callee may throw. The archive's
code is then guarded for any consumer. The consumer still lowers the full
source (`src/compiler/python/application/pipeline.py:1167-1211`) and uses
its own closed-world facts for its own code, which is sound because those
facts describe what the linked program can do. The manifests record the
exported may-throw bits for a future consumer that has no bodies, and their
schemas move: `StdlibArchiveManifest.SCHEMA` 6 to 7
(`src/compiler/python/artifacts/stdlib.py:87`),
`PackageArchiveManifest.SCHEMA` 1 to 2
(`src/compiler/python/artifacts/package_archive.py:92`).

---

## 5. What is deleted

### 5.1 Compiler

| Deleted | Replacement |
| --- | --- |
| `src/compiler/btrc/ir/optimization/setjmp/Analysis.btrc` (`SetjmpEffectAnalysis`, `SetjmpPointerFlow`, `SetjmpFunctionEffect`, `SetjmpCallEffects`) | `ir/optimization/exceptions/Effects.btrc` |
| `src/compiler/btrc/ir/optimization/setjmp/Safety.btrc` (`SetjmpSafetyPlanner`) | `ir/optimization/exceptions/Guards.btrc` |
| `src/compiler/btrc/ir/optimization/Cleanup.btrc` (`CleanupSlotValidator`) | `ErrorGuardPlanner.verify` |
| In `exceptions.py`: `PointerFlow`, `_QualifierSafety`, `SetjmpUnitSolver`, `FunctionEffect`, `FunctionEffectCatalog`, `ParameterEffect`, `apply_setjmp_volatility`, `solve_program_setjmp_effects` (already unused), `_require_setjmp`, `setjmp_success_condition`, `pop_try_frames`. That is the classes at `:145-1338`, the setjmp methods of `ExceptionLowerer` at `:1728-1882`, and `:2476-2550` | `ExceptionLowerer` keeps the try plan, throw, finally state and the callback boundary |
| `CleanupSlotRegistry` and the take adapters (`ownership.py:150-190`), `cleanup_registration`, `register_cleanup_slot`, `register_named_cleanup`, `register_direct_cleanup`, `reissue_cleanup`, `protect_temporary` (`:1289-1380`), `_emit_return_try_pop`, `_emit_return_cleanup_discard`, `_maybe_launder_return` (`:2749-2791`) | the scope slot list and pads of section 2.4 |
| Self-hosted counterparts: `Statements.btrc:239-260`, `929-990`, the try-level code in `lowerTryCatchInner`, `Lifetime.btrc:213-214`, the registration calls in `ownership/CycleBoundaries.btrc:578-674`, the `__btrc_discard_cleanups_to` scan at `ControlFlow.btrc:21` | same |
| Cleanup-slot checks in `src/compiler/python/ir/verifier.py:760-780`, `862-870` | `ErrorGuardPlanner.verify` |
| `uses_trycatch`, `program_uses_trycatch`, `_value_uses_trycatch` (`translation_unit.py:756-800`), `session.uses_trycatch` (`session.py:46`), `Context.exceptionsAreEnabled` (`Context.btrc:471`) | solved facts |
| The setjmp plumbing in `modules.py` and `ModuleUnits.btrc` | section 4.5 |
| Bench phase names `setjmp-analysis` and `o-setjmp` (`Pipeline.btrc:346`, `Optimizer.btrc:85`), and the `setjmp` request kind | `error-effects`, `o-errors`, `effects` |

File counts. Self-hosted: minus three, plus two, so 96 files. Python: plus
the `ir/optimization/exceptions/` package. Both inventories in
`docs/design/compiler-structure.md` (`:204`, `:379-383`) and the tests that
read them change in the same commit as the files.

### 5.2 Runtime, manifest, ABI

- `src/runtime/core/trycatch.c`, replaced by `errors.c`.
- Manifest rows (`manifest.toml:807-1012`): `__btrc_try_level`,
  `__btrc_trycatch_globals`, `__btrc_try_capacity`, `__btrc_launder_state`,
  `__btrc_launder`, `__btrc_push_try`, `__btrc_cleanup_types`,
  `__btrc_cleanup_capacity`, `__btrc_register_cleanup_kind`,
  `__btrc_register_cleanup`, `__btrc_register_direct_cleanup`,
  `__btrc_run_cleanup_guarded`, `__btrc_run_cleanups`,
  `__btrc_discard_cleanups`, `__btrc_cleanup_mark`,
  `__btrc_discard_cleanups_to`, `__btrc_throw`, `__btrc_try_state_cleanup`.
  Eighteen of the 23. Kept and rewritten: `__btrc_tls_state`,
  `__btrc_copy_error_message`, `__btrc_arc_guard_hook`,
  `__btrc_raise_captured`, `__btrc_flush_cycles_guarded`. Added:
  `__btrc_error_raise`, `__btrc_error_caught`, `__btrc_error_unhandled`.
- The `[[header_features]]` row mapping `setjmp.h` to `BTRC_RT_NEEDS_SETJMP`
  (`manifest.toml:107-109`), `setjmp` and `longjmp` in the `[freestanding]`
  call list (`:20`, `:32`), `#include <setjmp.h>` at
  `src/runtime/core/btrc_rt.h:46`, the `BTRC_RT_SETJMP_HEADER` block at
  `btrc_rt.h:131-139`, and the Darwin `_setjmp` mapping at
  `trycatch.c:40-49`. A freestanding build no longer needs a setjmp shim.
- Archive helper groups `try_stack` and `cleanup_stack` and their API roots
  (`pipeline.py:112-123`, `152-157`). One group `error_state` replaces them.
- Hosted ABI: the `setjmp`, `longjmp` and `jmp_buf` rows in
  `src/language/hosted_abi.toml` stay, because user C-compatible code may
  call them. The `arithmetic_types` classification is consumed only by
  `exceptions.py` and `setjmp/Safety.btrc`; delete it if the implementation
  confirms no other reader.
- Likely dead afterwards, to confirm by reachability: `__btrc_string_release_cleanup`
  (`manifest.toml:269`), and the destroyed-set helpers
  `__btrc_destroyed_tracking_begin`, `_end` and `__btrc_is_destroyed`, whose
  only reader is `__btrc_run_cleanups` (`trycatch.c:283-294`). See Q2.

### 5.3 Tests that only tested the retired machinery

| Deleted | Why | Coverage that replaces it |
| --- | --- | --- |
| `tests/unit/python/test_setjmp_call_effect_adversarial.py` (15), `test_setjmp_continuation_contracts.py` (11), `test_setjmp_goto_flow.py` (10), `test_setjmp_pointer_depth.py` (10) | pointer provenance, volatile inference, alias rejection | none needed: no storage is indeterminate after a branch. The programs these tests rejected now compile, and the gate adds them as positive cases (6.3 E5). |
| `tests/unit/btrc/test_setjmp_call_effect_adversarial.py` (8), `test_setjmp_call_write_effects.py` (9), `test_setjmp_continuation_contract.py` (7), `test_setjmp_qualifier_state_contract.py` (5), `fixtures/SetjmpFlowRootsDriver.btrc` | same, self-hosted | same |
| `tests/unit/python/test_setjmp_cleanup_ir_contracts.py` (7) | hoist order relative to `setjmp`, `IRCleanupSlot` validation | `test_error_guard_placement.py` (new, both compilers): placement order, comma flattening, loop conditions |
| `tests/unit/python/test_exception_codegen_contracts.py` (24) | volatile shapes and registration order | new `test_error_return_codegen_contracts.py`: pad order, zero return, catch binding ownership, no `volatile` on slots. It is named in `.github/ci/tiers.toml:60` and `tests/unit/python/test_qualification_bundle.py:417`, and it exports helpers that `tests/unit/btrc/test_setjmp_continuation_contract.py:280` imports. All three change together. |
| `tests/unit/python/test_exception_cleanup_strict_c11.py` (7) | longjmp survival at `-O2`/`-O3` | gate E1-E4 at `-O2` under gcc and clang |
| `tests/unit/python/test_cleanup_runtime_reentrancy.py`, `test_trycatch_cleanup_address_reuse.py` and its C fixture | hand-written C over `__btrc_run_cleanups` | the behaviour half moves to a btrc fixture run through both compilers (6.3 A3). See Q2 for the address-reuse case. |
| `tests/unit/python/test_exception_feature_scan.py` (3), `test_generator_trycatch_whitebox.py` (9), `test_codegen_trycatch_detect.py` (1), `TestSetjmpInclude` in `test_s0_analyzer.py:179` | the `uses_trycatch` scan and the `setjmp.h` include | `test_error_effect_analysis.py` (new): the fixed point on hand-built IR, both compilers |

Tests that keep their behaviour and lose a text pin are listed in 6.2.

---

## 6. Frozen boundaries, pins, goldens, gates

### 6.1 Boundary manifest

`tests/fixtures/compiler_boundaries/manifest.toml` holds 348 records
(AGENTS.md says 319; it is stale). A deliberate change is captured with
`python3 -m src.compiler.codegen.main boundary-capture`, the candidate bytes
are copied into `artifacts/accepted/`, and the record gains `accepted_path`,
`accepted_sha256`, `reason` and `regressions`
(`src/compiler/codegen/verification.py:150-175`, `560-600`). The runtime
universe check (`verification.py:724`) keeps a record for a helper that no
longer exists; its accepted artifact is JSON `null`, as for
`__btrc_div_int`, and a removed asset's is an empty file, as for
`asset.collections_c`.

Records to re-accept, each with the reason "exceptions lower to explicit
error returns" and the gate tests of 6.3 as `regressions`:

| Record | Change |
| --- | --- |
| `runtime-catalog.shared.runtime-source.asset.trycatch_c` (manifest line 1510) | accepted artifact becomes empty; add `asset.errors_c` to the capability channel list (`manifest.toml:188`) and to the hard-coded asset lists (`verification.py:790`, `:1288`, `:1390`) |
| `asset.threads_c` (1496), `asset.mutex_c` (1454), `asset.cycles_c`, `asset.btrc_rt_h` (1388) | new text: returning raise sites, no `setjmp.h` |
| `metadata.0000` (1524) | `calls` and `header_features` lose `setjmp`, `longjmp`, `setjmp.h` |
| The 18 deleted helper rows: 0068, 0069, 0070, 0084, 0085, 0118, 0119, 0156, 0158, 0159, 0160, 0167, 0168, 0209, 0214, 0215, 0216, 0217 | accepted `null` |
| The 5 kept rows: 0030, 0076, 0099, 0157, 0232 | new category, dependencies and source digest |
| The threads and mutex rows that depend on them: 0138, 0139, 0142, 0143, 0144, 0146, 0202, 0204, 0205, 0206, 0231 | new dependencies |
| `order.python` (4722), `order.btrc` (4736) | new helper order |
| `surface` and `managed` raw-IR and optimized-IR artifacts (625, 653, 794, 823) | the IR dump loses `cleanup_slot` and gains the fields of 2.3 |
| three new helper rows | new records with a baseline only |

The schema of every runtime-metadata row changes when `error_effect` is
added, so all 270 metadata records are re-captured in that commit, not only
the ones above.

### 6.2 Pins and goldens

- `tests/fixtures/c_output_parity/identical.txt`: 783 programs must emit
  byte-identical C from both compilers
  (`tests/unit/btrc/test_c_output_parity.py`). Every program in a
  program with managed locals and any `try` changes text in both. The list
  itself should not shrink. Regenerate it with
  `python3 -m tests.harness.c_output_parity survey --btrcc <btrcc> --write-manifest`
  and treat any program that drops off as a parity defect.
- Corpus goldens (`expected/*.stdout`): none should change. An exception
  program whose stdout changes is a behaviour regression.
- `tests/fixtures/benchmarks/baseline.json`: `RunExceptions` metrics and the
  phase keys `setjmp-analysis_ms`, `o-setjmp_ms`. Regenerate with
  `make bench-baseline`.
- `tests/fixtures/benchmarks/timing/btrcc-forked.stderr`,
  `btrcpy-forked.stderr`, and the parsers at
  `tests/benchmarks/perf.py:161,254,1290`: the `setjmp` request kind and
  counters are renamed. `test_budget_bench.py:203` and `test_perf_tool.py`
  follow.
- Unit tests that pin emitted text and keep their behaviour:
  `test_module_units.py` (imports at `:36,39`, `has_setjmp`, request kinds at
  `:1222`), `test_runtime_helper_registry.py:285-386`,
  `test_runtime_helpers_c11.py:19-40`, `test_stdlib_archive.py:347,358`,
  `test_stdlib_archive_shared_state.py` and its fixture,
  `test_destroyed_helper_split.py`, `test_thread_lowering.py`,
  `test_runtime_dependencies.py:160-285`, `test_cli_flags.py:61-69,307-328`,
  `test_cycle_boundaries.py`, `test_lowering_architecture.py`,
  `test_optimizer.py:87,112`, `test_optimizer_declarations.py:317-332`,
  `test_ir_jumps.py:88-114`, `test_jni_adapter_verifier.py` and
  `fixtures/JniAdapterVerifier.btrc`, `test_module_record_interchange.py`
  and `fixtures/ModuleRecordDriver.btrc`, `test_throw_operand_ownership.py`,
  `test_hosted_abi_contract.py:1141`, `test_boundary_manifest.py:534`; on
  the self-hosted side `test_compiler_structure_contract.py:98-99,221-223,1086-1229`,
  `test_jump_dispatch_coverage.py:176-192`, `test_ir_payload_semantics.py`,
  `test_helper_mirrors.py:305-307`, `test_structured_ir_contract.py:337-344`,
  `test_gpu_boundary.py`, `test_jump_ir.py:38`,
  `test_cleanup_reentrancy.py:67-69`,
  `test_exception_cross_function_cleanup.py:22-25`,
  `test_exception_feature_cleanup.py:66`,
  `test_polymorphic_exception_cleanup.py:22-30`.
- Drivers that construct the planner and stop compiling when it is removed:
  `tests/unit/btrc/fixtures/JumpValidationDriver.btrc:15-16,120`,
  `fixtures/ModuleRecordDriver.btrc`,
  `tests/native/objective_c/ObjectiveCEmitter.btrc:12-13,52`.
- Hand-written C fixtures that call the old helpers:
  `tests/unit/python/fixtures/thread_archive_cross_tu_program.c:8-23` and
  `thread_archive_cross_tu_archive.c:12,23`.
- Several tests assert `volatile` on managed slots with no `try` nearby
  (`test_delete_take_clear.py:123,127`, `test_assignment_lifetime_contract.py:653`,
  `test_managed_compound_update_c11.py:469,487`,
  `test_lvalue_update_contract.py:316`, `test_opaque_call_result_contract.py:148`).
  They follow the slot change.

### 6.3 Gate tests

Each runs through both compilers and builds with gcc and clang at `-O0` and
`-O2`, strict C11, warnings as errors. The stress cases also run under
AddressSanitizer and UndefinedBehaviorSanitizer where the host has them.

Exceptions:
- **E1** the 35 `tests/corpus/control_flow` exception programs, the 10 in
  `memory`, 5 in `functions`, 3 in `threads`, and `GenericMethodExceptions`,
  with unchanged goldens.
- **E2** nested stress: `try`/`catch`/`finally` to depth 8 in every
  combination of {throws, returns, breaks, continues, falls through} for
  each of the try, catch and finally bodies, generated from one template so
  both compilers get the same source. The oracle is a log vector compared
  to a table computed from the pinned semantics of section 1.3.
- **E3** uncaught: `test_cleanup_reentrancy.py` unchanged, plus uncaught
  throws from a constructor, a lambda, a generic method and a `finally`.
- **E4** message edge cases: empty, 1023, 1024 and 4096 bytes
  (`ExceptionsLongMessageTruncation`), a throw whose operand is the catch
  binding, a throw of a string that the pad then releases.
- **E5** every program the deleted adversarial tests rejected, now expected
  to compile and to keep aggregate and pointer values across a caught
  throw.

ARC unwinding:
- **A1** leak and double-free freedom: every `memory` exception program and
  the `*Throw*`, `*Exception*` and `*Cleanup*` fixtures under
  `tests/unit/btrc/fixtures` with allocation-count checkpoints and the
  sanitizers.
- **A2** a throw at each position of an expression with four owned
  temporaries, generated, asserting each temporary is released exactly once.
- **A3** destructor behaviour: hook throws during normal release, during
  unwinding, twice in one drain, from a cycle, and through a `Mutex`
  callback (`test_collection_throwing_teardown.py`,
  `test_mutex_exception_ownership_contract.py`,
  `test_polymorphic_exception_cleanup.py`, the two lifecycle fixtures).
- **A4** constructor throws with partially initialized fields
  (`test_constructor_throw_ownership.py`).

C callback boundary:
- **B1** `tests/unit/python/test_native_callbacks.py:346-372` and
  `test_native_callback_tables.py:160-168` unchanged: same stderr, abort.
- **B2** a `qsort` comparator that throws on the third call, inside a `try`:
  the catch runs, the array is a permutation of its input, sanitizers clean.
- **B3** a raw callback stored in a C struct and invoked from a C harness
  with no btrc caller: the next adapter entry aborts with the message.
- **B4** a thread whose entry throws, joined and unjoined; a throw through
  `__btrc_native_thread_invoke` (`tests/corpus/threads/NativeThreadInvoke.btrc`).
- **B5** the Java `failure = "throw"` thunk test and the super-admission
  tests, unchanged.
- **B6** `nm` on a linked exception program shows no `setjmp`, `_setjmp` or
  `longjmp` symbol.

Analysis:
- **Z1** zero checks: for each corpus program with no `try`, no `throw`, no
  `__del__` and no function address taken, the emitted C contains no
  `error_pending` and no `__btrc_unwind_` label.
- **Z2** differential: an internal switch that keeps every Stage 4 guard
  (no stripping) must produce the same stdout and exit status as the
  default, for E1-E4 and A1-A4.
- **Z3** module units: an edit that makes a callee throw relowers its
  callers and matches a clean build
  (`test_an_effect_changing_edit_matches_a_clean_build`,
  `test_module_units.py:1992`, retargeted).
- **Z4** the fixed point is order independent: the analysis over a shuffled
  function list returns the same bits.

Then the full matrix once: `make test`, `make test-c11`, `make bootstrap`,
lint, format, generated-source, extension and hygiene gates.

---

## 7. Implementation order

Each step is one commit, touches both trees, and can be checked with the
narrow tests named. Steps 1-7 leave the default lowering unchanged, so the
C-output parity pin holds without regeneration until step 8. A temporary
internal switch selects the new lowering in both compilers from step 4. It
is removed in step 9.

0. **Slot audit (no code).** List every registration site in both compilers
   (`ownership.py:1289-1380`, `calls.py:305-391`, `Lifetime.btrc:213-214`,
   `ownership/Calls.btrc`, `CycleBoundaries.btrc:578-674`, the constructor
   wrapper, the finally return slot at `Statements.btrc:1695-1745`) and
   record for each whether the slot holds a counted reference. Outcome
   decides Q2.
1. **Runtime, additive.** Add `error_pending` to the record and the three
   new helpers beside the old ones. Add returns after every
   `__btrc_arc_raise_unlocked` and `__btrc_raise_captured` call (dead code
   while `raise` is `__btrc_throw`). Add `error_effect` to the manifest
   schema and regenerate. Files: `src/runtime/core/errors.c` (new),
   `trycatch.c`, `cycles.c`, `threads.c`, `mutex.c`, `manifest.toml`,
   `src/compiler/codegen/runtime.py`, `manifest_fields.py`,
   `src/compiler/python/runtime/generated.py`,
   `src/compiler/btrc/generated/runtime/Catalog.btrc`,
   `ir/runtime/Catalog.btrc`, `src/compiler/python/runtime/catalog.py`.
   Check: `test_runtime_helpers_c11.py`, generated-source check.
2. **IR model.** Add the fields of 2.3 with defaults, and render them in the
   canonical dumps. Files: `nodes.py`, `Model.btrc`, both canonical
   renderers, `verifier.py`. Check: `test_ir_payload_semantics.py`.
3. **Stage 5 package.** `ErrorEffectAnalysis` and `ErrorGuardPlanner` in
   both compilers, wired into the optimizer after reachability, inert while
   no call has `unwind`. Unit tests build IR by hand. Files:
   `ir/optimization/exceptions/{effects,guards}.py`, `optimizer.py`,
   `ir/optimization/exceptions/{Effects,Guards}.btrc`, `Optimizer.btrc`,
   `Stage.btrc`, `Pipeline.btrc`, both structure inventories. Check:
   `test_error_effect_analysis.py`, `test_error_guard_placement.py`.
4. **Stage 4: scopes, pads, throw, frame exit, `main`.** Under the switch.
   No `try` yet: a throw always reaches the frame exit. Files:
   `exceptions.py`, `ownership.py`, `calls.py`, `statements.py`,
   `control_flow.py`, `functions.py`, `classes.py`;
   `Statements.btrc`, `ownership/Lifetime.btrc`, `ownership/Calls.btrc`,
   `ownership/CycleBoundaries.btrc`, `ownership/ManagedTypes.btrc`,
   `Calls.btrc`, `Expressions.btrc`, `Functions.btrc`, `Context.btrc`.
   Check: E3, A2, A4 under the switch, and a C diff of ten corpus programs
   between the compilers.
5. **Stage 4: `try`, `catch`, `finally`.** Files: `exceptions.py`,
   `statements.py`; `Statements.btrc`, `ControlFlow.btrc`. Check: E1, E2,
   E4 under the switch.
6. **Runtime boundaries.** Guard hook, threads, mutex, native thread
   invoke, descriptors' `raise`. Files: `errors.c`, `threads.c`, `mutex.c`,
   `cycles.c` (the `arc_draining` rule), `concurrency.py`,
   `ownership.py:2414-2457`; `Concurrency.btrc`, `Callables.btrc`,
   `ManagedTypes.btrc`. Check: A3, B4.
7. **Generated adapters and the thread token.** Files: `functions.py`,
   `exceptions.py` (`native_callback_boundary`); `Declarations.btrc`. Check:
   B1, B2, B3, B5, `test_native_callbacks.py`.
8. **Module units and archives, then flip the default.** Record version 7,
   key v9, the `effects` request, open-world archive facts, schema bumps.
   Regenerate the parity list and the bench baseline. Files: `modules.py`,
   `pipeline.py`, `artifacts/stdlib.py`, `artifacts/package_archive.py`,
   `artifacts/cache.py`; `ModuleUnits.btrc`, `Pipeline.btrc`,
   `cli/Driver.btrc`; `tests/benchmarks/perf.py`. Check: Z1-Z4,
   `test_module_units.py`, `test_c_output_parity.py` on the exception
   subset.
9. **Delete.** Everything in section 5, the switch, the retired tests. Add
   the replacement tests. Files: as listed in 5.1-5.3, plus `btrc_rt.h`,
   `hosted_abi.toml` if `arithmetic_types` goes, `.github/ci/tiers.toml`,
   `test_qualification_bundle.py`.
10. **Boundaries and documents.** Re-capture per 6.1. Update `AGENTS.md`
    (Stage 5 description, package list, runtime asset list, record count),
    `docs/design/compiler-structure.md`, `separate-compilation.md:687-693`,
    `artifact-publication.md:159-166`, `stage-b-reuse-keys.md:422-426`,
    `arc-runtime.md:92-94`, `native-interop-ownership.md:508-530`,
    `compile-performance.md`, `src/language/package-manifest.md`.
11. **Gate.** The full matrix once, then `make bootstrap`.

Measure at step 8, before the flip: the values of `R` and `D` for the
self-hosted compiler and for BTRSmith, the count of surviving checks, and
instructions retired on `RunExceptions` and on a compile of the compiler,
following `docs/design/compile-performance.md`.

---

## 8. Open questions

**Q1. Read the flag through the record, or cache its address in a local?**
Recommend the record field, as generated code reads `try_top` today. Cache
the address only if the step 8 measurement shows repeated lookups.

**Q2. Does any cleanup slot hold an uncounted reference?**
`__btrc_run_cleanups` takes every slot before releasing any and skips
objects already destroyed (`trycatch.c:276-296`), and
`test_trycatch_cleanup_address_reuse.py` pins that. Static pads release
slot by slot, as normal scope exit already does, which is only right if I5
holds everywhere. Recommend: run the step 0 audit; fix any uncounted slot
to hold a counted reference; then delete the destroyed-set helpers. If a
slot class cannot be fixed, the fallback is a pad that takes its slots into
an automatic array and hands it to one runtime function with today's
release loop. That keeps a frame-local batch and no thread-local stack.

**Q3. Should a throwing `__del__` stay observable at implicit releases?**
Keeping it means that once any hook can throw (`D`), every release in the
program is checked. Recommend keeping it this wave, because tests pin it,
and recording `D` in the step 8 measurement. If `D` is true for the
compiler itself, a later wave should decide whether hooks must contain
their own errors.

**Q4. ARC misuse in a program with no `try` or `throw`.** Today it exits at
once (`cycles.c:690-691`). After the wave it unwinds, running destructors,
then exits with the same message and status. Recommend accepting the
difference.

**Q5. Raw callbacks with no btrc caller.** Section 3 delivers the error
late. The alternative is a generated entry thunk for every address-taken
may-throw function plus a per-thread count of btrc frames waiting on a
foreign call, which makes the case terminal at once and costs two
thread-local writes on every indirect call. Recommend shipping the rule in
section 3, and adding an analyzer warning when a may-throw function is
assigned directly to a native struct field or passed to a foreign
registration function, pointing at a generated binding.

**Q6. Precision of indirect calls.** One program-wide `R` means one
address-taken throwing function guards every indirect call and every
interface call. Recommend shipping `R`, measuring, and adding a
per-interface-method fact only if the measurement justifies it. Both
compilers must add it together.

**Q7. Exception values.** Strings in a 1024-byte buffer, truncated.
Recommend no change in this wave. The slot ABI does not prevent an object
payload later.

**Q8. A throw in `catch` skips the sibling `finally`.** Pinned by the
corpus. Recommend preserving it, and raising the language question
separately.

**Q9. Is statement placement of guards allowed in Stage 5?** Section 4.2
argues it is a normalization of semantics Stage 4 already fixed. If the
answer is no, Stage 4 places every check itself and Stage 5 only deletes;
the cost is restructured loops and extra temporaries in functions that
never throw. Recommend the split in 4.2 and an explicit sentence for it in
the AGENTS.md Stage 5 description.

**Q10. Migration switch or flag day?** Recommend the temporary switch of
section 7. It lets each step be checked against the unchanged default and
is deleted in step 9.

**Q11. Catch type annotation.** The self-hosted lowerer records the
annotated type for the binding (`Statements.btrc:1625-1627`) and the Python
lowerer always uses `string` (`exceptions.py:2313`). The C is the same.
Recommend leaving it, and noting it in `compiler-parity.md`.

**Q12. The `arithmetic_types` table and the freestanding setjmp shim.**
Both look dead after the wave. Recommend deleting them in step 9 once a
grep confirms no other reader.
