/-
  CoreBtrc.lean: Lean 4 formalization of core BTRC static guarantees.

  Proves three load-bearing compiler theorems without `sorry` or custom axioms:
    1. Error-return `may-throw` Horn fixed-point and Stage 5 guard-elision soundness
       (`cannot_throw_preserves_clean`, `guard_elision_sound`).
    2. `@realtime` / `@ui` / `@blocking` effect lattice monotonicity and soundness
       (`effect_join_monotone`, `realtime_implies_ui_nonblocking`,
        `realtime_call_sound`, `ui_call_sound`).
    3. `@must_close` linear ownership preservation (`must_close_no_leak`).

  Spec tables (`BlockingCategory`, `RuntimeRealtimeEffect`, `IntrinsicRealtimeEffect`,
  `coreErrorRuntimeHelpers`) are cross-checked against `src/language/grammar.ebnf`,
  `src/language/intrinsic_effects.toml`, and `src/runtime/core/manifest.toml` by
  `proofs/lean/check_spec_sync.py`.
-/

namespace CoreBtrc

/- ============================================================================
   Section 0: Spec Mirror Definitions (cross-checked by check_spec_sync.py)
   ============================================================================ -/

/-- The five `@blocking(...)` categories defined in `src/language/grammar.ebnf`. -/
inductive BlockingCategory where
  | blocking_io
  | gpu_wait
  | thread_wait
  | heavy_compute
  | process_spawn
  deriving DecidableEq, Repr

/-- The four `realtime_effect` values used in `src/runtime/core/manifest.toml`. -/
inductive RuntimeRealtimeEffect where
  | safe
  | allocation
  | blocking
  | io
  deriving DecidableEq, Repr

/-- The two `realtime_effect` values used in `src/language/intrinsic_effects.toml`. -/
inductive IntrinsicRealtimeEffect where
  | safe
  | unknown
  deriving DecidableEq, Repr

/-- Core error-return runtime helpers referenced by Stage 4/5 lowering and pruning. -/
def coreErrorRuntimeHelpers : List String :=
  [ "__btrc_error_raise"
  , "__btrc_error_caught"
  , "__btrc_error_unhandled"
  , "__btrc_error_guard"
  , "__btrc_error_reraise"
  ]

/- ============================================================================
   Section 1: Error-Return `may-throw` Fixed-Point & Guard-Elision Soundness
   ============================================================================ -/

abbrev FnId := Nat

/-- Core error-control statements modeling Stage 4 IR before/after guard pruning.
    `guardedCall f` checks TLS `error_pending` after calling `f`;
    `unguardedCall f` omits that check (Stage 5 guard elision). -/
inductive ErrStmt where
  | skip
  | raise
  | seq (a b : ErrStmt)
  | branch (cond : Bool) (t f : ErrStmt)
  | tryCatch (body handler : ErrStmt)
  | guardedCall (callee : FnId)
  | unguardedCall (callee : FnId)
  deriving DecidableEq, Repr

/-- Execution outcome of an error-return computation. -/
inductive Outcome where
  | ok
  | err
  deriving DecidableEq, Repr

abbrev ErrProg := FnId -> ErrStmt

/-- Fuel-indexed big-step semantics modeling TLS `error_pending` propagation. -/
def evalStmt (prog : ErrProg) : Nat -> ErrStmt -> Outcome -> Outcome
  | 0, _, st => st
  | _ + 1, _, .err => .err
  | n + 1, .skip, .ok => .ok
  | n + 1, .raise, .ok => .err
  | n + 1, .seq a b, .ok =>
      evalStmt prog n b (evalStmt prog n a .ok)
  | n + 1, .branch cond t f, .ok =>
      if cond then evalStmt prog n t .ok else evalStmt prog n f .ok
  | n + 1, .tryCatch body handler, .ok =>
      match evalStmt prog n body .ok with
      | .ok => .ok
      | .err => evalStmt prog n handler .ok
  | n + 1, .guardedCall callee, .ok =>
      -- Checks error_pending after callee returns and propagates `.err`.
      evalStmt prog n (prog callee) .ok
  | n + 1, .unguardedCall callee, .ok =>
      -- Guard elided: ignores error_pending and continues as `.ok` when clean.
      match evalStmt prog n (prog callee) .ok with
      | .ok => .ok
      | .err => .ok

/-- Syntactic Horn-clause condition: `stmtCanThrow mayThrow s` holds whenever `s`
    has a direct throw or an uncaught call to a function `g` with `mayThrow g = true`. -/
def stmtCanThrow (mayThrow : FnId -> Bool) : ErrStmt -> Bool
  | .skip => false
  | .raise => true
  | .seq a b => stmtCanThrow mayThrow a || stmtCanThrow mayThrow b
  | .branch _ t f => stmtCanThrow mayThrow t || stmtCanThrow mayThrow f
  | .tryCatch body handler => stmtCanThrow mayThrow body && stmtCanThrow mayThrow handler
  | .guardedCall callee => mayThrow callee
  | .unguardedCall _ => false

/-- `mayThrow` is a sound Stage 5 post-fixed-point of `prog`'s Horn clauses:
    whenever `stmtCanThrow mayThrow (prog f) = true`, `mayThrow f = true`. -/
def MayThrowSound (prog : ErrProg) (mayThrow : FnId -> Bool) : Prop :=
  ∀ f : FnId, stmtCanThrow mayThrow (prog f) = true -> mayThrow f = true

/-- Helper: if `stmtCanThrow mayThrow s = false`, evaluating `s` from `.ok`
    cannot produce `.err` for any fuel `n`. -/
theorem stmt_clean_preserves_ok
    (prog : ErrProg) (mayThrow : FnId -> Bool)
    (hsound : MayThrowSound prog mayThrow) :
    ∀ (n : Nat) (s : ErrStmt),
      stmtCanThrow mayThrow s = false ->
      evalStmt prog n s .ok = .ok := by
  intro n
  induction n with
  | zero =>
      intro s _
      rfl
  | succ k ih =>
      intro s hclean
      cases s with
      | skip => rfl
      | raise =>
          simp [stmtCanThrow] at hclean
      | seq a b =>
          simp [stmtCanThrow, Bool.or_eq_false_iff] at hclean
          rcases hclean with ⟨ha, hb⟩
          simp [evalStmt, ih a ha, ih b hb]
      | branch c t f =>
          simp [stmtCanThrow, Bool.or_eq_false_iff] at hclean
          rcases hclean with ⟨ht, hf⟩
          cases c <;> simp [evalStmt, ih t ht, ih f hf]
      | tryCatch body handler =>
          simp [stmtCanThrow, Bool.and_eq_false_iff] at hclean
          cases hclean with
          | inl hbody =>
              simp [evalStmt, ih body hbody]
          | inr hhandler =>
              simp [evalStmt]
              cases evalStmt prog k body .ok with
              | ok => rfl
              | err => exact ih handler hhandler
      | guardedCall callee =>
          simp [stmtCanThrow] at hclean
          have hbody : stmtCanThrow mayThrow (prog callee) = false := by
            cases h : stmtCanThrow mayThrow (prog callee) with
            | false => rfl
            | true =>
                have hmt := hsound callee h
                rw [hclean] at hmt
                cases hmt
          simp [evalStmt, ih (prog callee) hbody]
      | unguardedCall callee =>
          simp [evalStmt]
          cases evalStmt prog k (prog callee) .ok <;> rfl

/-- Theorem 1a: If `mayThrow` is a sound Stage 5 fixed point and `mayThrow f = false`,
    then calling `f` from a clean `.ok` state never returns `.err`. -/
theorem cannot_throw_preserves_clean
    (prog : ErrProg) (mayThrow : FnId -> Bool)
    (hsound : MayThrowSound prog mayThrow)
    (f : FnId) (hfalse : mayThrow f = false) (n : Nat) :
    evalStmt prog n (.guardedCall f) .ok = .ok := by
  exact stmt_clean_preserves_ok prog mayThrow hsound n (.guardedCall f) hfalse

/-- Stage 5 ErrorGuardPruner transformation: replace every `guardedCall f` where
    `mayThrow f = false` with `unguardedCall f`. -/
def pruneGuards (mayThrow : FnId -> Bool) : ErrStmt -> ErrStmt
  | .skip => .skip
  | .raise => .raise
  | .seq a b => .seq (pruneGuards mayThrow a) (pruneGuards mayThrow b)
  | .branch c t f => .branch c (pruneGuards mayThrow t) (pruneGuards mayThrow f)
  | .tryCatch body handler => .tryCatch (pruneGuards mayThrow body) (pruneGuards mayThrow handler)
  | .guardedCall callee =>
      if mayThrow callee then .guardedCall callee else .unguardedCall callee
  | .unguardedCall callee => .unguardedCall callee

/-- Pruned program transforms every function body identically. -/
def pruneProg (mayThrow : FnId -> Bool) (prog : ErrProg) : ErrProg :=
  fun f => pruneGuards mayThrow (prog f)

/-- Theorem 1b: Stage 5 guard elision preserves exact operational semantics for
    every statement and every fuel depth `n`. -/
theorem guard_elision_sound
    (prog : ErrProg) (mayThrow : FnId -> Bool)
    (hsound : MayThrowSound prog mayThrow) :
    ∀ (n : Nat) (s : ErrStmt) (st : Outcome),
      evalStmt (pruneProg mayThrow prog) n (pruneGuards mayThrow s) st =
      evalStmt prog n s st := by
  intro n
  induction n with
  | zero =>
      intro s st
      rfl
  | succ k ih =>
      intro s st
      cases st with
      | err => rfl
      | ok =>
          cases s with
          | skip => rfl
          | raise => rfl
          | seq a b =>
              simp [pruneGuards, evalStmt, ih a .ok, ih b]
          | branch c t f =>
              cases c <;> simp [pruneGuards, evalStmt, ih t .ok, ih f .ok]
          | tryCatch body handler =>
              simp [pruneGuards, evalStmt, ih body .ok]
              cases evalStmt prog k body .ok with
              | ok => rfl
              | err => exact ih handler .ok
          | guardedCall callee =>
              cases hmt : mayThrow callee with
              | true =>
                  simp [pruneGuards, hmt, evalStmt, pruneProg]
                  exact ih (prog callee) .ok
              | false =>
                  have hclean : stmtCanThrow mayThrow (prog callee) = false := by
                    cases hc : stmtCanThrow mayThrow (prog callee) with
                    | false => rfl
                    | true =>
                        have hcontra := hsound callee hc
                        rw [hmt] at hcontra
                        cases hcontra
                  have hok : evalStmt prog k (prog callee) .ok = .ok :=
                    stmt_clean_preserves_ok prog mayThrow hsound k (prog callee) hclean
                  simp [pruneGuards, hmt, evalStmt, pruneProg, ih (prog callee) .ok, hok]
          | unguardedCall callee =>
              simp [pruneGuards, evalStmt, pruneProg, ih (prog callee) .ok]

/- ============================================================================
   Section 2: `@realtime` / `@ui` / `@blocking` Effect Lattice Soundness
   ============================================================================ -/

/-- Atomic compiler effect flags tracked across call graphs. -/
inductive EffectFlag where
  | alloc
  | throws
  | io
  | unboundedLoop
  | foreignUnknown
  | blocking (cat : BlockingCategory)
  deriving DecidableEq, Repr

/-- An effect set is a predicate over `EffectFlag`, ordered by subset inclusion. -/
def EffectSet := EffectFlag -> Prop

def EffectSet.empty : EffectSet := fun _ => False

def EffectSet.singleton (e : EffectFlag) : EffectSet := fun x => x = e

def EffectSet.join (a b : EffectSet) : EffectSet := fun x => a x ∨ b x

def EffectSet.le (a b : EffectSet) : Prop := ∀ x, a x -> b x

/-- Mapping from `src/runtime/core/manifest.toml` `realtime_effect` to `EffectSet`. -/
def runtimeEffectSet : RuntimeRealtimeEffect -> EffectSet
  | .safe => EffectSet.empty
  | .allocation => EffectSet.singleton .alloc
  | .blocking => EffectSet.singleton (.blocking .thread_wait)
  | .io => EffectSet.singleton .io

/-- Mapping from `src/language/intrinsic_effects.toml` `realtime_effect` to `EffectSet`. -/
def intrinsicEffectSet : IntrinsicRealtimeEffect -> EffectSet
  | .safe => EffectSet.empty
  | .unknown => EffectSet.singleton .foreignUnknown

/-- `@ui` legality: no blocking category is reachable. -/
def UiLegal (eff : EffectSet) : Prop :=
  ∀ c : BlockingCategory, ¬ eff (.blocking c)

/-- `@realtime` legality: no allocation, throw, I/O, unbounded loop, unknown foreign call,
    or blocking category is reachable (Tier 1 rule: `@realtime` forbids `@blocking(...)`). -/
def RealtimeLegal (eff : EffectSet) : Prop :=
  (¬ eff .alloc) ∧
  (¬ eff .throws) ∧
  (¬ eff .io) ∧
  (¬ eff .unboundedLoop) ∧
  (¬ eff .foreignUnknown) ∧
  UiLegal eff

/-- Theorem 2a: Effect lattice join is monotone in both arguments. -/
theorem effect_join_monotone
    {a1 a2 b1 b2 : EffectSet}
    (ha : EffectSet.le a1 a2) (hb : EffectSet.le b1 b2) :
    EffectSet.le (EffectSet.join a1 b1) (EffectSet.join a2 b2) := by
  intro x hx
  cases hx with
  | inl h1 => exact Or.inl (ha x h1)
  | inr h2 => exact Or.inr (hb x h2)

/-- Theorem 2b: Every `@realtime`-legal effect set is `@ui`-nonblocking. -/
theorem realtime_implies_ui_nonblocking {eff : EffectSet} (hrt : RealtimeLegal eff) :
    UiLegal eff :=
  hrt.2.2.2.2.2

/-- Theorem 2c: Calling a `@blocking(c)` function is never `@realtime`-legal. -/
theorem blocking_rejected_in_realtime (c : BlockingCategory) :
    ¬ RealtimeLegal (EffectSet.singleton (.blocking c)) := by
  intro hrt
  exact hrt.2.2.2.2.2 c rfl

/-- Theorem 2d: Composing two `@ui`-legal computations remains `@ui`-legal. -/
theorem ui_call_sound {caller callee : EffectSet}
    (hcaller : UiLegal caller) (hcallee : UiLegal callee) :
    UiLegal (EffectSet.join caller callee) := by
  intro c hc
  cases hc with
  | inl h1 => exact hcaller c h1
  | inr h2 => exact hcallee c h2

/-- Theorem 2e: Composing two `@realtime`-legal computations remains `@realtime`-legal. -/
theorem realtime_call_sound {caller callee : EffectSet}
    (h1 : RealtimeLegal caller) (h2 : RealtimeLegal callee) :
    RealtimeLegal (EffectSet.join caller callee) := by
  rcases h1 with ⟨ha1, ht1, hi1, hl1, hf1, hu1⟩
  rcases h2 with ⟨ha2, ht2, hi2, hl2, hf2, hu2⟩
  refine ⟨?_, ?_, ?_, ?_, ?_, ui_call_sound hu1 hu2⟩
  · intro h; cases h with | inl x => exact ha1 x | inr x => exact ha2 x
  · intro h; cases h with | inl x => exact ht1 x | inr x => exact ht2 x
  · intro h; cases h with | inl x => exact hi1 x | inr x => exact hi2 x
  · intro h; cases h with | inl x => exact hl1 x | inr x => exact hl2 x
  · intro h; cases h with | inl x => exact hf1 x | inr x => exact hf2 x

/- ============================================================================
   Section 3: `@must_close` Linear Ownership Preservation
   ============================================================================ -/

/-- Lifecycle state of a single `@must_close` resource local. -/
inductive HandleState where
  | uninit
  | open_
  | closed
  | transferred
  deriving DecidableEq, Repr

/-- A resource state is leak-free when the handle is not left `.open_`. -/
def LeakFree (s : HandleState) : Prop :=
  s ≠ .open_

/-- Core statements affecting a tracked `@must_close` local handle. -/
inductive LinStmt where
  | noop
  | acquire
  | close
  | transfer
  | earlyReturn
  | throwErr
  | seq (a b : LinStmt)
  | branch (cond : Bool) (t f : LinStmt)
  | tryFinally (body cleanup : LinStmt)
  deriving DecidableEq, Repr

/-- Execution termination kind for linear-resource analysis. -/
inductive ExitKind where
  | fallthrough
  | returned
  | thrown
  deriving DecidableEq, Repr

/-- Dynamic operational semantics of a tracked `@must_close` handle. -/
def evalLin : HandleState -> LinStmt -> (ExitKind × HandleState)
  | s, .noop => (.fallthrough, s)
  | _, .acquire => (.fallthrough, .open_)
  | _, .close => (.fallthrough, .closed)
  | _, .transfer => (.fallthrough, .transferred)
  | s, .earlyReturn => (.returned, s)
  | s, .throwErr => (.thrown, s)
  | s, .seq a b =>
      match evalLin s a with
      | (.fallthrough, s') => evalLin s' b
      | (.returned, s') => (.returned, s')
      | (.thrown, s') => (.thrown, s')
  | s, .branch c t f =>
      if c then evalLin s t else evalLin s f
  | s, .tryFinally body cleanup =>
      match evalLin s body with
      | (.fallthrough, s') => evalLin s' cleanup
      | (.returned, s') =>
          match evalLin s' cleanup with
          | (.thrown, s'') => (.thrown, s'')
          | (_, s'') => (.returned, s'')
      | (.thrown, s') =>
          let (_, s'') := evalLin s' cleanup
          (.thrown, s'')

/-- Static `@must_close` flow-sensitive checker (mirrors `MustCloseAnalyzer`):
    tracks `mayBeOpen : Bool` (`false` guarantees `LeakFree`).
    Returns `some none` when every path exits early (return/throw) cleanly,
    `some (some mayBeOpenOut)` when control may fall through, or `none` on leak. -/
def checkLin (mayBeOpen : Bool) : LinStmt -> Option (Option Bool)
  | .noop => some (some mayBeOpen)
  | .acquire => if mayBeOpen then none else some (some true)
  | .close => some (some false)
  | .transfer => some (some false)
  | .earlyReturn => if mayBeOpen then none else some none
  | .throwErr => if mayBeOpen then none else some none
  | .seq a b =>
      match checkLin mayBeOpen a with
      | none => none
      | some none => some none
      | some (some midOpen) => checkLin midOpen b
  | .branch _ t f =>
      match checkLin mayBeOpen t, checkLin mayBeOpen f with
      | some none, some none => some none
      | some (some ot), some none => some (some ot)
      | some none, some (some of_) => some (some of_)
      | some (some ot), some (some of_) => some (some (ot || of_))
      | _, _ => none
  | .tryFinally _ cleanup =>
      -- Requiring `cleanup` to discharge even when `mayBeOpen = true` guarantees
      -- every normal, returning, and throwing exit out of `try ... finally` is leak-free.
      match checkLin true cleanup with
      | some (some false) => some (some false)
      | _ => none

/-- Whole-function `@must_close` acceptance predicate: starting with `mayBeOpen = false`,
    the checker succeeds and any fallthrough state has `mayBeOpen = false`. -/
def checkMustCloseFn (body : LinStmt) : Bool :=
  match checkLin false body with
  | none => false
  | some none => true
  | some (some endOpen) => !endOpen

/-- Helper: `mayBeOpen` safely over-approximates `s` when `s = .open_ -> mayBeOpen = true`. -/
def StateApprox (s : HandleState) (mayBeOpen : Bool) : Prop :=
  mayBeOpen = false -> LeakFree s

/-- Auxiliary invariant: if `StateApprox s mayBeOpen` and `checkLin mayBeOpen stmt = some out`,
    then every early return or throw is `LeakFree`, and every fallthrough yields
    `out = some outOpen` with `StateApprox s' outOpen`. -/
theorem checkLin_sound :
    ∀ (stmt : LinStmt) (s : HandleState) (mayBeOpen : Bool) (out : Option Bool),
      StateApprox s mayBeOpen ->
      checkLin mayBeOpen stmt = some out ->
      (∀ s', evalLin s stmt = (.returned, s') -> LeakFree s') ∧
      (∀ s', evalLin s stmt = (.thrown, s') -> LeakFree s') ∧
      (∀ s', evalLin s stmt = (.fallthrough, s') ->
        ∃ outOpen, out = some outOpen ∧ StateApprox s' outOpen) := by
  intro stmt
  induction stmt with
  | noop =>
      intro s m out happrox h
      simp [checkLin] at h
      subst h
      refine ⟨by intro s' he; simp [evalLin] at he,
              by intro s' he; simp [evalLin] at he,
              by intro s' he; simp [evalLin] at he; subst he; exact ⟨m, rfl, happrox⟩⟩
  | acquire =>
      intro s m out _ h
      cases m with
      | true => simp [checkLin] at h
      | false =>
          simp [checkLin] at h
          subst h
          refine ⟨by intro s' he; simp [evalLin] at he,
                  by intro s' he; simp [evalLin] at he,
                  by intro s' he; simp [evalLin] at he; subst he
                     exact ⟨true, rfl, fun hfalse => by cases hfalse⟩⟩
  | close =>
      intro s m out _ h
      simp [checkLin] at h
      subst h
      refine ⟨by intro s' he; simp [evalLin] at he,
              by intro s' he; simp [evalLin] at he,
              by intro s' he; simp [evalLin] at he; subst he
                 exact ⟨false, rfl, fun _ hEq => by cases hEq⟩⟩
  | transfer =>
      intro s m out _ h
      simp [checkLin] at h
      subst h
      refine ⟨by intro s' he; simp [evalLin] at he,
              by intro s' he; simp [evalLin] at he,
              by intro s' he; simp [evalLin] at he; subst he
                 exact ⟨false, rfl, fun _ hEq => by cases hEq⟩⟩
  | earlyReturn =>
      intro s m out happrox h
      cases m with
      | true => simp [checkLin] at h
      | false =>
          simp [checkLin] at h
          subst h
          refine ⟨by intro s' he; simp [evalLin] at he; subst he; exact happrox rfl,
                  by intro s' he; simp [evalLin] at he,
                  by intro s' he; simp [evalLin] at he⟩
  | throwErr =>
      intro s m out happrox h
      cases m with
      | true => simp [checkLin] at h
      | false =>
          simp [checkLin] at h
          subst h
          refine ⟨by intro s' he; simp [evalLin] at he,
                  by intro s' he; simp [evalLin] at he; subst he; exact happrox rfl,
                  by intro s' he; simp [evalLin] at he⟩
  | seq a b iha ihb =>
      intro s m out happrox h
      simp [checkLin] at h
      cases ha : checkLin m a with
      | none => simp [ha] at h
      | some outA =>
          simp [ha] at h
          have ⟨hRetA, hThrA, hFallA⟩ := iha s m outA happrox ha
          cases outA with
          | none =>
              simp at h
              subst h
              refine ⟨?_, ?_, ?_⟩
              · intro s' he
                simp [evalLin] at he
                cases hea : evalLin s a with
                | mk k sa =>
                    cases k with
                    | fallthrough =>
                        have ⟨_, hcontra, _⟩ := hFallA sa hea
                        cases hcontra
                    | returned => simp [hea] at he; subst he; exact hRetA sa hea
                    | thrown => simp [hea] at he
              · intro s' he
                simp [evalLin] at he
                cases hea : evalLin s a with
                | mk k sa =>
                    cases k with
                    | fallthrough =>
                        have ⟨_, hcontra, _⟩ := hFallA sa hea
                        cases hcontra
                    | returned => simp [hea] at he
                    | thrown => simp [hea] at he; subst he; exact hThrA sa hea
              · intro s' he
                simp [evalLin] at he
                cases hea : evalLin s a with
                | mk k sa =>
                    cases k with
                    | fallthrough =>
                        have ⟨_, hcontra, _⟩ := hFallA sa hea
                        cases hcontra
                    | returned => simp [hea] at he
                    | thrown => simp [hea] at he
          | some midOpen =>
              simp at h
              refine ⟨?_, ?_, ?_⟩
              · intro s' he
                simp [evalLin] at he
                cases hea : evalLin s a with
                | mk k sa =>
                    cases k with
                    | fallthrough =>
                        simp [hea] at he
                        have ⟨outA', hEq, hApproxMid⟩ := hFallA sa hea
                        injection hEq with hMidEq
                        subst hMidEq
                        exact (ihb sa midOpen out hApproxMid h).1 s' he
                    | returned => simp [hea] at he; subst he; exact hRetA sa hea
                    | thrown => simp [hea] at he
              · intro s' he
                simp [evalLin] at he
                cases hea : evalLin s a with
                | mk k sa =>
                    cases k with
                    | fallthrough =>
                        simp [hea] at he
                        have ⟨outA', hEq, hApproxMid⟩ := hFallA sa hea
                        injection hEq with hMidEq
                        subst hMidEq
                        exact (ihb sa midOpen out hApproxMid h).2.1 s' he
                    | returned => simp [hea] at he
                    | thrown => simp [hea] at he; subst he; exact hThrA sa hea
              · intro s' he
                simp [evalLin] at he
                cases hea : evalLin s a with
                | mk k sa =>
                    cases k with
                    | fallthrough =>
                        simp [hea] at he
                        have ⟨outA', hEq, hApproxMid⟩ := hFallA sa hea
                        injection hEq with hMidEq
                        subst hMidEq
                        exact (ihb sa midOpen out hApproxMid h).2.2 s' he
                    | returned => simp [hea] at he
                    | thrown => simp [hea] at he
  | branch c t f iht ihf =>
      intro s m out happrox h
      simp [checkLin] at h
      cases ht : checkLin m t with
      | none => simp [ht] at h
      | some outT =>
          cases hf : checkLin m f with
          | none => simp [ht, hf] at h
          | some outF =>
              simp [ht, hf] at h
              have ⟨hRetT, hThrT, hFallT⟩ := iht s m outT happrox ht
              have ⟨hRetF, hThrF, hFallF⟩ := ihf s m outF happrox hf
              cases c with
              | true =>
                  simp [evalLin]
                  refine ⟨hRetT, hThrT, ?_⟩
                  intro s' he
                  have ⟨ot, hEqT, hApproxT⟩ := hFallT s' he
                  subst hEqT
                  cases outF with
                  | none =>
                      simp at h; subst h; exact ⟨ot, rfl, hApproxT⟩
                  | some of_ =>
                      simp at h; subst h
                      refine ⟨ot || of_, rfl, ?_⟩
                      intro hor
                      simp [Bool.or_eq_false_iff] at hor
                      exact hApproxT hor.1
              | false =>
                  simp [evalLin]
                  refine ⟨hRetF, hThrF, ?_⟩
                  intro s' he
                  have ⟨of_, hEqF, hApproxF⟩ := hFallF s' he
                  subst hEqF
                  cases outT with
                  | none =>
                      simp at h; subst h; exact ⟨of_, rfl, hApproxF⟩
                  | some ot =>
                      simp at h; subst h
                      refine ⟨ot || of_, rfl, ?_⟩
                      intro hor
                      simp [Bool.or_eq_false_iff] at hor
                      exact hApproxF hor.2
  | tryFinally body cleanup _ ihc =>
      intro s _ out _ h
      simp [checkLin] at h
      cases hc : checkLin true cleanup with
      | none => simp [hc] at h
      | some oC =>
          cases oC with
          | none => simp [hc] at h
          | some bC =>
              cases bC with
              | true => simp [hc] at h
              | false =>
                  simp [hc] at h
                  subst h
                  have hClean : ∀ st : HandleState, ∀ k s'',
                      evalLin st cleanup = (k, s'') -> LeakFree s'' := by
                    intro st k s'' hec
                    have hTrueApprox : StateApprox st true := fun hf => by cases hf
                    have ⟨hR, hTh, hF⟩ := ihc st true (some false) hTrueApprox hc
                    cases k with
                    | returned => exact hR s'' hec
                    | thrown => exact hTh s'' hec
                    | fallthrough =>
                        have ⟨bOut, hEq, hAp⟩ := hF s'' hec
                        injection hEq with hb
                        subst hb
                        exact hAp rfl
                  refine ⟨?_, ?_, ?_⟩
                  · intro s' he
                    simp [evalLin] at he
                    cases hbd : evalLin s body with
                    | mk kb sb =>
                        cases kb with
                        | fallthrough =>
                            simp [hbd] at he
                            exact hClean sb .returned s' he
                        | returned =>
                            simp [hbd] at he
                            cases hcl : evalLin sb cleanup with
                            | mk kc sc =>
                                cases kc <;> simp [hcl] at he
                                · subst he; exact hClean sb .fallthrough sc hcl
                                · subst he; exact hClean sb .returned sc hcl
                        | thrown => simp [hbd] at he
                  · intro s' he
                    simp [evalLin] at he
                    cases hbd : evalLin s body with
                    | mk kb sb =>
                        cases kb with
                        | fallthrough =>
                            simp [hbd] at he
                            exact hClean sb .thrown s' he
                        | returned =>
                            simp [hbd] at he
                            cases hcl : evalLin sb cleanup with
                            | mk kc sc =>
                                cases kc <;> simp [hcl] at he
                                subst he; exact hClean sb .thrown sc hcl
                        | thrown =>
                            simp [hbd] at he
                            cases hcl : evalLin sb cleanup with
                            | mk kc sc =>
                                simp [hcl] at he
                                subst he; exact hClean sb kc sc hcl
                  · intro s' he
                    simp [evalLin] at he
                    cases hbd : evalLin s body with
                    | mk kb sb =>
                        cases kb with
                        | fallthrough =>
                            simp [hbd] at he
                            exact ⟨false, rfl, fun _ => hClean sb .fallthrough s' he⟩
                        | returned =>
                            simp [hbd] at he
                            cases hcl : evalLin sb cleanup with
                            | mk kc sc => cases kc <;> simp [hcl] at he
                        | thrown => simp [hbd] at he

/-- Theorem 3: `@must_close` Linear Ownership Preservation.
    If a function body passes `checkMustCloseFn`, then regardless of whether
    execution terminates by fallthrough, early return, or throwing unwind,
    the tracked `@must_close` resource is guaranteed `LeakFree` (never `.open_`). -/
theorem must_close_no_leak (body : LinStmt) (hcheck : checkMustCloseFn body = true) :
    LeakFree (evalLin .uninit body).2 := by
  unfold checkMustCloseFn at hcheck
  have hInit : StateApprox .uninit false := fun _ hEq => by cases hEq
  cases hc : checkLin false body with
  | none => simp [hc] at hcheck
  | some out =>
      have ⟨hRet, hThr, hFall⟩ := checkLin_sound body .uninit false out hInit hc
      cases he : evalLin .uninit body with
      | mk k sEnd =>
          cases k with
          | returned => exact hRet sEnd he
          | thrown => exact hThr sEnd he
          | fallthrough =>
              have ⟨endOpen, hEq, hApproxEnd⟩ := hFall sEnd he
              subst hEq
              simp [hc] at hcheck
              exact hApproxEnd hcheck

end CoreBtrc
