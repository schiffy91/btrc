"""Unit tests for the IR optimizer (dead-function + dead-helper elimination)."""

from src.compiler.python.ir.nodes import (
    CType,
    IRBlock,
    IRCall,
    IRCast,
    IRExprStmt,
    IRFunctionDecl,
    IRFunctionDef,
    IRFunctionRef,
    IRGlobalDecl,
    IRGoto,
    IRGpuEntry,
    IRGpuFunction,
    IRGpuModule,
    IRGpuType,
    IRHelperDecl,
    IRInclude,
    IRLabel,
    IRLiteral,
    IRMacroDef,
    IRModule,
    IRObjectiveCBlock,
    IRObjectiveCClass,
    IRObjectiveCMethod,
    IRParam,
    IRReturn,
    IRStructDef,
    IRStructField,
    IRTaggedUnionDef,
    IRTaggedUnionVariant,
    IRTypedefDef,
    IRVar,
    IRVarDecl,
)
from src.compiler.python.ir.optimization.optimizer import IROptimizer
from src.compiler.python.runtime.catalog import RuntimeHelperCatalog


def _fn(name, body_stmts=None):
    return IRFunctionDef(
        name=name,
        return_type=CType(text="void"),
        params=[],
        body=IRBlock(stmts=body_stmts or []),
    )


def _decl(name, return_type="void"):
    return IRFunctionDecl(
        name=name,
        return_type=CType(text=return_type),
    )


def test_removes_unreferenced_function():
    main = _fn("main", [IRExprStmt(expr=IRCall(callee="used_fn", args=[]))])
    used = _fn("used_fn")
    dead = _fn("dead_fn")
    m = IRModule(
        function_defs=[main, used, dead],
        function_decls=[
            _decl("main"),
            _decl("used_fn"),
            _decl("dead_fn"),
        ],
    )
    IROptimizer(m).optimize()
    names = {f.name for f in m.function_defs}
    assert "main" in names
    assert "used_fn" in names
    assert "dead_fn" not in names
    # the dead function's forward declaration is pruned; the live one's remains
    assert "dead_fn" not in {decl.name for decl in m.function_decls}
    assert "used_fn" in {decl.name for decl in m.function_decls}


def test_native_methods_root_c_dependencies_without_c_entrypoints():
    context = IRObjectiveCClass(
        "NativeContext",
        "NSObject",
        [IRStructField(CType("ContextState"), "state")],
        [
            IRObjectiveCMethod(
                "dealloc",
                CType("void"),
                [],
                IRBlock(
                    [
                        IRExprStmt(IRCall("releaseContext", [IRVar("generation")])),
                        IRExprStmt(IRCall("nativeReleased")),
                        IRExprStmt(IRCall("__btrc_arc_thread_state_cleanup")),
                        IRExprStmt(IRVar("nativeSurface__gpu")),
                    ]
                ),
            ),
        ],
    )
    module = IRModule(
        language="objective-c",
        gpu_module=IRGpuModule(
            entries=[
                IRGpuEntry(name=name, c_name=f"{name}__gpu", function_index=i)
                for i, name in enumerate(("nativeSurface", "unusedSurface"))
            ],
            functions=[
                IRGpuFunction(name=name, return_type=IRGpuType()) for name in ("nativeSurface", "unusedSurface")
            ],
        ),
        objective_c_classes=[context],
        typedef_defs=[IRTypedefDef(CType("int"), "ContextState"), IRTypedefDef(CType("int"), "DeadState")],
        global_decls=[IRGlobalDecl(CType("int"), "generation"), IRGlobalDecl(CType("int"), "dead")],
        function_decls=[_decl("releaseContext"), _decl("nativeReleased"), _decl("unusedExternal")],
        function_defs=[
            _fn("releaseContext", [IRExprStmt(IRCall("transitive"))]),
            _fn("transitive"),
            _fn("unreachable"),
        ],
    )
    IROptimizer(module).optimize()
    assert {value.name for value in module.function_defs} == {"releaseContext", "transitive"}
    assert {value.name for value in module.function_decls} == {"releaseContext", "nativeReleased"}
    assert [value.name for value in module.global_decls] == ["generation"]
    assert [value.name for value in module.typedef_defs] == ["ContextState"]
    assert "__btrc_arc_thread_state_cleanup" in {value.name for value in module.helper_decls}
    assert module.objective_c_classes == [context]
    assert [value.name for value in module.gpu_module.entries] == ["nativeSurface"]


def test_sole_entry_point_survives_normal_reachability():
    module = IRModule(function_defs=[_fn("main")])

    IROptimizer(module).optimize()

    assert [function.name for function in module.function_defs] == ["main"]


def test_native_block_keeps_signature_types_and_captured_dependencies():
    block = IRObjectiveCBlock(
        CType("int"),
        [IRParam(CType("Payload*"), "value")],
        IRBlock([IRExprStmt(IRVar("value")), IRReturn(IRCall("transform", [IRVar("capture")]))]),
    )
    module = IRModule(
        language="objective-c",
        function_defs=[
            _fn("main", [IRExprStmt(block)]),
            IRFunctionDef(
                "transform", CType("int"), [IRParam(CType("int"), "bias")], IRBlock([IRReturn(IRVar("bias"))])
            ),
            _fn("unused"),
        ],
        global_decls=[
            IRGlobalDecl(CType("int"), "capture", IRLiteral("7")),
            IRGlobalDecl(CType("int"), "unused", IRLiteral("9")),
        ],
        struct_defs=[
            IRStructDef("Payload", [IRStructField(CType("int"), "number")]),
            IRStructDef("Unused", [IRStructField(CType("int"), "number")]),
        ],
    )

    IROptimizer(module).optimize()

    assert {function.name for function in module.function_defs} == {"main", "transform"}
    assert {declaration.name for declaration in module.global_decls} == {"capture"}
    assert {declaration.name for declaration in module.struct_defs} == {"Payload"}


def test_native_ownership_casts_keep_effectful_global_initializers():
    module = IRModule(
        language="objective-c",
        function_defs=[_fn("main")],
        global_decls=[
            IRGlobalDecl(
                c_type=CType("void*"),
                name=operation,
                is_static=True,
                init=IRCast(CType("void*"), IRLiteral("0"), bridge=operation),
            )
            for operation in ("borrow", "retain", "transfer")
        ],
    )
    IROptimizer(module).optimize()
    assert {declaration.name for declaration in module.global_decls} == {"retain", "transfer"}


def test_sole_non_entry_function_is_removed():
    module = IRModule(
        function_defs=[_fn("orphan")],
        function_decls=[_decl("orphan")],
    )

    IROptimizer(module).optimize()

    assert module.function_defs == []
    assert module.function_decls == []


def test_string_literal_payload_does_not_root_function():
    module = IRModule(
        function_defs=[
            _fn("main", [IRExprStmt(expr=IRLiteral(text='"dead_fn"'))]),
            _fn("dead_fn"),
        ]
    )

    IROptimizer(module).optimize()

    assert [function.name for function in module.function_defs] == ["main"]


def test_keeps_function_referenced_in_macro_replacement():
    m = IRModule(
        function_defs=[_fn("main"), _fn("callback_fn")],
        preprocessor_decls=[IRMacroDef(name="CALLBACK", replacement="&callback_fn")],
    )
    IROptimizer(m).optimize()
    assert {f.name for f in m.function_defs} == {"main", "callback_fn"}


def test_keeps_thread_entry_referenced_by_structured_helper_call():
    body = [
        IRExprStmt(
            expr=IRCall(
                callee="__btrc_thread_spawn",
                args=[
                    IRCast(
                        target_type=CType(text="void*(*)(void*)"),
                        expr=IRFunctionRef(name="worker_fn"),
                    ),
                    IRLiteral(text="NULL"),
                ],
                helper_ref="__btrc_thread_spawn",
            )
        )
    ]
    m = IRModule(function_defs=[_fn("main", body), _fn("worker_fn")])
    IROptimizer(m).optimize()
    assert {f.name for f in m.function_defs} == {"main", "worker_fn"}


def test_keeps_address_taken_function():
    body = [IRExprStmt(expr=IRFunctionRef(name="handler_fn"))]
    m = IRModule(function_defs=[_fn("main", body), _fn("handler_fn")])
    IROptimizer(m).optimize()
    assert "handler_fn" in {f.name for f in m.function_defs}


def test_local_value_with_function_name_does_not_keep_function():
    module = IRModule(
        function_defs=[
            _fn("main", [IRExprStmt(expr=IRVar(name="shadowed"))]),
            _fn("shadowed"),
        ]
    )

    IROptimizer(module).optimize()

    assert [function.name for function in module.function_defs] == ["main"]


def test_substring_name_not_spuriously_kept():
    """A dead `foo` must be dropped even when a live `foobar` is referenced.

    The raw-text scan matches whole identifiers only — `foo` appearing as a
    substring of `foobar` no longer keeps the dead `foo` alive. `foobar` is
    referenced in a macro replacement, so it survives.
    """
    m = IRModule(
        function_defs=[_fn("main"), _fn("foo"), _fn("foobar")],
        preprocessor_decls=[IRMacroDef(name="CALLBACK", replacement="&foobar")],
    )
    IROptimizer(m).optimize()
    names = {f.name for f in m.function_defs}
    assert "main" in names
    assert "foobar" in names  # whole-word reference keeps it
    assert "foo" not in names  # substring of `foobar` must NOT keep it


def test_whole_word_reference_in_macro_replacement_still_kept():
    """The fix stays conservative: a real identifier reference is still kept."""
    m = IRModule(
        function_defs=[_fn("main"), _fn("foo"), _fn("foobar")],
        preprocessor_decls=[IRMacroDef(name="CALLBACKS", replacement="&foo, &foobar")],
    )
    IROptimizer(m).optimize()
    names = {f.name for f in m.function_defs}
    assert {"main", "foo", "foobar"} <= names


def test_externally_visible_global_initializer_roots_referenced_function():
    module = IRModule(
        function_defs=[_fn("main"), _fn("callback"), _fn("dead")],
        global_decls=[
            IRGlobalDecl(
                c_type=CType(text="void (*)(void)"),
                name="callback_slot",
                init=IRFunctionRef(name="callback"),
                is_static=False,
            )
        ],
    )

    IROptimizer(module).optimize()

    assert {function.name for function in module.function_defs} == {
        "main",
        "callback",
    }


def test_typed_global_keeps_its_struct_definition():
    module = IRModule(
        function_defs=[_fn("main")],
        struct_defs=[IRStructDef(name="Live"), IRStructDef(name="Dead")],
        global_decls=[
            IRGlobalDecl(
                c_type=CType(text="Live*"),
                name="live_global",
                is_static=False,
            )
        ],
    )

    IROptimizer(module).optimize()

    assert [struct.name for struct in module.struct_defs] == ["Live"]


def test_typed_top_level_declarations_keep_referenced_structs():
    module = IRModule(
        function_defs=[_fn("main")],
        struct_defs=[
            IRStructDef(name="Aliased"),
            IRStructDef(name="Payload"),
            IRStructDef(name="Dead"),
        ],
        typedef_defs=[
            IRTypedefDef(
                target_type=CType(text="Aliased*"),
                name="Alias",
            )
        ],
        tagged_union_defs=[
            IRTaggedUnionDef(
                name="Value",
                tag_type=CType(text="int"),
                variants=[
                    IRTaggedUnionVariant(
                        name="payload",
                        fields=[
                            IRStructField(
                                c_type=CType(text="Payload*"),
                                name="value",
                            )
                        ],
                    )
                ],
            )
        ],
        global_decls=[
            IRGlobalDecl(
                c_type=CType(text="Alias"),
                name="alias_value",
                is_static=False,
            ),
            IRGlobalDecl(
                c_type=CType(text="Value"),
                name="tagged_value",
                is_static=False,
            ),
        ],
    )

    IROptimizer(module).optimize()

    assert [struct.name for struct in module.struct_defs] == [
        "Aliased",
        "Payload",
    ]


def test_literal_and_value_names_do_not_keep_dead_structs():
    module = IRModule(
        function_defs=[
            _fn(
                "main",
                [
                    IRExprStmt(expr=IRLiteral(text='"DeadType"')),
                    IRExprStmt(expr=IRVar(name="AlsoDead")),
                ],
            )
        ],
        struct_defs=[
            IRStructDef(name="DeadType"),
            IRStructDef(name="AlsoDead"),
        ],
    )

    IROptimizer(module).optimize()

    assert module.struct_defs == []


def test_single_unreferenced_struct_is_eliminated():
    module = IRModule(
        function_defs=[_fn("main")],
        struct_defs=[IRStructDef(name="OnlyDeadType")],
    )

    IROptimizer(module).optimize()

    assert module.struct_defs == []


def test_typed_global_initializer_keeps_extern_declaration():
    module = IRModule(
        function_defs=[_fn("main")],
        function_decls=[
            _decl("main"),
            _decl("live_extern", "int"),
            _decl("dead_extern", "int"),
        ],
        global_decls=[
            IRGlobalDecl(
                c_type=CType(text="int"),
                name="external_value",
                init=IRCall(callee="live_extern", args=[]),
            )
        ],
    )

    IROptimizer(module).optimize()

    assert "live_extern" in {decl.name for decl in module.function_decls}
    assert "dead_extern" not in {decl.name for decl in module.function_decls}


def test_helper_dependencies_are_helper_names_not_categories():
    base = IRHelperDecl(
        category="types",
        name="base_types",
        c_source="typedef int helper_value;",
    )
    consumer = IRHelperDecl(
        category="consumer",
        name="consumer_helper",
        c_source="static helper_value consume(void) { return 0; }",
        depends_on=["base_types"],
    )
    dead = IRHelperDecl(
        category="dead",
        name="dead_helper",
        c_source="static void unused(void) {}",
    )
    module = IRModule(
        function_defs=[
            _fn(
                "main",
                [
                    IRExprStmt(
                        expr=IRCall(
                            callee="consumer_helper",
                            helper_ref="consumer_helper",
                        )
                    )
                ],
            )
        ],
        helper_decls=[base, consumer, dead],
    )

    IROptimizer(module).optimize()

    assert [helper.name for helper in module.helper_decls] == [
        "base_types",
        "consumer_helper",
    ]


def test_helper_names_in_comments_and_literals_do_not_create_dependencies():
    live = IRHelperDecl(
        category="live",
        name="live_helper",
        c_source=(
            "static void live_helper(void) {\n"
            "    /* dead_helper is explanatory prose. */\n"
            '    const char* text = "dead_helper";\n'
            "    const char marker = 'd';\n"
            "    (void)text; (void)marker;\n"
            "}"
        ),
    )
    dead = IRHelperDecl(
        category="dead",
        name="dead_helper",
        c_source="static void dead_helper(void) {}",
    )
    module = IRModule(
        function_defs=[
            _fn(
                "main",
                [IRExprStmt(expr=IRCall(callee="live_helper", helper_ref="live_helper"))],
            )
        ],
        helper_decls=[live, dead],
    )

    IROptimizer(module).optimize()

    assert [helper.name for helper in module.helper_decls] == ["live_helper"]


def test_helper_used_as_function_pointer_survives_elimination():
    callback = IRHelperDecl(
        category="callbacks",
        name="cleanup_callback",
        c_source="static void cleanup_callback(void* value) { (void)value; }",
    )
    module = IRModule(
        function_defs=[
            _fn(
                "main",
                [IRExprStmt(expr=IRFunctionRef(name="cleanup_callback"))],
            )
        ],
        helper_decls=[callback],
    )

    IROptimizer(module).optimize()

    assert [helper.name for helper in module.helper_decls] == ["cleanup_callback"]


def test_typed_global_initializer_keeps_helper_dependency_closure():
    base = IRHelperDecl(
        category="types",
        name="base_types",
        c_source="typedef int helper_value;",
    )
    consumer = IRHelperDecl(
        category="consumer",
        name="consumer_helper",
        c_source="static helper_value consume(void) { return 0; }",
        depends_on=["base_types"],
    )
    module = IRModule(
        function_defs=[_fn("main")],
        global_decls=[
            IRGlobalDecl(
                c_type=CType(text="int"),
                name="global_value",
                init=IRCall(
                    callee="consumer_helper",
                    helper_ref="consumer_helper",
                ),
            )
        ],
        helper_decls=[base, consumer],
    )

    IROptimizer(module).optimize()

    assert [helper.name for helper in module.helper_decls] == [
        "base_types",
        "consumer_helper",
    ]


def test_structured_runtime_call_rematerializes_catalog_closure_without_dce():
    module = IRModule(
        function_defs=[
            _fn(
                "archive_entry",
                [IRExprStmt(expr=IRCall(callee="__btrc_close_descriptors_except"))],
            )
        ]
    )

    IROptimizer(module, dce=False).optimize()

    names = [helper.name for helper in module.helper_decls]
    assert names.index("__btrc_close_descriptors_from") < names.index("__btrc_close_descriptors_except")
    assert IRInclude(header="errno.h") in module.preprocessor_decls
    assert IRInclude(header="unistd.h") in module.preprocessor_decls


def test_live_runtime_object_reference_rematerializes_catalog_provider():
    module = IRModule(
        function_defs=[
            _fn(
                "main",
                [IRExprStmt(expr=IRVar(name="__btrc_mutex_arc_descriptor"))],
            )
        ]
    )

    IROptimizer(module).optimize()

    assert "__btrc_mutex_arc_type" in {helper.name for helper in module.helper_decls}


def test_dead_runtime_object_reference_does_not_retain_catalog_provider():
    catalog = RuntimeHelperCatalog()
    module = IRModule(
        helper_decls=[IRHelperDecl.from_runtime(catalog.definition("__btrc_mutex_arc_type"))],
        function_defs=[
            _fn("main"),
            _fn(
                "dead",
                [IRExprStmt(expr=IRVar(name="__btrc_mutex_arc_descriptor"))],
            ),
        ],
    )

    IROptimizer(module, runtime_catalog=catalog).optimize()

    assert [function.name for function in module.function_defs] == ["main"]
    assert "__btrc_mutex_arc_type" not in {helper.name for helper in module.helper_decls}


def test_adapters_are_ordered_and_numbered_by_first_use():
    """A family follows the first function that names each member, not creation order."""
    take_late = _fn("__btrc_mutex_value_access_1")
    take_early = _fn("__btrc_mutex_value_access_7")
    main = _fn(
        "main",
        [
            IRExprStmt(expr=IRCall(callee="first", args=[])),
            IRExprStmt(expr=IRCall(callee="second", args=[])),
        ],
    )
    first = _fn("first", [IRExprStmt(expr=IRFunctionRef(name="__btrc_mutex_value_access_7"))])
    second = _fn("second", [IRExprStmt(expr=IRFunctionRef(name="__btrc_mutex_value_access_1"))])
    module = IRModule(function_defs=[take_late, take_early, main, first, second])

    IROptimizer(module).optimize()

    names = [function.name for function in module.function_defs]
    assert names[:2] == ["__btrc_mutex_value_access_1", "__btrc_mutex_value_access_2"]
    assert module.function_defs[0] is take_early
    assert module.function_defs[1] is take_late
    assert first.body.stmts[0].expr.name == "__btrc_mutex_value_access_1"
    assert second.body.stmts[0].expr.name == "__btrc_mutex_value_access_2"


def test_adapter_positions_are_filled_family_by_family():
    """Interleaved families settle into the family order, keeping their positions."""
    take = _fn("__btrc_mutex_value_access_3")
    access = _fn("__btrc_arc_slot_access_2")
    main = _fn(
        "main",
        [
            IRExprStmt(expr=IRFunctionRef(name="__btrc_mutex_value_access_3")),
            IRExprStmt(expr=IRFunctionRef(name="__btrc_arc_slot_access_2")),
        ],
    )
    module = IRModule(function_defs=[take, access, main])

    IROptimizer(module).optimize()

    assert [function.name for function in module.function_defs] == [
        "__btrc_arc_slot_access_1",
        "__btrc_mutex_value_access_1",
        "main",
    ]


def test_labels_are_renumbered_in_one_sequence_with_temporaries():
    """A generated label and its gotos take the next number of the function's sequence."""
    main = _fn(
        "main",
        [
            IRVarDecl(c_type=CType("int"), name="__btrc_finally_action_41", init=IRLiteral("0")),
            IRGoto("__btrc_try_exit_43"),
            IRVarDecl(c_type=CType("int"), name="__btrc_tmp_44", init=IRVar("__btrc_finally_action_41")),
            IRLabel("__btrc_try_exit_43"),
            IRGoto("__btrc_catch_exit_45"),
            IRLabel("__btrc_catch_exit_45"),
            IRGoto("done"),
            IRLabel("done"),
            IRExprStmt(expr=IRVar("__btrc_tmp_44")),
        ],
    )
    module = IRModule(function_defs=[main])
    module.temporary_names.update(
        {"__btrc_finally_action_41", "__btrc_try_exit_43", "__btrc_tmp_44", "__btrc_catch_exit_45"}
    )

    IROptimizer(module).optimize()

    names = [getattr(statement, "name", None) for statement in main.body.stmts]
    assert names == [
        "__btrc_finally_action_1",
        "__btrc_try_exit_2",
        "__btrc_tmp_3",
        "__btrc_try_exit_2",
        "__btrc_catch_exit_4",
        "__btrc_catch_exit_4",
        "done",
        "done",
        None,
    ]
    assert main.body.stmts[2].init.name == "__btrc_finally_action_1"
    assert main.body.stmts[8].expr.name == "__btrc_tmp_3"


def test_a_generated_label_skips_the_number_a_source_label_spells():
    """A label the source wrote is not generated: it keeps its name and occupies it."""
    main = _fn(
        "main",
        [
            IRGoto("__btrc_try_exit_1"),
            IRLabel("__btrc_try_exit_1"),
            IRGoto("__btrc_try_exit_9"),
            IRLabel("__btrc_try_exit_9"),
        ],
    )
    module = IRModule(function_defs=[main])
    module.temporary_names.add("__btrc_try_exit_9")

    IROptimizer(module).optimize()

    assert [statement.name for statement in main.body.stmts] == [
        "__btrc_try_exit_1",
        "__btrc_try_exit_1",
        "__btrc_try_exit_2",
        "__btrc_try_exit_2",
    ]
