# Compiler Structure

Status: **active architecture contract**.

This document records the ownership-driven destination shared by the Python
reference compiler, the self-hosted compiler, and developer tooling. The
normative inventory is exactly 124 production Python compiler files and 127
self-hosted `.btrc` files. File size is a review signal, not a boundary:
independent state, invariants, and change reasons justify a separate owner.

## Architectural invariants

1. `src/language/grammar.ebnf`, `src/language/ast.asdl`,
   `src/language/native_abi.asdl`, `src/language/hosted_abi.toml`,
   `src/language/intrinsic_effects.toml`, and `src/runtime/core/manifest.toml`
   remain shared sources of truth.
2. Both compilers retain lexer, parser, analyzer, structured IR lowering,
   optimizer, and C-emitter stages.
3. IR lowering produces structured nodes. Emitters only format those nodes.
4. Production behavior belongs to a meaningful stage or domain owner. Module
   scope is limited to constants, enums, value/schema declarations, generated
   data, and thin process entry points.
5. Package manifests contain imports only. Internal consumers import concrete
   owners; wildcard facades and forwarding compatibility modules are forbidden.
6. Mutable context objects carry run state, not catalogs or service objects.
   Collaborators receive narrow dependencies and never retain a composition root.
7. Ordinary and generic lowering use the same domain lowerers. Specialization
   supplies immutable substitutions and declaration views.
8. Strict imports are the default in APIs, CLIs, bootstrap, examples, and tests.
9. Generated C remains warning-free strict C11, and final compiler output,
   diagnostics, runtime metadata, and bootstrap results remain bit-perfect.

The dependency direction is:

```text
syntax -> lexer/parser -> frontend -> analyzer -> ir.lowering
                                              -> ir.optimization -> backend
                                  \-> abi/runtime

application -> pipeline and stage composition
cli -> application boundary only
main -> application + cli + concrete artifact adapters
artifacts -> sibling persistence/storage owners only
devex -> public compiler/frontend APIs
```

Dependencies point inward or leftward, never back to a composition root or
later pipeline stage.

Application owns narrow cache, stdlib-archive, and self-host-bundle port
contracts plus explicit disabled library defaults. `main.py` is the concrete
process composition root: it injects `CompilerCache`,
`StdlibArtifactRepository`, `SelfhostBundleBuilder`, and the shared toolchain
fingerprint. Application and artifacts have no import edge in either
direction; concrete artifact owners satisfy the application ports
structurally.

The self-hosted application accepts an optional `IBtrccArtifactCache` port from
its process composition root. `CompilerPipeline.resolve` returns the current
source/package/native facts; `Compiler` owns the reuse decision and calls
`compileResolved` on a miss. `BtrccArtifactCache` in the existing CLI owner file
stores complete generations using private directory leases and checksums.
`FeNativeLinkPlan` validates restored generated units against current resolved
facts. The pipeline owns no cache I/O, and the CLI's existing generation owner
still validates and publishes every named output.

## Object ownership

The Python `Compiler` owns one `CompilationPipeline`; the self-hosted
`Compiler` owns the corresponding `CompilerPipeline`. Each composes retained
stage owners:

```text
Compiler
  CompilationPipeline / CompilerPipeline
    FrontendStage
      SourceResolver -> ResolvedSource(conditioned text, provenance, dependency graph, #if records)
      Lexer
      Parser
    SemanticAnalyzer
    IRLowerer
    IROptimizer
    CEmitter
```

`CompilationPipeline` also owns `StdlibArchiveAdapter`, which performs all
compiler-stage transformation and partitioning for a stdlib archive. The
artifact repository receives and returns plain archive values and owns only
authentication, serialization, storage, and publication.

`LoweringSession` and `LoweringContext` contain only mutable facts, scopes,
counters, temporaries, and deferred plans for one run. Call, storage,
ownership, expression, and statement owners exchange narrow plans or callbacks
instead of retaining the lowerer composition root. Generic specialization
returns immutable substitutions and invokes the ordinary lowerers.

`CallableProvenance` belongs to exactly one emitted function body. It owns
callable types, managed-return ABI tags, lifted closure environments, lexical
scopes, and control-flow snapshots as one typed binding model. There is no
ambient fallback tracker or resettable global map.

`SourceMacroNamespace` owns the immutable macro-definition view for one
analysis run; the declaration owner alone applies effects to produce successor
namespaces.

## Exact Python destination

The Python compiler contains exactly 124 production `.py` files:

```text
src/compiler/python/
  __init__.py                     # Compiler/Options/Result API only
  main.py                         # thin process entry point

  application/
    __init__.py
    compiler.py                   # Compiler
    pipeline.py                   # CompilationPipeline
    modules.py                    # ModuleUnitCompiler: per-group units and reuse
    results.py                    # immutable cross-stage results

  cli/
    __init__.py
    compiler.py                   # CompilerCommand
    bundle.py                     # BundleCommand

  syntax/
    __init__.py
    grammar.py                    # GrammarRepository, EbnfGrammarParser
    operators.py                  # generated binary operator precedence
    tokens.py                     # Token, TokenKind, TokenVocabulary
    ast/
      __init__.py
      generated.py                # generated ASDL dataclasses
      codec.py                    # AstJsonCodec

  lexer/
    __init__.py
    lexer.py                      # Lexer and LiteralScanner

  parser/
    __init__.py
    parser.py                     # complete stateful Parser

  frontend/
    __init__.py
    stage.py                      # frontend composition
    sources.py                    # SourceResolver/dependency graph; per-file #if conditioning (SourceConditionals)
    imports.py                    # ImportResolver/visibility
    packages.py                   # PackageUniverse/GitDependencyCache
    native_imports.py             # NativeDeclarationImporter (reads headers, dispatches), NativeHeaderCodec
    symbol_index.py               # StdlibSymbolIndex: generated root-stdlib owners

    native/
      __init__.py
      models.py                   # value types the import owners produce (call contracts, projections)
      state.py                    # NativeBindingState: binding-scoped facts every owner shares
      types.py                    # NativeTypeImporter: type projection and the declaration table
      callbacks.py                # NativeCallbackImporter: callback parameters of functions and methods
      c.py                        # CNativeImporter: C declarations, resources, tables; declaration dispatch
      com.py                      # ComNativeImporter
      cpp.py                      # CppNativeImporter
      java.py                     # JavaNativeImporter
      objc.py                     # ObjcNativeImporter

  analyzer/
    __init__.py
    analyzer.py                   # SemanticAnalyzer composition root
    program.py                    # AnalyzedProgram/scopes/indexes
    declarations.py              # DeclarationRegistry
    dsp.py                       # DspLowerer/DspAnalyzer: @dsp dual lowering and drift checks
    types.py                     # TypeSystem
    aggregates.py                # AggregateAnalyzer
    expressions.py               # ExpressionAnalyzer
    calls.py                     # CallAnalyzer/callable flow
    statements.py                # StatementAnalyzer
    flow.py                      # ControlFlowAnalyzer
    storage.py                   # StorageModel
    ownership.py                 # OwnershipAnalyzer
    generics.py                  # GenericAnalyzer
    gpu.py                       # GpuAnalyzer
    macros.py                    # SourceMacroAnalyzer/Namespace
    generated_symbols.py         # GeneratedSymbolRegistry
    realtime.py                  # RealtimeAnalyzer/fixed-point effect proof
    reachability.py              # conservative stdlib declaration and callable reachability
    value_generics.py            # ValueGenericEvaluator

  abi/
    __init__.py
    generated.py                  # generated hosted-ABI data
    native_generated.py           # ASDL-generated native-header semantic data
    declarations.py              # hosted ABI value declarations
    hosted.py                    # HostedAbiRepository, TargetRepository, TargetSelectionError
    freestanding.py              # FreestandingRuntime

  ir/
    __init__.py
    nodes.py                     # complete typed IR model/IRModule
    verifier.py                  # IRVerifier

    optimization/
      __init__.py
      arc_elision.py             # ArcElisionPass
      loops.py                   # ElementAccessors, BoundsCheckVersioning
      optimizer.py               # IROptimizer: the normative Stage 5 order
      exceptions/
        __init__.py
        effects.py               # ErrorEffectAnalysis: clauses and their least solution
        guards.py                # ErrorGuardPruner: deletion and verification

    lowering/
      __init__.py
      lowerer.py                 # IRLowerer composition root
      session.py                 # LoweringSession/scopes/temporaries
      translation_unit.py        # TranslationUnitLowerer
      declarations.py            # DeclarationLowerer
      classes.py                 # ClassLowerer
      functions.py               # FunctionLowerer
      types.py                   # CTypeLowerer
      expressions.py             # ExpressionLowerer
      calls.py                   # CallLowerer
      storage.py                 # StorageLowerer
      ownership.py               # OwnershipLowerer
      statements.py              # StatementLowerer
      control_flow.py            # ControlFlowLowerer
      collections.py             # CollectionLowerer
      iteration.py               # IterationLowerer
      exceptions.py              # ExceptionLowerer: guards, lexical cleanup pads and handlers
      concurrency.py             # ConcurrencyLowerer
      generics.py                # GenericSpecializer only
      gpu.py                     # GpuLowerer

      native/
        __init__.py
        boundary.py              # NativeBoundaryLowerer: shared managed/native boundary primitives
        c.py                     # CNativeLowerer: C calls, callbacks, resources; contract dispatch
        com.py                   # ComNativeLowerer
        cpp.py                   # CppNativeLowerer
        java.py                  # JavaNativeLowerer
        objc.py                  # ObjcNativeLowerer

  gpu/
    __init__.py
    catalog.py                   # GpuCatalog and GPU value types
    generated.py                 # gpu.toml data

  backend/
    __init__.py
    c_emitter.py                 # CEmitter
    dxbc_emitter.py              # DxbcEmitter
    gpu_cpu_c_emitter.py         # GpuCpuStageCEmitter
    gpu_shaders.py               # shader target selection and payload collection
    msl_emitter.py               # MslEmitter
    ptx_emitter.py               # PtxEmitter
    spirv_emitter.py             # SpirvEmitter
    wgsl_emitter.py              # WgslEmitter
    runtime_state.py             # RuntimeUnitState: runtime text per split unit

  runtime/
    __init__.py
    catalog.py                   # RuntimeHelperCatalog
    generated.py                 # generated runtime-helper data

  artifacts/
    __init__.py
    archive.py                   # ArchiveCodec/validation
    cache.py                     # CompilerCache
    package_archive.py           # PackageArchiveError, PackageArchivePublisher, PackageArchiveManifest, PackageArtifactRepository
    publication.py               # ArtifactPublisher
    stdlib.py                    # StdlibArtifactRepository
    selfhost.py                  # SelfhostBundleBuilder
```

`tests/unit/python/test_python_compiler_structure.py` pins this inventory: the
tree above must match the files on disk, here and in `AGENTS.md`.

`backend/runtime_state.py` is the one sanctioned place where the backend
reshapes runtime helper C text. A split program (the stdlib archive,
`--emit-units`, module units) needs each mutable runtime variable defined once
and declared `extern` elsewhere, so `RuntimeUnitState` re-specifies the
linkage of the pre-authored helper units: it drops `static`/`inline`, turns a
definition into its prototype or an `extern` declaration, and never invents
helper bodies. The self-hosted compiler's `ir/RuntimeState.btrc` owns the
same rewrite under the same class name.

## Exact self-hosted destination

The self-hosted compiler contains exactly 127 `.btrc` files: 124
compiler/generated files and three stage-inspection tool files. Only the
public compiler application object and thin process entry point remain at the
package root:

```text
src/compiler/btrc/
  README.md
  BtrccMain.btrc                 # thin main()
  Compiler.btrc                   # public Compiler application object

  cli/
    Driver.btrc                   # BtrccDriver, command line, paths, publication; Unix compile stack
    Output.btrc                   # BtrccOutput: checked writes to a process stream
    WindowsMain.btrc              # Windows host composition without Unix SDK scanning
    MacOSMain.btrc                # Native macOS host with SDK-backed artifact hashing

  artifacts/
    PackageArchive.btrc           # PackageArchivePublisher, PackageArchiveManifest, PackageArtifactRepository

  pipeline/
    Stage.btrc                    # public package manifest
    Models.btrc                   # mutable options/results
    ModuleUnits.btrc              # ModuleUnitCompiler: per-group units and reuse
    Pipeline.btrc                 # CompilerPipeline; StdlibArchiveAdapter, PackageArchiveAdapter

  syntax/
    Grammar.btrc                  # GrammarInfo, EBNF parser
    Tokens.btrc                   # Token and token vocabulary
    Identity.btrc                 # AstIdentity, AstCanonicalRenderer, TypeIdentity
    Types.btrc                    # TypeShape, callable signatures
    Literals.btrc                 # source/C literal model

  generated/
    syntax/
      Operators.btrc              # grammar-derived binary operator precedence
    gpu/
      Tables.btrc                 # gpu.toml data
    ast/
      Node.btrc                   # ASDL-generated Node data/schema plus lazy list accessors
    hosted_abi/
      README.md
      Tables.btrc                 # generated hosted ABI declarations
    native_abi/
      Models.btrc                 # ASDL-generated native-header semantic data
    runtime/
      Catalog.btrc                # generated runtime-helper specifications

  lexer/
    Stage.btrc                    # public package manifest
    Lexer.btrc                    # Lexer and owned literal scanner

  frontend/
    Stage.btrc                    # public package manifest
    Models.btrc                   # source/dependency value types
    Packages.btrc                 # recursive packages, locks, native plans
    NativeImports.btrc            # FeNativeDeclarationImporter (reads headers, dispatches), FeNativeHeaderCodec
    NativeHeaderProcess.btrc      # bounded Unix execution of the SDK reader
    SourceIo.btrc                # bounded UTF-8 filesystem owner
    Stdlib.btrc                   # FeStdlibRepository
    Resolver.btrc                 # FeFrontendResolver; per-file #if conditioning (FeSourceConditionals)
    Visibility.btrc               # ImportVisibilityChecker
    Timing.btrc                   # opt-in compiler phase timings

    native/
      State.btrc                  # NativeBindingState: binding-scoped facts every owner shares
      Types.btrc                  # NativeTypeImporter: type projection and the declaration table
      Callbacks.btrc              # NativeCallbackImporter: callback parameters of functions and methods
      C.btrc                      # CNativeImporter: C declarations, resources, tables; declaration dispatch
      Com.btrc                    # ComNativeImporter
      Cpp.btrc                    # CppNativeImporter
      Java.btrc                   # JavaNativeImporter
      Objc.btrc                   # ObjcNativeImporter

  parser/
    Stage.btrc                    # public package manifest
    Parser.btrc                   # complete stateful Parser
    SourceMacros.btrc            # SourceMacroDefinition

  analyzer/
    Stage.btrc                    # public package manifest
    Analyzer.btrc                 # SemanticAnalyzer composition root
    Models.btrc                   # AnalyzedProgram and semantic indexes
    Declarations.btrc             # DeclarationRegistry
    Types.btrc                    # SemanticTypeSystem
    Expressions.btrc              # ExpressionTypeResolver/private memo state
    Generics.btrc                 # GenericSpecializer
    Operators.btrc                # NumericSemantics, OperatorSemantics
    HostedAbi.btrc               # HostedAbiRepository/provenance
    SourceMacros.btrc            # SourceMacroNamespace
    GPU.btrc                      # GPU semantic owners
    Realtime.btrc                 # transitive realtime-effect proof
    DSP.btrc                      # DspAnalyzer and DspLowerer: @dsp checks and dual lowering
    Reachability.btrc             # conservative stdlib declaration and callable reachability

    ownership/
      Values.btrc                 # ManagedValueSemantics
      Cycles.btrc                 # CycleSemantics

    validation/
      Validator.btrc              # SemanticValidator composition
      Types.btrc                  # TypeValidator
      Constants.btrc              # ConstantValidator
      Names.btrc                  # NameValidator
      Storage.btrc                # StorageValidator
      Ownership.btrc              # OwnershipValidator
      Borrows.btrc                # BorrowValidator
      Calls.btrc                  # CallValidator
      Expressions.btrc            # ExpressionValidator
      ControlFlow.btrc           # ControlFlowValidator, NullableFlow
      Declarations.btrc           # DeclarationValidator

  ir/
    Stage.btrc                    # public IR package manifest
    Model.btrc                    # complete structured IR model
    Emitter.btrc                  # CEmitter only
    RuntimeState.btrc             # runtime state ownership across emitted units

    runtime/
      Catalog.btrc                # RuntimeHelperCatalog/registry
      References.btrc             # RuntimeReferenceCollector

    lowering/
      Context.btrc                # LoweringContext
      Lowerer.btrc                # IRLowerer composition root
      Types.btrc                  # CTypeLowerer
      Declarations.btrc           # DeclarationLowerer
      Generics.btrc               # specialization planning only
      Functions.btrc              # FunctionLowerer
      Statements.btrc             # StatementLowerer
      Exceptions.btrc             # ExceptionLowerer: try, catch, finally, throw
      ControlFlow.btrc            # IRStatementSequence, ControlFlowLowerer
      Expressions.btrc             # ExpressionLowerer
      Calls.btrc                   # CallLowerer, CallTargetResolver
      Callables.btrc               # CallableValueLowerer
      CallableFlow.btrc           # CallableFlowState
      Assignments.btrc             # AssignmentLowerer
      Aggregates.btrc              # AggregateValueLowerer
      Strings.btrc                 # StringLowerer
      Concurrency.btrc             # ConcurrencyLowerer

      ownership/
        Semantics.btrc             # lowering ownership classification
        Operands.btrc              # OwnershipOperandPlanner
        Calls.btrc                 # CallOwnershipLowerer
        Lifetime.btrc              # ManagedLifetimeLowerer
        ManagedTypes.btrc         # ManagedTypeLowerer
        CycleBoundaries.btrc      # CycleBoundaryLowerer

      native/
        Boundary.btrc              # NativeBoundaryLowerer: shared managed/native boundary primitives
        C.btrc                     # CNativeLowerer: C calls, callbacks, resources; contract dispatch
        Com.btrc                   # ComNativeLowerer
        Cpp.btrc                   # CppNativeLowerer
        Java.btrc                  # JavaNativeLowerer
        Objc.btrc                  # ObjcNativeLowerer

    gpu/
      Wgsl.btrc                    # GpuWgslEmitter
      Pipeline.btrc                # GpuLowerer and IRGpuModule construction
      Catalog.btrc                 # GPU value types and catalog selection
      CpuStage.btrc                # GpuCpuStageCEmitter
      Verifier.btrc                # GpuModuleVerifier
      Shaders.btrc                 # shader target selection and payload collection
      Msl.btrc                     # GpuMslEmitter
      Ptx.btrc                     # GpuPtxEmitter
      Spirv.btrc                   # GpuSpirvEmitter
      Dxbc.btrc                    # GpuDxbcEmitter

    optimization/
      ArcElision.btrc              # ArcElisionPass
      Optimizer.btrc               # IROptimizer and reachability
      JavaAdapters.btrc            # JavaAdapterValidator: JNI adapter rule 2
      Loops.btrc                   # ElementAccessors, BoundsCheckVersioning
      Realtime.btrc                # structured-IR realtime backstop
      exceptions/
        Effects.btrc               # ErrorEffectAnalysis: clauses and their least solution
        Guards.btrc                # ErrorGuardPruner: deletion and verification

  tools/
    FrontendMain.btrc             # frontend inspection executable
    LexMain.btrc                  # lexer inspection executable
    ParseMain.btrc                # parser inspection executable
```

`pipeline/Models.btrc` contains mutable option and result transports for one
compilation. Analyzer indexes and shared semantic records belong to
`analyzer/Models.btrc`, while expression-type memo state belongs privately to
`ExpressionTypeResolver` in `analyzer/Expressions.btrc`.
`IRStatementSequence` is a control-flow plan and therefore belongs to
`ir/lowering/ControlFlow.btrc`. `AstCanonicalRenderer` in handwritten
`syntax/Identity.btrc` owns canonical AST formatting; the parse inspection
tool calls that owner, and generated `Node` owns no formatting behavior.
The unified generator check structurally verifies that the handwritten
renderer covers every ASDL constructor and field.

## Native adapter lowering

Both compilers lower foreign-language adapters in `ir/lowering/native/`: one
owner per language and one shared boundary owner, with the same file and class
names (snake_case modules in Python, PascalCase files in btrc):

| Owner | Owns | Retains |
| --- | --- | --- |
| `NativeBoundaryLowerer` | Primitives every language shares: null guards, lexical slot protection, leases, callback thunks, stored callback contexts, unique-resource lifetimes, the resource table | no native owner |
| `ComNativeLowerer` | COM interfaces, QueryInterface, sinks | boundary |
| `CppNativeLowerer` | C++ class adapters and views | boundary |
| `JavaNativeLowerer` | JNI classes, members, generated owners, native-method registration | boundary |
| `ObjcNativeLowerer` | Objective-C adapters, blocks, delegates, actions, instantiated subclasses, globals | boundary |
| `CNativeLowerer` | C call adapters, callbacks, callback and dispatch tables, record and resource results | boundary, COM, Java (and Objective-C in Python) |

The boundary owner is the base of the package and imports no other native
owner. The C owner sits above the others because a C call contract selects
the adapter: `emit_native_adapter`/`emitNativeAdapter` hands a COM sink or a
Java natives registration to that language's owner, and `emit_resource_lifetime`
hands a COM interface to the COM owner. The Python C owner also dispatches the
instantiated Objective-C adapter; the self-hosted `DeclarationLowerer` makes
that call itself, so its C owner does not retain the Objective-C one.

`TranslationUnitLowerer` (Python) and `DeclarationLowerer` (self-hosted) keep
the per-declaration dispatch and retain the C, C++, Java and Objective-C
owners. `FunctionLowerer` owns function, lambda and specialization lowering
only. The self-hosted native owners append includes through
`IRModule.appendPreprocessorDecl` and static functions through
`CTypeLowerer.appendFunction`, which the declaration owner uses too.

## Native declaration import

Both compilers import native declarations in `frontend/native/` under the same
class names (snake_case modules in Python, PascalCase files in btrc). A method
that exists in both compilers has the same owner in both:

| Owner | Owns | Retains |
| --- | --- | --- |
| `NativeBindingState` | The facts one resolution accumulates: the declaration table, layouts, interfaces, and the per-binding manifest facts the owners consume | nothing |
| `NativeTypeImporter` | Type projection for every language (C types, records, enums, call types, the Objective-C object types a record or callback carries), type and declaration identity, the declaration table (`add`, `coalesce`), realtime and resource type checks | state |
| `NativeCallbackImporter` | The callback parameters of a function or method: C function pointers, Objective-C blocks, delegates, actions, control actions and instantiated classes | state, types |
| `ComNativeImporter` | COM interfaces, method statuses, copied outputs, sinks | state, types |
| `CppNativeImporter` | C++ bindings: constants, class owners, value records | state, types |
| `JavaNativeImporter` | Java classes, members, arrays, weak references, native registrations | state, types |
| `ObjcNativeImporter` | Objective-C methods, protocols, error outputs, instantiated subclasses, interface merging, selector storage | state, types, callbacks |
| `CNativeImporter` | C functions, globals, constants, records, resources, callback and dispatch tables, record inputs, outputs and snapshots; the per-declaration dispatch | state, types, callbacks, COM, Objective-C |

`NativeDeclarationImporter` (Python) and `FeNativeDeclarationImporter`
(self-hosted) stay in `frontend/native_imports.py` and
`frontend/NativeImports.btrc`. Each builds the owners, reads the headers and
the Java classes (reader arguments, sessions, the C++ toolchain includes, the
cache identity), sets each binding's facts, calls the owners in order and
checks that every manifest fact was consumed. Neither owns a projection.

The old importer was one recursive owner. Four decisions make the split
acyclic:

- Every method read and wrote the same binding facts, so they live in one
  `NativeBindingState` that each owner retains. It has no behavior beyond the
  self-hosted `fail`, which prefixes a diagnostic with the binding's module.
  Reader plumbing is not binding state and stays on the importer.
- `type` reaches `record`, a record in an Objective-C header projects its
  fields through the Objective-C value mapping, and that mapping calls `type`
  again. The cycle is type projection, so all of it lives in
  `NativeTypeImporter`, together with the Objective-C object type and class
  registration that callback signatures need.
- C++ and C callbacks used the Objective-C scalar mapping. It projects any
  scalar ABI value, so it is `abi_scalar`/`abiScalar` in the type owner. No
  other method changes its name, except that a method another owner calls is
  public: `private` becomes `public` in btrc, and Python drops the leading
  underscore (`_import` becomes `import_declaration`, the self-hosted name).
- One method projects the callback parameters of a C function and of an
  Objective-C method, and it calls the delegate, action and instantiated-class
  projections. In the C owner it would make the Objective-C owner call upward.
  In the Objective-C owner it would give that owner the C function-pointer and
  unregister checks. A binding names all of these in one `callbacks` table, so
  they share one owner, `NativeCallbackImporter`, below both languages.

The C owner sits above COM and Objective-C for the same reason as in lowering:
`import_declaration`/`importDeclaration` dispatches a selected declaration to
the Objective-C owner, and the C dispatch tables and owned outputs use the COM
status checks. Dispatch tables and COM share `dispatch_receiver` and
`owned_output_class`, which therefore live in the type owner.

The Python value types (`NativeCallContract`, `NativeHeaderSource`, the
projection records, `NativeImportError`) moved to `frontend/native/models.py`
so the owners and `native_imports.py` can both import them. The self-hosted
value types were already in `frontend/Models.btrc`. Python's
`_import_java_bindings` and the self-hosted `prepareJavaBinding` and
`completeJavaBindings` read the Java classes and call the Java owner, so they
stay on the importer with the other readers.

Self-host directories improve ownership and navigation but do not create a
language namespace. Public class names therefore remain globally unique, and
each stage manifest records an intentional import order without owning behavior.

## Shared specifications and runtime

```text
src/language/
  grammar.ebnf
  ast.asdl
  native_abi.asdl                 # native-header semantic data schema
  hosted_abi.toml
  intrinsic_effects.toml          # compiler-intrinsic realtime effects and C callees
  package-manifest.md             # package manifest, lock and native link-plan contract

src/runtime/core/
  manifest.toml
  btrc_rt.h
  btrc_gpu_backend_defaults.h
  core.c
  cycles.c
  mutex.c
  os.c
  process.c
  strings.c
  threads.c
  errors.c
  gpu.c

src/compiler/codegen/
  __init__.py
  main.py
  asdl.py
  ast.py
  builtins.py
  gpu.py
  hosted_abi.py
  intrinsic_effects.py
  manifest_fields.py
  runtime.py
  stdlib_symbols.py
  textmate.py
  verification.py
  vocabulary.py
  wayland_keysym.py
```

`src/runtime/core/manifest.toml` owns helper names, dependencies, headers,
error and realtime effects, feature flags, source markers and catalog order.
Its nine C assets are `core.c`, `cycles.c`, `errors.c`, `gpu.c`, `mutex.c`,
`os.c`, `process.c`, `strings.c` and `threads.c`. Both compilers materialize helpers
from these assets. `errors.c` owns thread-local exception state.

`src/language/hosted_abi.toml` owns hosted signatures, lifetime and realtime effects, names,
platform subsets, runtime-adopting metadata, and provenance markers. Its
per-target availability tables are factored by OS family
([`hosted-abi-families.md`](hosted-abi-families.md)); the generated modules
carry the family and target rows, and each compiler's `HostedAbiRepository`
expands a row along its family chain. The owned names are likewise not
spelled: each owner takes the union of the four hosted namespaces. Generated
Python rows use immutable value types. Generated btrc rows expose public fields
required by the language and consumers treat them as read-only by convention.
`src/language/intrinsic_effects.toml` owns the realtime effect and emitted C
callee of each compiler-intrinsic method and feeds the runtime catalogs.
Generated modules contain data/schema declarations; the one exception is the
self-hosted `Node.btrc`, whose lazily allocated list fields
(`BtrcAstRenderer._LAZY_LIST_FIELDS` in `src/compiler/codegen/ast.py`, each
validated against the ASDL list fields) carry generated `name()` readers and
`nameMut()` mutators that own that storage only. Retained repositories own
indexing and queries.

The unified generator produces exactly these data files:

```text
src/compiler/python/runtime/generated.py
src/compiler/btrc/generated/runtime/Catalog.btrc
src/compiler/python/syntax/ast/generated.py
src/compiler/btrc/generated/ast/Node.btrc
src/compiler/python/abi/generated.py
src/compiler/btrc/generated/hosted_abi/Tables.btrc
src/compiler/python/abi/native_generated.py
src/compiler/btrc/generated/native_abi/Models.btrc
src/devex/lsp/catalog/generated.py
src/devex/vscode/config/grammar.json
src/stdlib/btrc.symbols
```

`src/stdlib/btrc.symbols` is the root-stdlib symbol index (symbol to defining
module) that `StdlibSymbolIndex` in `frontend/symbol_index.py` reads; it is
rendered by `src/compiler/codegen/stdlib_symbols.py`.

`src/devex/vscode/config/grammar.json` is the VS Code TextMate grammar.
`vocabulary.py` reads every keyword, operator, annotation, contextual word and
literal pattern from `grammar.ebnf`, with an editor role taken from the
productions that use it, and `textmate.py` renders the grammar around them.

## Exact developer-experience destination

```text
src/devex/
  __init__.py

  lsp/
    __init__.py
    __main__.py

    protocol/
      __init__.py
      server.py                   # BtrcLanguageServer

    analysis/
      __init__.py
      document.py                 # DocumentAnalysis/Analyzer/Text
      resolution.py               # SemanticResolver/LexicalScopeIndex

    catalog/
      __init__.py
      builtins.py                 # BuiltinCatalog
      generated.py                # generated builtin data only

    workspace/
      __init__.py
      units.py                    # FileUnit/dependency model
      cache.py                    # Workspace/Unit/Package caches
      workspace.py                # Workspace composition owner
      documentation.py            # DocBlock/UnitDocumentation/DocumentationIndex

    features/
      __init__.py
      completion.py               # CompletionProvider
      signature_help.py           # SignatureHelpProvider
      navigation.py               # NavigationProvider/indexes
      hover.py                    # HoverProvider
      semantic_tokens.py          # SemanticTokenProvider
      symbols.py                  # SymbolProvider
      code_actions.py             # CodeActionProvider
      formatting.py               # FormattingProvider

  debug/
    __init__.py
    __main__.py

    protocol/
      __init__.py
      adapter.py                  # BtrcDebugAdapter/ProcessEventLoop
      transport.py                # DapReader/DapWriter

    toolchain/
      __init__.py
      build.py                    # LaunchConfig/ProgramBuilder/Artifact

    backend/
      __init__.py
      lldb.py                     # LldbSession/LLDB translations
      values.py                   # BtrcValuePresenter

    runtime/
      __init__.py
      bootstrap.py                # LldbBootstrap

  vscode/
    .vscodeignore
    package.json
    package-lock.json
    tsconfig.json

    assets/
      btrc.png

    config/
      language.json
      grammar.json               # generated from grammar.ebnf

    src/
      extension.ts               # thin activate/deactivate entry point

      application/
        controller.ts            # ExtensionController

      language_server/
        launcher.ts              # LanguageServerLaunchResolver
        session.ts               # LanguageServerSession
        target.ts                # TargetSetting
        formatting.ts            # FormatDocumentCommand

      debugger/
        launcher.ts              # DebugLaunchResolver/provider/factory

      runtime/
        process.ts               # HostRuntime/ProcessTree
        python.ts                # PythonRuntimeProbe

    packaging/
      bundle.py                  # ExtensionBundler
      prepare.js                 # thin packaging entry point
```

Build payloads live only under `build/devex/vscode/`, and the packaged VSIX
lives at `dist/btrc.vsix`. Source directories never contain compiled output,
bundled payloads, dependency installs, Python bytecode, or test caches.

## Verification

### Mapping the two architecture contracts

This section is the shared change guide for
[issue 14](https://github.com/schiffy91/btrc/issues/14). The invariants above
are common to both compilers; their concrete owner graphs are language-specific.
The reference compiler's
[`test_lowering_architecture.py`](../../src/tests/python/test_lowering_architecture.py)
checks the lowering package, while the self-hosted compiler's
[`test_compiler_structure_contract.py`](../../src/tests/btrc/test_compiler_structure_contract.py)
checks the whole compiler. Python's whole-tree inventory and module-scope
behavior are checked separately by
[`test_python_compiler_structure.py`](../../src/tests/python/test_python_compiler_structure.py).
Use the following mapping when changing an owner; a passing check on one side
does not stand in for the other side's check.

| Shared rule | Reference compiler check / policy | Self-hosted compiler check / policy |
| --- | --- | --- |
| Exact tree and meaningful file owner | Whole-tree inventory reads this document; lowering uses `OWNER_MODULES` and `EXPECTED_FILES`. `test_production_lowering_behavior_is_class_owned` rejects loose behavior. | `EXPECTED_BTRC_FILES`, `REQUIRED_OWNER_BY_PATH`, `test_every_unit_parses_and_behavior_files_have_complete_owners`, and the explicit top-level process-entry check. |
| Concrete imports with no cycles or facades | `EXPECTED_INTERNAL_IMPORTS` pins every lowering import, including method-local and `TYPE_CHECKING` imports. `test_full_internal_import_graph_is_exact_and_acyclic` and the concrete-owner import check enforce it. | `test_imports_resolve_form_a_dag_and_reach_every_unit` derives the graph from source and requires every unit to be reachable from `PUBLIC_ENTRY_POINTS`. `STAGE_MANIFESTS` contain imports only; textual source inclusion is rejected. |
| Narrow constructor dependencies | `test_owner_constructors_are_explicit_and_concrete` requires typed non-variadic parameters, rejects `Any`, `object` and callable bags, and permits generated dataclass constructors. | Typed BTRC declarations are parsed; owner and retained-field checks enforce placement and dependency direction. There is no equivalent Python annotation or dataclass requirement. |
| Retained collaborators form a DAG without composition-root leaks | `EXPECTED_PRIMARY_RETAINED` pins the primary-owner edges; the retained graph check also rejects every nontrivial owner SCC. `test_collaborators_are_retained_once_without_late_binders_or_locators` checks initialization and service location. | `test_retained_collaborators_form_a_dag_without_composition_root_leaks` derives retained edges, rejects cycles and retained `IRLowerer`, `SemanticAnalyzer` or `Compiler` roots, and checks the compiler-to-pipeline edge. |
| Mutable context carries state rather than services | `test_lowering_session_is_state_only` requires a `LoweringSession` dataclass with declared state fields, no undeclared writes, and no collaborator or forbidden service fields. | The retained-graph check rejects service-shaped fields in `LoweringContext` and `SemanticValidationState`; these are BTRC classes, not dataclasses. |
| Catalogs belong to concrete query owners | `test_runtime_helper_selection_is_owned_per_lowering_session` checks a fresh `RuntimeHelperSelection` supplied by the catalog; session state does not become a service locator. | `test_hosted_abi_is_pipeline_owned_and_injected_only_into_query_owners` pins the allowed hosted-ABI holders and one pipeline construction, and rejects lookup through analyzed/state objects. This is an additional self-hosted constraint, not the same catalog test under another name. |
| Lowering emits raw structured IR before later passes | `test_raw_ir_lowering_has_no_optimizer_or_verifier_dependency` checks the lowering composition and translation-unit owners. | `test_pipeline_exposes_the_six_stage_ir_boundary_explicitly` checks pipeline ordering and the explicit lowerer/optimizer/emitter boundary. |

For a new lowering owner, make one architecture decision here, then apply its
language-specific consequences in the same change:

1. Name the responsibility and its state/dependencies. Prefer an existing owner
   unless the new responsibility has an independent invariant and API. Update
   this document's affected inventory and any normative count in AGENTS.md.
2. On Python, update `OWNER_MODULES`, the exact import graph and the exact primary
   retained graph when those facts change. A new whole-compiler file also changes
   the inventory count in `test_python_compiler_structure.py`. A value-only
   context must remain a dataclass with declared fields; do not add a service
   there merely to avoid threading a constructor argument.
3. On BTRC, update `EXPECTED_BTRC_FILES` and `REQUIRED_OWNER_BY_PATH` for a new
   behavior owner. Make it reachable through concrete imports. Update manifests
   or entry-point sets only if its role actually requires that. The import and
   retained graphs are derived, so there is no second expected edge table to
   maintain. Hosted-ABI access additionally requires a real query, explicit
   injection and an entry in that check's allowed-holder set; a new lowerer does
   not automatically need it.
4. Review the corresponding owner on the other compiler even when no file is
   added there. Record why the same semantic change fits its existing owner or
   needs a different split. Keep naming conventions and structured IR intact;
   do not force a one-to-one file or class layout.
5. Run all three structural suites named above, then the affected behavior and
   parity suites. An intentional graph change must be explained before updating
   an expected set; adding an edge until a test passes is not architecture review.

This mapping documents the deliberately different checks rather than generating
both graphs from a new schema. Future common rules are specified in this section
and linked to both enforcement sites; source-language details stay with the
suite that can inspect them accurately.

### Required gates

The architecture destination is established, so every gate applies to claimed
behavior. Structural checks still matter — exact-tree and stale-path audits,
generated-source checks, AST/parse/import checks, dependency/SCC and
loose-behavior audits, and `git diff --check` — but they are a first pass, not
a substitute for behavior, parity, corpus, and bootstrap runs. Run the gates
covering what you touched, and finish on the full matrix in `AGENTS.md`: the
full corpus, strict GCC/Clang C11 matrix, generated-source verification,
bootstrap fixed point, LSP/debugger suites, extension packaging, lint, and
format checks. No failure may be dismissed as pre-existing.

## Definition of done

- The exact trees above exist and obsolete paths are absent.
- Both compilers expose one application API and six explicit stage owners.
- Analyzer and IR behavior use composition rather than mixins or service
  location; production behavior has a real owner.
- Runtime and hosted-ABI data come only from their shared specifications.
- Python/self-host tokens, AST, IR, optimized IR, diagnostics, emitted C,
  runtime metadata, runtime behavior, and bootstrap output satisfy the
  bit-perfect completion gates.

The M6a artifact-hashing work adds `cli/MacOSMain.btrc` as an explicit host
composition root, taking the self-host inventory from 98 to 99 files. The
portable Unix entry and cross-release C remain SDK-independent; the native
macOS entry supplies a managed digest provider to the existing cache owner.
No compiler stage, lowering path or native ownership model is duplicated.

Module units (PLAN.md M11a) add one owner to each compiler:
`application/modules.py` (`ModuleUnitCompiler`) and
`pipeline/ModuleUnits.btrc` (`ModuleUnitCompiler`). Each orchestrates
per-group lowering, the shared declaration closure, cross-unit program facts
and record reuse using the existing stage owners; neither implements a second
semantic pipeline. The self-host inventory is therefore 100 files.

The btrc ASDL schema owner and its dump and generation commands
(`tools/ast/`) were removed in Stage 4 (btrc-D065), taking the inventory to 97.
No test ran them, and the generator no longer reproduced `Node.btrc`'s lazy
list storage; `src/compiler/codegen/ast.py` is the one AST generator, and
`compiler_codegen check` keeps both catalogs byte-identical to it.

Checkpoint 2 moved the native adapter lowering out of the Python
`FunctionLowerer` and the self-hosted `DeclarationLowerer` into
`ir/lowering/native/` ("Native adapter lowering" above): seven Python files
and six `.btrc` files, taking the inventories to 96 and 103. The move changed
owners and receivers only; emitted C is unchanged.

Precompiled package archives (`--build-package`, `--package-archive`) add
`artifacts/PackageArchive.btrc`, the mirror of `artifacts/package_archive.py`
under the same three class names, taking the inventory to 104. The application
side mirrors `application/pipeline.py`: `IBtrccPackageArchive` in
`pipeline/Models.btrc` is the persistence port, and `StdlibArchiveAdapter`
(archive shaping only; the stdlib archive itself is not ported) and
`PackageArchiveAdapter` sit beside `CompilerPipeline`. The repository
publishes through `IArtifactPublisher`, which `BtrccArtifactPublisher` in the
CLI owner file satisfies with the existing regular-file transaction. The
process composition root injects the repository, stamped with the compiler
build identity the module cache already shares between the two compilers.

The error-return exceptions work (`error-return-exceptions.md`, step 3) moved
the Python optimizer from `ir/optimizer.py` to `ir/optimization/optimizer.py`,
the mirror of `ir/optimization/Optimizer.btrc`, and added the package's
`__init__.py`, taking the Python inventory to 97. Both `IROptimizer.optimize`
methods run one normative order: realtime verification, function and global
reachability with GPU kernels, the program facts that edit surviving bodies,
extern and type-declaration pruning, parameter and name normalization, then
runtime helper materialization and headers. The self-hosted
`eliminateUnreachable` was split so extern and type pruning runs fourth in
both; each structure test pins the order.

Step 4 of the same work installs every cycle boundary in Stage 4 in both
compilers. `CycleReturnBoundaryLowerer` (`ir/lowering/ownership.py`,
`ir/lowering/ownership/CycleBoundaries.btrc`) owns the return shape for a
public collection method's batched release boundary and for a program entry,
whose drain is the helper `__btrc_program_cycle_boundary`. Stage 5 installs
nothing: it deletes a program entry's drains when the program releases no
cyclable value, and `IRFunctionDef.requires_cycle_boundary` is gone.

Step 7 adds the Stage 5 package `ir/optimization/exceptions/` to both
compilers, three Python files and two `.btrc` files, taking the inventories to
100 and 106. `ErrorEffectAnalysis` reads the guards Stage 4 placed back as
error edges, builds Horn clauses over the atoms `T:f`, `L:f#k`, `I:d`, `R` and
`E`, and solves them by unit propagation. `ErrorGuardPruner` deletes what the
solution proves dead and verifies the rest; it rewrites no expression and
creates no name. Both `IROptimizer.optimize` methods run the package third,
after reachability and before the program entries' cycle drains are deleted.
Both compilers print the true atoms other than `L`, sorted bytewise, when
invoked with `--emit-error-effects`.

Step 8 extracts `ir/lowering/Exceptions.btrc` from `Statements.btrc`, taking
the self-hosted inventory to 107, so that it mirrors `ir/lowering/exceptions.py`.
`ExceptionLowerer` owns `throw`, `try`, `catch` and `finally` lowering, the
lexical cleanup and return-through-finally slots, the escape scans, the try jump
frames and their stack. `StatementLowerer` keeps statement recursion and the
`return`, `break` and `continue` lowering a `finally` dispatches to; it hands
itself to `lowerTryCatch` as the `ITryBodyLowering` the bodies are lowered
through, which keeps the import graph acyclic. The move changes no emitted C.

The JNI adapter verifier lives in `ir/optimization/JavaAdapters.btrc`.
Generated address-taken callbacks use foreign-entry thunks. Native adapters
park an existing error while they run their own cleanup. Lexical cleanup pads
release each frame's owned slots in reverse declaration order.

Checkpoint 2 also split the native declaration importers into
`frontend/native/` ("Native declaration import" above): ten Python files and
eight `.btrc` files, which with the error-return steps above take the
inventories to 110 and 116. Method bodies moved unchanged apart from
receivers, state access and the `abi_scalar` rename.

`BtrccOutput` moves from `cli/Driver.btrc` to `cli/Output.btrc`, taking the
self-hosted inventory to 117. It is the checked process output the driver and
the inspection tools share, and it depends on nothing else of the driver, so
`tools/LexMain.btrc` and `tools/ParseMain.btrc` import it alone instead of the
whole compiler behind `cli/Driver.btrc`. `tools/FrontendMain.btrc` keeps the
driver import for its runtime data paths. The move changes no emitted C.
