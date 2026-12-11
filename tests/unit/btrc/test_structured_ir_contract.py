"""White-box contracts for the self-hosted compiler's structured IR."""

import re
from pathlib import Path

from src.compiler.python.runtime.catalog import RuntimeHelperCatalog

REPO = Path(__file__).resolve().parents[3]
SELFHOST = REPO / "src" / "compiler" / "btrc"


def _source(name: str) -> str:
    return (SELFHOST / name).read_text()


def test_selfhost_has_no_raw_expression_escape_hatch() -> None:
    source = "\n".join(path.read_text() for path in SELFHOST.rglob("*.btrc"))

    assert "IRK_RAW_EXPR" not in source
    assert "irRawExpr" not in source
    assert "/* unknown expr */" not in source


def test_selfhost_has_no_raw_statement_escape_hatch() -> None:
    source = "\n".join(path.read_text() for path in SELFHOST.rglob("*.btrc"))

    assert "IRK_RAW_C" not in source
    assert "irRawC" not in source


def test_top_level_declarations_are_typed_end_to_end() -> None:
    schema = _source("ir/Model.btrc")
    declarations = _source("ir/lowering/Declarations.btrc")
    functions = _source("ir/lowering/Functions.btrc")
    types = _source("ir/lowering/Types.btrc")
    emitter = _source("ir/Emitter.btrc")
    all_selfhost = "\n".join(path.read_text() for path in SELFHOST.rglob("*.btrc"))

    for legacy in (
        "public Vector<string> raw_sections;",
        "public Vector<string> forward_decls;",
        "public Vector<string> includes;",
        "public Vector<string> enumDefs;",
        ".raw_sections",
        ".forward_decls",
        ".includes",
    ):
        assert legacy not in all_selfhost
    for declaration_type in (
        "IRPreprocessorDecl",
        "IREnumDef",
        "IRStructForward",
        "IRFunctionPointerTypedef",
        "IRFunctionDecl",
    ):
        assert declaration_type in schema
    for declaration in (
        "public Vector<IRPreprocessorDecl> preprocessorDecls;",
        "public Vector<IREnumDef> enumDefs;",
        "public Vector<IRStructForward> structForwards;",
        "public Vector<IRFunctionPointerTypedef> functionPointerTypedefs;",
        "public Vector<IRFunctionDecl> functionDecls;",
    ):
        assert declaration in schema

    assert "m.structForwards.push(IRStructForward(" in declarations
    assert "m.functionDecls.push(" in declarations + functions
    assert "module.functionPointerTypedefs.push(declaration);" in types
    assert "m.enumDefs.push(" in declarations
    assert "m.preprocessorDecls" in emitter
    assert 'substring(0, 15) == "typedef struct "' not in emitter
    assert 'substring(0, 8) == "typedef "' not in emitter
    assert "private Map<string, Node> functionPointerTypes;" in types
    assert "private Vector<string> functionPointerOrder;" in types
    registration = types[
        types.index("private string functionPointerName(") : types.index("private bool aliasBaseIsReference(")
    ]
    # Preserve named typedef boundaries while still registering directly
    # nested callback spellings before the outer function-pointer declaration.
    register_nested = registration.index("self.lower(typeExpr.genericArgs().get(component))")
    register_outer = registration.index("self.functionPointerOrder.push(mangled)")
    assert register_nested < register_outer
    assert "SemanticTypeSystem.resolveTypedefType(" not in registration
    assert "self.analyzed.fnPtr" not in registration


def test_preprocessor_ir_is_validated_and_emitted_structurally() -> None:
    declarations = _source("ir/lowering/Declarations.btrc")
    emitter = _source("ir/Emitter.btrc")

    assert "public bool isSystem;" in _source("ir/Model.btrc")
    assert "public bool functionLike;" in _source("ir/Model.btrc")
    assert "public Vector<string> params;" in _source("ir/Model.btrc")
    assert "lowerPreprocessorDirective(d.text, m);" in declarations
    assert "unsupported preprocessor directive" in declarations
    assert "malformed #include directive" in declarations
    assert "duplicate function-like macro parameter" in declarations
    assert "multi-line preprocessor directives are unsupported" in declarations
    assert "IR_PREPROCESSOR_INCLUDE" in emitter
    assert "IR_PREPROCESSOR_MACRO" in emitter
    assert "#include <" in emitter
    assert '#include \\"' not in declarations


def test_string_literals_do_not_root_dead_functions() -> None:
    optimizer = _source("ir/optimization/Optimizer.btrc")
    start = optimizer.index("private void collectFuncRefs(")
    end = optimizer.index("private void eliminateDeadFunctions(", start)
    collector = optimizer[start:end]

    assert "cur.kind == IRK_CALL" in collector
    assert "cur.kind == IRK_FUNCTION_REF" in collector
    assert "cur.kind == IRK_VAR" not in collector
    assert "IRK_LITERAL" not in collector
    assert "self.scanTextForKnownNames(declaration.replacement" in optimizer


def test_selfhost_models_structured_c_expression_forms() -> None:
    nodes = _source("ir/Model.btrc")
    control_flow = _source("ir/lowering/ControlFlow.btrc")
    emitter = _source("ir/Emitter.btrc")

    for contract in (
        "IRK_INITIALIZER_LIST",
        "IRK_COMPOUND_LITERAL",
        "IRK_SWITCH",
        "IRK_CASE",
        "class IRNode sizeofType(",
        "class IRNode sizeofExpression(",
        "class IRNode switchStatement(",
        "class IRNode caseClause(",
    ):
        assert contract in nodes
    switch_plan = control_flow[
        control_flow.index("class SwitchPlan {") : control_flow.index("class ControlFlowLowerer {")
    ]
    assert "public Vector<IRNode> cases;" in switch_plan
    assert "self.cases = cases;" in switch_plan
    assert "IRNode statement = IRNode.switchStatement(" in control_flow
    assert "plan.value, plan.cases);" in control_flow
    assert "return statement;" in control_flow
    assert "if (s.kind == IRK_SWITCH)" in emitter
    assert "irExprText" not in control_flow


def test_gpu_translation_unit_records_belong_to_the_ir_model() -> None:
    schema = _source("ir/Model.btrc")
    pipeline = _source("ir/gpu/Pipeline.btrc")

    for record in ("IRGpuModule", "IRGpuFunction", "IRGpuInstruction", "IRGpuEntry", "IRGpuDescriptor"):
        assert f"class {record} {{" in schema
        assert f"class {record} {{" not in pipeline
    assert "public IRGpuModule? gpuModule = null;" in schema


def test_selfhost_emits_struct_array_bounds_and_indirect_calls_only_from_ir() -> None:
    nodes = _source("ir/Model.btrc")
    declarations = _source("ir/lowering/Declarations.btrc")
    expressions = _source("ir/lowering/Expressions.btrc")
    callables = _source("ir/lowering/Callables.btrc")
    emitter = _source("ir/Emitter.btrc")
    helper_reachability = _source("ir/runtime/References.btrc")
    optimizer = _source("ir/optimization/Optimizer.btrc")
    field_schema = nodes[nodes.index("class IRStructField {") : nodes.index("class IRStructDef {")]
    emit_struct = declarations[
        declarations.index("public void emitStructDecl(") : declarations.index("public void emitGlobalVar(")
    ]

    assert "public IRNode? arraySize;" in field_schema
    assert "self.arraySize = null;" in field_schema
    assert "CallableFlowState callableFlow = CallableFlowState();" in emit_struct
    assert "f.type.arraySize, empty, callableFlow);" in emit_struct
    # A flexible array member (r13) is IR array storage of unknown size, never
    # a pointer field: the record-member owner's predicate marks it.
    assert "bool flexible = SemanticTypeSystem.flexibleArrayMember(f);" in emit_struct
    assert "field.isUnsizedArray = true;" in emit_struct
    assert '} else if (field.isUnsizedArray) {\n\t\t\tsuffix = "[]";' in emitter
    assert (
        "public IRNode lowerExpr(Node node, Map<string, Node> varTypes, CallableFlowState callableFlow)"
    ) in expressions
    assert "self.callableLowering.materializeInvocation(" in expressions
    assert "public IRNode materializeInvocation(" in callables
    assert "return IRNode.call(lambda.functionName, arguments);" in callables
    assert 'suffix = "[" + self.expr(field.arraySize) + "]";' in emitter
    assert emitter.count("self.structFieldDeclaration(") == 2
    # Type pruning reads a field's array bound as IR, for types and enum values.
    assert "self.collectStructRefsNode(field.arraySize, typeNames, types);" in optimizer
    assert "self.collectEnumValueRefs(field.arraySize, valueNames, values);" in optimizer
    assert "self.collectNode(field.arraySize, used);" in helper_reachability
    assert 'f.name + "["' not in declarations
    assert "irExprText" not in declarations + expressions


def test_selfhost_enum_symbols_are_structured_variable_references() -> None:
    declarations = _source("ir/lowering/Declarations.btrc")
    expressions = _source("ir/lowering/Expressions.btrc")

    rich_enum = declarations[
        declarations.index("public void emitRichEnumDecl(") : declarations.index("public IRFunction enumToStringFn(")
    ]
    enum_to_string = declarations[
        declarations.index("public IRFunction enumToStringFn(") : declarations.index("public void emitStructDecl(")
    ]

    assert 'IRNode.variable(name + "_" + v.name + "_TAG")' in rich_enum
    # The tag labels of a rich enum and the members a plain enum compares against.
    assert 'IRNode.variable(name + "_" + item.name + "_TAG")' in enum_to_string
    assert 'IRNode.variable(name + "_" + item.name)' in enum_to_string
    assert "IRNode.variable(prefix + node.name)" in expressions
    assert "IRNode.variable(owner + node.name)" in expressions
    assert 'IRNode.variable(node.obj.name + "_" + node.field)' in expressions

    for raw_symbol in (
        'IRNode.literal(name + "_" + v.name + "_TAG")',
        'IRNode.literal(name + "_" + item.name',
        "IRNode.literal(prefix + node.name)",
        "IRNode.literal(owner + node.name)",
        'IRNode.literal(node.obj.name + "_" + node.field)',
    ):
        assert raw_symbol not in declarations + expressions


def test_selfhost_portability_lowering_is_structured() -> None:
    parser = _source("parser/Parser.btrc")
    analyzer_expressions = _source("analyzer/Expressions.btrc")
    expressions = _source("ir/lowering/Expressions.btrc")
    literals = _source("syntax/Literals.btrc")
    identity = _source("syntax/Identity.btrc")
    numeric = _source("analyzer/Operators.btrc")
    operators = numeric
    model = _source("ir/Model.btrc")
    runtime_catalog = _source("ir/runtime/Catalog.btrc")
    runtime_rows = RuntimeHelperCatalog().definitions
    runtime = "\n".join(row.c_source for row in runtime_rows)
    runtime_names = {row.name for row in runtime_rows}

    assert "import ../syntax/Literals.btrc;" in parser
    assert "import ../syntax/Literals.btrc;" in numeric
    assert "import ../../syntax/Literals.btrc;" in expressions
    assert "class IntegerLiteral {" in literals
    assert "public string cSource(int storedValue)" in literals
    assert "IntegerLiteral(node.raw).cSource(node.valueInt)" in expressions
    assert "NumericSemantics.integerLiteralType(node.raw, a.longBits)" in analyzer_expressions
    assert "class NumericSemantics {" in numeric
    assert "class Node? resultType(" in numeric
    assert "class bool operandsNeedCast(" in numeric
    assert "class OperatorSemantics {" in operators
    assert "public bool referenceTypesCompatible(" in operators
    assert "public bool specializationIsSubtype(" in operators
    assert "NumericSemantics.resultType(" in expressions
    assert "self.operators.comparisonDomain(" in expressions
    assert "lowerStringComparisonValues" in expressions
    assert 'freshTemporary("__btrc_cmp_left")' in expressions
    assert 'freshTemporary("__btrc_cmp_right")' in expressions
    assert 'string helper = "__btrc_div";' in expressions
    assert 'self.context.referenceHelper("__btrc_hash_real")' in expressions
    assert "lowerIndirectAssignment" in expressions
    assert "lowerIndirectIncDec" in expressions
    assert "lowerGenericIntrinsic" in expressions
    assert 'IRNode.cast("uintptr_t", args.get(0))' in expressions
    assert 'IRNode.literal("0x9E3779B97F4A7C15ULL")' in expressions
    assert "IRK_INVALID_EXPR" in model
    assert "invalidExpression" in model
    pointer = identity.index('component = component + "_p"')
    nullable = identity.index('component = component + "_n"')
    array = identity.index('component = component + "_a"')
    assert pointer < nullable < array
    assert "__builtin_choose_expr" not in model
    assert "__typeof__" not in model
    assert "#define __btrc_div" in runtime
    assert "#define __btrc_mod" in runtime
    assert "__btrc_hash_real" in runtime
    for obsolete in ("__btrc_eq", "__btrc_lt", "__btrc_gt", "__btrc_hash"):
        assert obsolete not in runtime_names
    assert "class RuntimeHelperCatalog" in runtime_catalog
    assert "private Vector<GeneratedRuntimeHelperRow> rows;" in runtime_catalog


def test_numeric_and_operator_behavior_has_domain_owners() -> None:
    numeric = _source("analyzer/Operators.btrc")
    operators = numeric
    analyzer = _source("analyzer/Analyzer.btrc")
    validation_types = _source("analyzer/validation/Types.btrc")
    validator = _source("analyzer/validation/Validator.btrc")
    expressions = _source("ir/lowering/Expressions.btrc")
    lowerer = _source("ir/lowering/Lowerer.btrc")
    pipeline = _source("pipeline/Pipeline.btrc")
    all_selfhost = "\n".join(path.read_text() for path in SELFHOST.rglob("*.btrc"))
    loose_behavior = re.compile(
        r"^(?:bool|int|string|Node\??) [A-Za-z_][A-Za-z0-9_]*\(",
        re.MULTILINE,
    )

    assert loose_behavior.search(numeric) is None
    assert loose_behavior.search(operators) is None
    assert numeric.count("class NumericSemantics {") == 1
    assert operators.count("class OperatorSemantics {") == 1
    assert "private Analyzed analyzed;" in operators
    assert "public OperatorSemantics(Analyzed analyzed)" in operators
    assert "OperatorSemantics." not in all_selfhost
    assert all_selfhost.count("OperatorSemantics(self.analysis)") == 1
    assert "self.operators = OperatorSemantics(self.analysis);" in analyzer
    assert analyzer.count("self.operators") == 5
    state = validation_types[
        validation_types.index("class SemanticValidationState {") : validation_types.index("class TypeValidator ")
    ]
    assert "OperatorSemantics" not in state
    assert "self.state = SemanticValidationState(analyzed, gpuCalls);" in validator
    assert "OperatorSemantics operators" in validator
    assert "self.operators = operators;" in validation_types
    assert "private OperatorSemantics operators;" in expressions
    assert "OperatorSemantics operators," in lowerer
    assert "analyzer.operatorSemantics()," in pipeline


def test_cycle_suspect_callable_is_split_from_thread_state() -> None:
    catalog = RuntimeHelperCatalog()
    state = catalog.definition("__btrc_suspect_state")
    suspect = catalog.definition("__btrc_suspect")

    assert "static inline void __btrc_suspect(" in suspect.c_source
    assert "static void __btrc_suspect(" not in suspect.c_source
    assert "__btrc_suspect_locked" in suspect.depends_on
    assert "__btrc_suspect_buf" not in state.c_source + suspect.c_source


def test_raise_and_handler_have_separate_runtime_dependencies() -> None:
    catalog = RuntimeHelperCatalog()
    raise_error = catalog.definition("__btrc_error_raise")
    caught = catalog.definition("__btrc_error_caught")

    assert set(raise_error.depends_on) == {"__btrc_tls_state", "__btrc_copy_error_message"}
    assert set(caught.depends_on) == {"__btrc_tls_state", "__btrc_flush_cycles"}


def test_selfhost_runtime_helpers_mirror_portable_python_contracts() -> None:
    catalog = RuntimeHelperCatalog()
    strings = _source("ir/lowering/Strings.btrc")

    modulo = catalog.definition("__btrc_mod").c_source
    assert "a != a || b != b" in modulo
    assert "a <= lower || a >= upper" in modulo
    assert "truncl" not in modulo
    assert "isfinite" not in modulo

    parse = "\n".join(
        catalog.definition(name).c_source for name in ("__btrc_parseLong", "__btrc_parseInt", "__btrc_parseBool")
    )
    assert "unsigned long limit = negative" in parse
    assert "__btrc_parseLong(s)" in parse
    assert "__btrc_parseBool" in parse
    assert "strtol" not in parse
    assert "__btrc_parseLong" in catalog.definition("__btrc_parseInt").depends_on
    assert 'self.context.referenceHelper("__btrc_parseBool")' in strings

    real_hash = catalog.definition("__btrc_hash_real").c_source
    assert "double canonical = (double)value;" in real_hash
    assert "memcpy(bytes, &canonical, sizeof canonical);" in real_hash
    for obsolete in ("isnan", "isinf", "signbit", "frexpl", "fabsl"):
        assert obsolete not in real_hash


def test_pragma_pack_is_struct_metadata_not_a_raw_section() -> None:
    nodes = _source("ir/Model.btrc")
    lowerer = _source("ir/lowering/Lowerer.btrc")
    declarations = _source("ir/lowering/Declarations.btrc")
    emitter = _source("ir/Emitter.btrc")

    assert "public int packAlignment;" in nodes
    assert "self.declarations.packAlignments(program)" in lowerer
    assert "sd.packAlignment = self.context.packAlignments.get" in declarations
    assert "if (self.isPackPragma(text)) { return; }" in declarations
    assert 'self.line("#pragma pack(push, "' in emitter
    assert 'self.line("#pragma pack(pop)")' in emitter


def test_type_declarations_follow_the_reference_plan() -> None:
    """btrcc emits forwards, then planned type declarations, then prototypes,
    as `CEmitter._emit_unit` does, from one planner that mirrors
    `IROptimizer.plan_type_declarations`."""
    emitter = _source("ir/Emitter.btrc")
    optimizer = _source("ir/optimization/Optimizer.btrc")
    module_units = _source("pipeline/ModuleUnits.btrc")
    unit = emitter[
        emitter.index("private string emitUnit(") : emitter.index("private string objectiveCMethodSignature(")
    ]

    forwards = unit.index("self.emitStructForward(")
    planned = unit.index("for declaration in plan { self.emitTypeDeclaration(m, declaration); }")
    prototypes = unit.index("self.emitFunctionDecl(")
    globals_ = unit.index("self.emitGlobal(")
    assert forwards < planned < prototypes < globals_
    # One plan per emitter entry, as the reference emits the module's one recorded
    # plan in each: emit, emitRuntimeUnit, emitUnits (once for every unit) and
    # emitHeader (the precompiled archive header, Python's emit_header). A module
    # unit's plan is canonical, as the reference refreshes it with
    # canonical=True before emit_module_unit.
    assert emitter.count("IRTypeDeclarationPlanner.plan(m)") == 4
    assert emitter.count("IRTypeDeclarationPlanner.plan(m, true)") == 1
    module_unit = emitter[
        emitter.index("public string emitModuleUnit(") : emitter.index("public string emitRuntimeUnit(")
    ]
    assert "IRTypeDeclarationPlanner.plan(m, true)" in module_unit
    for retired in ("emitOrderedAliases", "self.emitStruct(m.", "self.emitEnum(m.", "self.emitTaggedUnion(m."):
        assert retired not in unit
    assert "class IRTypeDeclarationPlanner {" in optimizer
    for owner in ("aliasCompleteTargets(", "enumValueProviders(", "typeDependencies(", "stableOrder("):
        assert owner in optimizer
    assert "cyclic typed C declaration dependency involving " in optimizer
    # The plan orders every struct, so module units keep the merge order.
    assert "orderStructs" not in module_units
