"""Durable ownership and package contracts for the self-hosted compiler."""

from __future__ import annotations

import re
from collections import Counter, deque
from collections.abc import Iterator
from dataclasses import fields, is_dataclass
from functools import cache
from pathlib import Path

import pytest

from src.compiler.python.frontend.sources import ConditionalEnvironment, SourceConditionals
from src.compiler.python.lexer.lexer import Lexer
from src.compiler.python.parser.parser import Parser

REPO = Path(__file__).resolve().parents[3]
SELFHOST = REPO / "src/compiler/btrc"

EXPECTED_BTRC_FILES = frozenset(
    """
    analyzer/Analyzer.btrc
    analyzer/Declarations.btrc
    analyzer/DSP.btrc
    analyzer/Expressions.btrc
    analyzer/Generics.btrc
    analyzer/GPU.btrc
    analyzer/HostedAbi.btrc
    analyzer/Models.btrc
    analyzer/Operators.btrc
    analyzer/Realtime.btrc
    analyzer/ownership/Cycles.btrc
    analyzer/ownership/Values.btrc
    analyzer/SourceMacros.btrc
    analyzer/Stage.btrc
    analyzer/Types.btrc
    analyzer/validation/Borrows.btrc
    analyzer/validation/Calls.btrc
    analyzer/validation/Constants.btrc
    analyzer/validation/ControlFlow.btrc
    analyzer/validation/Declarations.btrc
    analyzer/validation/Expressions.btrc
    analyzer/validation/Names.btrc
    analyzer/validation/Ownership.btrc
    analyzer/validation/Storage.btrc
    analyzer/validation/Types.btrc
    analyzer/validation/Validator.btrc
    artifacts/PackageArchive.btrc
    BtrccMain.btrc
    cli/Driver.btrc
    cli/MacOSMain.btrc
    cli/Output.btrc
    cli/WindowsMain.btrc
    Compiler.btrc
    frontend/Models.btrc
    frontend/NativeImports.btrc
    frontend/NativeHeaderProcess.btrc
    frontend/native/State.btrc
    frontend/native/Types.btrc
    frontend/native/Callbacks.btrc
    frontend/native/C.btrc
    frontend/native/Com.btrc
    frontend/native/Cpp.btrc
    frontend/native/Java.btrc
    frontend/native/Objc.btrc
    frontend/Packages.btrc
    frontend/Resolver.btrc
    frontend/SourceIo.btrc
    frontend/Stage.btrc
    frontend/Stdlib.btrc
    frontend/Timing.btrc
    frontend/Visibility.btrc
    generated/ast/Node.btrc
    generated/gpu/Tables.btrc
    generated/syntax/Operators.btrc
    generated/hosted_abi/Tables.btrc
    generated/native_abi/Models.btrc
    generated/runtime/Catalog.btrc
    ir/Emitter.btrc
    ir/gpu/Catalog.btrc
    ir/gpu/CpuStage.btrc
    ir/gpu/Dxbc.btrc
    ir/gpu/Msl.btrc
    ir/gpu/Pipeline.btrc
    ir/gpu/Ptx.btrc
    ir/gpu/Shaders.btrc
    ir/gpu/Spirv.btrc
    ir/gpu/Verifier.btrc
    ir/gpu/Wgsl.btrc
    ir/lowering/Aggregates.btrc
    ir/lowering/Assignments.btrc
    ir/lowering/CallableFlow.btrc
    ir/lowering/Callables.btrc
    ir/lowering/Calls.btrc
    ir/lowering/Concurrency.btrc
    ir/lowering/Context.btrc
    ir/lowering/ControlFlow.btrc
    ir/lowering/Declarations.btrc
    ir/lowering/Exceptions.btrc
    ir/lowering/Expressions.btrc
    ir/lowering/Functions.btrc
    ir/lowering/Generics.btrc
    analyzer/Reachability.btrc
    ir/lowering/Lowerer.btrc
    ir/lowering/native/Boundary.btrc
    ir/lowering/native/C.btrc
    ir/lowering/native/Com.btrc
    ir/lowering/native/Cpp.btrc
    ir/lowering/native/Java.btrc
    ir/lowering/native/Objc.btrc
    ir/lowering/ownership/Calls.btrc
    ir/lowering/ownership/CycleBoundaries.btrc
    ir/lowering/ownership/Lifetime.btrc
    ir/lowering/ownership/ManagedTypes.btrc
    ir/lowering/ownership/Operands.btrc
    ir/lowering/ownership/Semantics.btrc
    ir/lowering/Statements.btrc
    ir/lowering/Strings.btrc
    ir/lowering/Types.btrc
    ir/Model.btrc
    ir/RuntimeState.btrc
    ir/optimization/ArcElision.btrc
    ir/optimization/exceptions/Effects.btrc
    ir/optimization/exceptions/Guards.btrc
    ir/optimization/JavaAdapters.btrc
    ir/optimization/Loops.btrc
    ir/optimization/Optimizer.btrc
    ir/optimization/Realtime.btrc
    ir/runtime/Catalog.btrc
    ir/runtime/References.btrc
    ir/Stage.btrc
    lexer/Lexer.btrc
    lexer/Stage.btrc
    parser/Parser.btrc
    parser/SourceMacros.btrc
    parser/Stage.btrc
    pipeline/Models.btrc
    pipeline/ModuleUnits.btrc
    pipeline/Pipeline.btrc
    pipeline/Stage.btrc
    syntax/Grammar.btrc
    syntax/Identity.btrc
    syntax/Literals.btrc
    syntax/Tokens.btrc
    syntax/Types.btrc
    tools/FrontendMain.btrc
    tools/LexMain.btrc
    tools/ParseMain.btrc
    """.split()  # noqa: SIM905 - the normative tree is clearest as an indented block
)

STAGE_MANIFESTS = frozenset(
    {
        "lexer/Stage.btrc",
        "frontend/Stage.btrc",
        "parser/Stage.btrc",
        "analyzer/Stage.btrc",
        "ir/Stage.btrc",
        "pipeline/Stage.btrc",
    }
)

PUBLIC_ENTRY_POINTS = frozenset(
    {
        "BtrccMain.btrc",
        "cli/MacOSMain.btrc",
        "cli/WindowsMain.btrc",
        "tools/FrontendMain.btrc",
        "tools/LexMain.btrc",
        "tools/ParseMain.btrc",
    }
)

# Public APIs exercised by external probes, not yet by compiler call sites.
# The two identity entries are driven by fixtures/TypeIdentityDriver.btrc.
INTENTIONAL_DEFINITION_ONLY_METHODS = frozenset(
    {
        ("TypeComposition", "substitutionPointerDepth"),
        ("TypeIdentity", "symbolComponent"),
        # Called by the stdlib worker pool through IWorkerRequestHandler.
        ("ModuleUnitWorker", "handle"),
        ("ParallelBodyWorker", "handle"),
        ("ParallelCheckWorker", "handle"),
        ("FeNativeHeaderReadWorker", "handle"),
        # Reached through the `!=` operator, which this walk does not count.
        ("GpuType", "__ne__"),
        # Exercised by fixtures/GpuCatalogValues.btrc.
        ("GpuType", "matrixOf"),
        # Exercised by fixtures/ModuleRecordDriver.btrc against the reference's
        # whole-program facts digest; btrcc itself keys each group by
        # btrc-module-group-program-v3 since acc6bf36c.
        ("ModuleUnitCompiler", "programFactsDigest"),
    }
)

REQUIRED_OWNER_BY_PATH = {
    "Compiler.btrc": "Compiler",
    "cli/Driver.btrc": "BtrccDriver",
    "cli/Output.btrc": "BtrccOutput",
    "artifacts/PackageArchive.btrc": "PackageArtifactRepository",
    "pipeline/Pipeline.btrc": "CompilerPipeline",
    "pipeline/ModuleUnits.btrc": "ModuleUnitCompiler",
    "lexer/Lexer.btrc": "Lexer",
    "parser/Parser.btrc": "Parser",
    "parser/SourceMacros.btrc": "SourceMacroDefinition",
    "frontend/SourceIo.btrc": "FeSourceFileReader",
    "frontend/Packages.btrc": "FePackageGraphResolver",
    "frontend/NativeImports.btrc": "FeNativeHeaderCodec",
    "frontend/native/State.btrc": "NativeBindingState",
    "frontend/native/Types.btrc": "NativeTypeImporter",
    "frontend/native/Callbacks.btrc": "NativeCallbackImporter",
    "frontend/native/C.btrc": "CNativeImporter",
    "frontend/native/Com.btrc": "ComNativeImporter",
    "frontend/native/Cpp.btrc": "CppNativeImporter",
    "frontend/native/Java.btrc": "JavaNativeImporter",
    "frontend/native/Objc.btrc": "ObjcNativeImporter",
    "frontend/Stdlib.btrc": "FeStdlibRepository",
    "frontend/Resolver.btrc": "FeFrontendResolver",
    "frontend/Visibility.btrc": "FeImportVisibilityChecker",
    "analyzer/Analyzer.btrc": "SemanticAnalyzer",
    "analyzer/Declarations.btrc": "DeclarationRegistry",
    "analyzer/DSP.btrc": "DspAnalyzer",
    "analyzer/Types.btrc": "SemanticTypeSystem",
    "analyzer/Expressions.btrc": "ExpressionTypeResolver",
    "analyzer/Generics.btrc": "GenericSpecializer",
    "analyzer/Operators.btrc": "OperatorSemantics",
    "analyzer/Realtime.btrc": "RealtimeAnalyzer",
    "analyzer/HostedAbi.btrc": "HostedAbiRepository",
    "analyzer/SourceMacros.btrc": "SourceMacroNamespace",
    "analyzer/GPU.btrc": "GpuAnalyzer",
    "analyzer/ownership/Values.btrc": "ManagedValueSemantics",
    "analyzer/ownership/Cycles.btrc": "CycleSemantics",
    "analyzer/validation/Validator.btrc": "SemanticValidator",
    "analyzer/validation/Types.btrc": "TypeValidator",
    "analyzer/validation/Constants.btrc": "ConstantValidator",
    "analyzer/validation/Names.btrc": "NameValidator",
    "analyzer/validation/Storage.btrc": "StorageValidator",
    "analyzer/validation/Ownership.btrc": "OwnershipValidator",
    "analyzer/validation/Borrows.btrc": "BorrowValidator",
    "analyzer/validation/Calls.btrc": "CallValidator",
    "analyzer/validation/Expressions.btrc": "ExpressionValidator",
    "analyzer/validation/ControlFlow.btrc": "ControlFlowValidator",
    "analyzer/validation/Declarations.btrc": "DeclarationValidator",
    "ir/runtime/Catalog.btrc": "RuntimeHelperCatalog",
    "ir/runtime/References.btrc": "RuntimeReferenceCollector",
    "ir/lowering/Context.btrc": "LoweringContext",
    "ir/lowering/Lowerer.btrc": "IRLowerer",
    "ir/lowering/Types.btrc": "CTypeLowerer",
    "ir/lowering/Declarations.btrc": "DeclarationLowerer",
    "ir/lowering/Generics.btrc": "GenericLowerer",
    "ir/lowering/Functions.btrc": "FunctionLowerer",
    "ir/lowering/Statements.btrc": "StatementLowerer",
    "ir/lowering/Exceptions.btrc": "ExceptionLowerer",
    "ir/lowering/ControlFlow.btrc": "ControlFlowLowerer",
    "ir/lowering/Expressions.btrc": "ExpressionLowerer",
    "ir/lowering/Calls.btrc": "CallLowerer",
    "ir/lowering/Callables.btrc": "CallableValueSemantics",
    "ir/lowering/CallableFlow.btrc": "CallableFlowState",
    "ir/lowering/Assignments.btrc": "AssignmentLowerer",
    "ir/lowering/Aggregates.btrc": "AggregateValueLowerer",
    "ir/lowering/Strings.btrc": "StringLowerer",
    "ir/lowering/Concurrency.btrc": "ConcurrencyLowerer",
    "ir/lowering/native/Boundary.btrc": "NativeBoundaryLowerer",
    "ir/lowering/native/C.btrc": "CNativeLowerer",
    "ir/lowering/native/Com.btrc": "ComNativeLowerer",
    "ir/lowering/native/Cpp.btrc": "CppNativeLowerer",
    "ir/lowering/native/Java.btrc": "JavaNativeLowerer",
    "ir/lowering/native/Objc.btrc": "ObjcNativeLowerer",
    "ir/lowering/ownership/Semantics.btrc": "OwnershipSemantics",
    "ir/lowering/ownership/Operands.btrc": "OwnershipOperandPlanner",
    "ir/lowering/ownership/Calls.btrc": "CallOwnershipLowerer",
    "ir/lowering/ownership/Lifetime.btrc": "ManagedLifetimeLowerer",
    "ir/lowering/ownership/ManagedTypes.btrc": "ManagedTypeLowerer",
    "ir/lowering/ownership/CycleBoundaries.btrc": "CycleBoundaryLowerer",
    "ir/gpu/Wgsl.btrc": "GpuWgslEmitter",
    "ir/gpu/Pipeline.btrc": "GpuLowerer",
    "ir/gpu/Catalog.btrc": "GpuCatalog",
    "ir/gpu/CpuStage.btrc": "GpuCpuStageCEmitter",
    "ir/gpu/Dxbc.btrc": "GpuDxbcEmitter",
    "ir/gpu/Msl.btrc": "GpuMslEmitter",
    "ir/gpu/Ptx.btrc": "GpuPtxEmitter",
    "ir/gpu/Shaders.btrc": "GpuShaderEmitters",
    "ir/gpu/Spirv.btrc": "GpuSpirvEmitter",
    "ir/gpu/Verifier.btrc": "GpuModuleVerifier",
    "ir/optimization/ArcElision.btrc": "ArcElisionPass",
    "ir/optimization/Loops.btrc": "BoundsCheckVersioning",
    "ir/optimization/Optimizer.btrc": "IROptimizer",
    "ir/optimization/Realtime.btrc": "RealtimeIRVerifier",
    "ir/optimization/JavaAdapters.btrc": "JavaAdapterValidator",
    "ir/optimization/exceptions/Effects.btrc": "ErrorEffectAnalysis",
    "ir/optimization/exceptions/Guards.btrc": "ErrorGuardPruner",
    "ir/RuntimeState.btrc": "RuntimeUnitState",
    "ir/Emitter.btrc": "CEmitter",
}

_IMPORT = re.compile(r"^\s*import\s+([^;]+);", re.MULTILINE)
_BTRC_INCLUDE = re.compile(r"#include\s+\"[^\"]+\.btrc\"")


def _path(relative: str) -> Path:
    return SELFHOST / relative


@pytest.fixture(params=ConditionalEnvironment.every_target(), ids=lambda environment: environment.label)
def environment(request: pytest.FixtureRequest) -> ConditionalEnvironment:
    return request.param


@cache
def _parsed_program(source: str, path: str):
    return Parser(Lexer(source, path).tokenize()).parse()


@cache
def _program(relative: str, environment: ConditionalEnvironment):
    path = _path(relative)
    source = SourceConditionals(environment).condition(path.read_text(), str(path)).text
    return _parsed_program(source, str(path))


def _local_imports(relative: str) -> tuple[str, ...]:
    imports: list[str] = []
    path = _path(relative)
    for spec in _IMPORT.findall(path.read_text()):
        spec = spec.strip()
        if not spec.endswith(".btrc"):
            continue
        target = (path.parent / spec).resolve()
        assert target.is_relative_to(SELFHOST.resolve()), f"{relative} imports outside the package: {spec}"
        assert target.is_file(), f"{relative} imports missing unit: {spec}"
        imports.append(target.relative_to(SELFHOST.resolve()).as_posix())
    return tuple(imports)


def _import_graph() -> dict[str, set[str]]:
    return {relative: set(_local_imports(relative)) for relative in EXPECTED_BTRC_FILES}


def _cycle_residue(graph: dict[str, set[str]]) -> set[str]:
    indegree = {node: 0 for node in graph}
    reverse = {node: set() for node in graph}
    for node, dependencies in graph.items():
        for dependency in dependencies:
            indegree[node] += 1
            reverse[dependency].add(node)
    ready = deque(node for node, degree in indegree.items() if degree == 0)
    while ready:
        dependency = ready.popleft()
        for node in reverse[dependency]:
            indegree[node] -= 1
            if indegree[node] == 0:
                ready.append(node)
    return {node for node, degree in indegree.items() if degree != 0}


def _class_declarations(environment: ConditionalEnvironment) -> dict[str, tuple[str, object]]:
    declarations: dict[str, tuple[str, object]] = {}
    for relative in EXPECTED_BTRC_FILES:
        for declaration in _program(relative, environment).declarations:
            if type(declaration).__name__ != "ClassDecl":
                continue
            assert declaration.name not in declarations, f"duplicate class owner: {declaration.name}"
            declarations[declaration.name] = (relative, declaration)
    return declarations


def _type_bases(type_expr) -> set[str]:
    bases = {type_expr.base}
    for argument in type_expr.generic_args:
        bases.update(_type_bases(argument))
    return bases


def _retained_owner_graph(environment: ConditionalEnvironment) -> dict[str, set[str]]:
    declarations = _class_declarations(environment)
    graph = {name: set() for name in declarations}
    for name, (_, declaration) in declarations.items():
        for member in declaration.members:
            if type(member).__name__ != "FieldDecl":
                continue
            graph[name].update(_type_bases(member.type) & declarations.keys())
        graph[name].discard(name)
    return graph


def _without_comments(source: str) -> str:
    source = re.sub(r"/\*.*?\*/", "", source, flags=re.DOTALL)
    return re.sub(r"//.*", "", source)


def _ast_nodes(root: object) -> Iterator[object]:
    pending = [root]
    while pending:
        node = pending.pop()
        if is_dataclass(node) and not isinstance(node, type):
            yield node
            pending.extend(getattr(node, field.name) for field in fields(node))
        elif isinstance(node, (list, tuple)):
            pending.extend(node)
        elif isinstance(node, dict):
            pending.extend(node.values())


def _declaring_method(
    classes: dict[str, tuple[str, object]], owner: str | None, name: str
) -> tuple[str, object] | None:
    visited: set[str] = set()
    while owner is not None and owner in classes and owner not in visited:
        visited.add(owner)
        declaration = classes[owner][1]
        for member in declaration.members:
            if type(member).__name__ == "MethodDecl" and member.name == name:
                return owner, member
        owner = declaration.parent
    return None


def _member_result_type(classes: dict[str, tuple[str, object]], owner: str | None, name: str) -> object | None:
    visited: set[str] = set()
    while owner is not None and owner in classes and owner not in visited:
        visited.add(owner)
        declaration = classes[owner][1]
        for member in declaration.members:
            if member.name != name:
                continue
            if type(member).__name__ in {"FieldDecl", "PropertyDecl"}:
                return member.type
            if type(member).__name__ == "MethodDecl":
                return member.return_type
        owner = declaration.parent
    return None


def _interface_method_targets(classes, interfaces, owner, name) -> set[tuple[str, str]]:
    """Resolve declared interface dispatch without conflating same-named methods."""

    def ancestors(table, initial):
        seen = set()
        while initial in table and initial not in seen:
            seen.add(initial)
            yield initial
            initial = table[initial].parent

    if owner not in interfaces or not any(
        method.name == name for interface in ancestors(interfaces, owner) for method in interfaces[interface].methods
    ):
        return set()
    declarations = {key: declaration for key, (_, declaration) in classes.items()}
    targets = set()
    for candidate in classes:
        implements = any(
            owner in set(ancestors(interfaces, interface))
            for base in ancestors(declarations, candidate)
            for interface in declarations[base].interfaces
        )
        if implements and (target := _declaring_method(classes, candidate, name)) is not None:
            targets.add((target[0], target[1].name))
    return targets


def _receiver_type(
    expression: object,
    current: str | None,
    bindings: dict[str, object],
    classes: dict[str, tuple[str, object]],
) -> object | None:
    kind = type(expression).__name__
    if kind == "SelfExpr":
        return current
    if kind == "SuperExpr":
        return classes[current][1].parent if current is not None else None
    if kind == "Identifier":
        return bindings.get(
            expression.name,
            expression.name if expression.name in classes else None,
        )
    if kind == "NewExpr":
        return expression.type
    if kind == "CastExpr":
        return expression.target_type
    if kind == "CallExpr":
        callee = expression.callee
        if type(callee).__name__ == "Identifier" and callee.name in classes:
            return callee.name
        if type(callee).__name__ == "FieldAccessExpr":
            receiver_type = _receiver_type(callee.obj, current, bindings, classes)
            generic_arguments = getattr(receiver_type, "generic_args", [])
            if callee.field in {"getOrDefault", "iterValueAt"} or (
                callee.field == "get" and getattr(receiver_type, "base", None) == "Map"
            ):
                if len(generic_arguments) > 1:
                    return generic_arguments[1]
            elif callee.field in {"get", "first", "last", "iterGet"} and generic_arguments:
                return generic_arguments[0]
            owner = _receiver_owner(callee.obj, current, bindings, classes)
            return _member_result_type(classes, owner, callee.field)
    if kind == "FieldAccessExpr":
        owner = _receiver_owner(expression.obj, current, bindings, classes)
        return _member_result_type(classes, owner, expression.field)
    return None


def _receiver_owner(expression, current, bindings, classes) -> str | None:
    result = _receiver_type(expression, current, bindings, classes)
    return result if isinstance(result, str) else getattr(result, "base", None)


def _callable_bindings(
    body: object,
    parameters: list[object],
    current: str | None,
    classes: dict[str, tuple[str, object]],
) -> dict[str, object]:
    bindings = {parameter.name: parameter.type for parameter in parameters}
    if current is not None:
        bindings["self"] = current
        owner: str | None = current
        visited: set[str] = set()
        while owner is not None and owner in classes and owner not in visited:
            visited.add(owner)
            for member in classes[owner][1].members:
                if type(member).__name__ in {"FieldDecl", "PropertyDecl"}:
                    bindings.setdefault(member.name, member.type)
            owner = classes[owner][1].parent

    variables = [node for node in _ast_nodes(body) if type(node).__name__ == "VarDeclStmt"]
    for variable in variables:
        if variable.type is not None and variable.type.base != "var":
            bindings[variable.name] = variable.type
    while True:
        changed = False
        for variable in variables:
            if variable.name in bindings:
                continue
            inferred = _receiver_type(variable.initializer, current, bindings, classes)
            if inferred is not None:
                bindings[variable.name] = inferred
                changed = True
        if not changed:
            return bindings


def _scoped_ast_nodes(root, current, bindings, classes):
    """Keep lambda parameters and collection element types in their lexical scope."""
    pending = [(root, bindings)]
    while pending:
        node, scope = pending.pop()
        if isinstance(node, (list, tuple)):
            pending.extend((child, scope) for child in node)
            continue
        if not is_dataclass(node) or isinstance(node, type):
            continue
        yield node, scope
        nested = scope
        kind = type(node).__name__
        if kind == "LambdaExpr":
            nested = {**scope, **{parameter.name: parameter.type for parameter in node.params}}
        elif kind == "ForInStmt":
            collection_type = _receiver_type(node.iterable, current, scope, classes)
            arguments = getattr(collection_type, "generic_args", [])
            if arguments:
                nested = {**scope, node.var_name: arguments[0]}
                if node.var_name2 and len(arguments) > 1:
                    nested[node.var_name2] = arguments[1]
        pending.extend((getattr(node, field.name), nested if field.name == "body" else scope) for field in fields(node))


def test_selfhost_tree_is_the_exact_ownership_namespace() -> None:
    actual = {path.relative_to(SELFHOST).as_posix() for path in SELFHOST.rglob("*.btrc")}

    assert actual == EXPECTED_BTRC_FILES
    assert len(actual) == 127
    assert {path.name for path in SELFHOST.glob("*.btrc")} == {"BtrccMain.btrc", "Compiler.btrc"}


def test_reference_scanner_keeps_shadowed_callback_and_iteration_receivers() -> None:
    program = Parser(
        Lexer("""
        class First { public int key() { return 1; } }
        class Second { public int key() { return 2; } }
        class Owner {
            public Vector<First> first;
            public Vector<Second> second;
            public void visit(Second item) {
                self.first.map((First item) => item.key());
                item.key();
                for item in self.first { item.key(); }
                for item in self.second { item.key(); }
            }
        }
    """).tokenize()
    ).parse()
    classes = {declaration.name: ("probe", declaration) for declaration in program.declarations}
    method = next(member for member in classes["Owner"][1].members if member.name == "visit")
    bindings = _callable_bindings(method.body, method.params, "Owner", classes)
    references = Counter(
        _receiver_owner(node.obj, "Owner", scope, classes)
        for node, scope in _scoped_ast_nodes(method.body, "Owner", bindings, classes)
        if type(node).__name__ == "FieldAccessExpr" and node.field == "key"
    )
    assert references == {"First": 2, "Second": 2}


def test_reference_scanner_tracks_collection_values_through_members_and_locals() -> None:
    program = Parser(
        Lexer("""
        class First { public int key() { return 1; } }
        class Second { public int key() { return 2; } }
        class Owner {
            public Map<int, Second> entries;
            public Vector<First> items;
            public Map<int, Second> values() { return self.entries; }
            public void visit(Map<int, Second> source) {
                var found = self.entries.get(0);
                found.key();
                var mapped = self.values();
                mapped.get(0).key();
                self.values().get(0).key();
                source.get(0).key();
                self.items.get(0).key();
            }
        }
    """).tokenize()
    ).parse()
    classes = {declaration.name: ("probe", declaration) for declaration in program.declarations}
    method = next(member for member in classes["Owner"][1].members if member.name == "visit")
    bindings = _callable_bindings(method.body, method.params, "Owner", classes)
    references = Counter(
        _receiver_owner(node.obj, "Owner", scope, classes)
        for node, scope in _scoped_ast_nodes(method.body, "Owner", bindings, classes)
        if type(node).__name__ == "FieldAccessExpr" and node.field == "key"
    )
    assert references == {"First": 1, "Second": 4}


def test_reference_scanner_distinguishes_interface_implementations_with_shared_names() -> None:
    program = Parser(
        Lexer("""
        interface First { int load(); }
        interface Child extends First { int store(); }
        interface Other { int load(); }
        class Real implements Child {
            public int load() { return 1; }
            public int store() { return 2; }
            public int helper() { return 3; }
        }
        class Derived extends Real {}
        class Separate implements Other { public int load() { return 4; } }
        class Unrelated { public int load() { return 5; } }
    """).tokenize()
    ).parse()
    classes = {d.name: ("probe", d) for d in program.declarations if type(d).__name__ == "ClassDecl"}
    interfaces = {d.name: d for d in program.declarations if type(d).__name__ == "InterfaceDecl"}
    assert _interface_method_targets(classes, interfaces, "First", "load") == {("Real", "load")}
    assert _interface_method_targets(classes, interfaces, "Child", "load") == {("Real", "load")}
    assert _interface_method_targets(classes, interfaces, "Child", "store") == {("Real", "store")}
    assert _interface_method_targets(classes, interfaces, "Other", "load") == {("Separate", "load")}
    assert _interface_method_targets(classes, interfaces, "First", "helper") == set()


def test_every_unit_parses_and_behavior_files_have_complete_owners(environment: ConditionalEnvironment) -> None:
    missing_classes: list[str] = []
    for relative in EXPECTED_BTRC_FILES:
        declarations = _program(relative, environment).declarations
        if relative in STAGE_MANIFESTS or relative in PUBLIC_ENTRY_POINTS:
            continue
        if not any(type(declaration).__name__ == "ClassDecl" for declaration in declarations):
            missing_classes.append(relative)

    assert missing_classes == []

    classes = _class_declarations(environment)
    missing_owners = {relative: owner for relative, owner in REQUIRED_OWNER_BY_PATH.items() if owner not in classes}
    misplaced_owners = {
        relative: (owner, classes[owner][0])
        for relative, owner in REQUIRED_OWNER_BY_PATH.items()
        if owner in classes and classes[owner][0] != relative
    }
    assert missing_owners == {}
    assert misplaced_owners == {}


def test_call_lowering_has_one_typed_target_resolution_owner(environment: ConditionalEnvironment) -> None:
    calls = _path("ir/lowering/Calls.btrc").read_text()
    expressions = _path("ir/lowering/Expressions.btrc").read_text()
    operators = _path("analyzer/Operators.btrc").read_text()
    ownership_calls = _path("ir/lowering/ownership/Calls.btrc").read_text()
    statements = _path("ir/lowering/Statements.btrc").read_text()

    declarations = _program("ir/lowering/Calls.btrc", environment).declarations
    classes = {declaration.name for declaration in declarations if type(declaration).__name__ == "ClassDecl"}
    assert {
        "CallSignature",
        "CallTarget",
        "CallTargetResolver",
        "CallArgumentPlan",
        "CallLowerer",
    } <= classes
    assert "CallTargetResolver callTargets" in expressions
    assert "CallTargetResolver targets" in ownership_calls
    assert "callTargetResolvedParameters" not in expressions
    assert "paramsForCall" not in expressions
    assert "parametersFor" not in ownership_calls
    assert "self.expressions.lowerAssignedValueRaw(" not in statements
    assert 'mangled + "_new"' not in statements
    assert "replaceOptionalFallback" not in calls
    assert expressions.count("private bool replaceOptionalFallback(") == 1
    assert expressions.count("private string optionalResultVariable(") == 1
    assert expressions.count("private IRNode? optionalResultAssignment(") == 1
    assert expressions.count("private bool replaceOptionalResultDefinition(") == 1
    assert expressions.count("private bool replaceOptionalSequenceFallback(") == 1
    assert "resultName = alias;" in expressions
    assert "node.expr, resultName" in expressions
    assert "node.args().get(node.args().length - 1), resultName" in expressions
    assert "absentAssignment.right = fallback;" in expressions
    assert "definition.condition" not in expressions
    assert operators.count("private bool isOptionalValueExpression(") == 1
    assert "expression.kind == NK_CALL_EXPR" in operators
    assert "expression.callee.kind == NK_FIELD_ACCESS_EXPR" in operators


def test_default_helpers_share_call_claim_and_function_body_owners(environment: ConditionalEnvironment) -> None:
    definitions: dict[str, list[str]] = {
        "ensureDefaultHelper": [],
        "materializeDefaultHelper": [],
        "materializeDeferredClosure": [],
    }
    for relative in EXPECTED_BTRC_FILES:
        for declaration in _program(relative, environment).declarations:
            if type(declaration).__name__ != "ClassDecl":
                continue
            for member in declaration.members:
                if type(member).__name__ == "MethodDecl" and member.name in definitions:
                    definitions[member.name].append(f"{relative}:{declaration.name}")

    assert definitions == {
        "ensureDefaultHelper": ["ir/lowering/Calls.btrc:CallLowerer"],
        "materializeDefaultHelper": ["ir/lowering/Functions.btrc:FunctionLowerer"],
        "materializeDeferredClosure": ["ir/lowering/Functions.btrc:FunctionLowerer"],
    }
    calls = _path("ir/lowering/Calls.btrc").read_text()
    expressions = _path("ir/lowering/Expressions.btrc").read_text()
    functions = _path("ir/lowering/Functions.btrc").read_text()
    lowerer = _path("ir/lowering/Lowerer.btrc").read_text()
    assert "activeModule().functionDecls.push(declaration)" in calls
    assert "selfType.genericArgsMut().push(" in calls
    assert expressions.count("self.calls.ensureDefaultHelper(") == 1
    assert "self.calls.defaultHelperSymbol(" not in expressions
    assert "self.calls.takePendingDefaultHelpers()" in functions
    assert "activeModule().functions.push(definition)" in functions
    assert lowerer.count("self.functions.materializeDeferredClosure()") == 1


def test_gpu_calls_resolve_source_helpers_before_catalog_builtins() -> None:
    semantics = _path("analyzer/GPU.btrc").read_text()
    call = semantics.split("private GpuNode? call(Node call) {", 1)[1].split("private GpuNode? builtinCall", 1)[0]
    assert call.index("return self.helperCall(") < call.index("self.catalog.builtinFunction(name)")
    assert "return self.builtinCall(" in call
    for path in ("Wgsl", "Msl", "Ptx", "Spirv", "Dxbc"):
        source = _path(f"ir/gpu/{path}.btrc").read_text()
        assert "IRGpuModule" in source
        assert "GpuBodyTyper" not in source
        assert "generated.ast.Node" not in source


def test_member_indexes_share_analyzed_canonical_identity(environment: ConditionalEnvironment) -> None:
    definitions: list[str] = []
    for relative in EXPECTED_BTRC_FILES:
        for declaration in _program(relative, environment).declarations:
            if type(declaration).__name__ != "ClassDecl":
                continue
            definitions.extend(
                f"{relative}:{declaration.name}"
                for member in declaration.members
                if type(member).__name__ == "MethodDecl" and member.name == "memberKey"
            )

    assert definitions == ["analyzer/Models.btrc:Analyzed"]
    models = _path("analyzer/Models.btrc").read_text()
    declarations = _path("analyzer/Declarations.btrc").read_text()
    assert "class string memberKey(string owner, string member)" in models
    assert models.count("Analyzed.memberKey(") == 5
    assert declarations.count("Analyzed.memberKey(") == 2
    assert "DeclarationRegistry.memberKey(" not in declarations


def test_managed_instance_field_stores_have_one_typed_owner(environment: ConditionalEnvironment) -> None:
    owned_methods = {
        "planStaticFieldStore",
        "materializeStaticFieldStore",
        "planInstanceFieldStore",
        "materializeInstanceFieldStore",
    }
    definitions: list[str] = []
    for relative in EXPECTED_BTRC_FILES:
        for declaration in _program(relative, environment).declarations:
            if type(declaration).__name__ != "ClassDecl":
                continue
            definitions.extend(
                f"{relative}:{declaration.name}.{member.name}"
                for member in declaration.members
                if type(member).__name__ == "MethodDecl" and member.name in owned_methods
            )

    assert definitions == [
        "ir/lowering/ownership/ManagedTypes.btrc:ManagedTypeLowerer.planStaticFieldStore",
        "ir/lowering/ownership/ManagedTypes.btrc:ManagedTypeLowerer.materializeStaticFieldStore",
        "ir/lowering/ownership/ManagedTypes.btrc:ManagedTypeLowerer.planInstanceFieldStore",
        "ir/lowering/ownership/ManagedTypes.btrc:ManagedTypeLowerer.materializeInstanceFieldStore",
    ]
    managed_types = _path("ir/lowering/ownership/ManagedTypes.btrc").read_text()
    expressions = _path("ir/lowering/Expressions.btrc").read_text()
    assert "member.kind != NK_FIELD_DECL" in managed_types
    assert 'member.access == "class"' in managed_types
    assert "self.managedValues.isClass(concreteReceiver)" in managed_types
    assert managed_types.count("DeclarationRegistry.propertyNeedsBacking(member)") == 1
    assert managed_types.count("DeclarationRegistry.propertyTargetUsesBacking(") == 1
    assert managed_types.count("self.context.currentPropertyBacking") == 1
    assert expressions.count("self.managedTypes.planStaticFieldStore(") == 1
    assert expressions.count("self.managedTypes.materializeStaticFieldStore(") == 1
    assert expressions.count("self.managedTypes.planInstanceFieldStore(") == 1
    assert expressions.count("self.managedTypes.materializeInstanceFieldStore(") == 1
    assert "self.managedLifetime.replaceEdge(" not in expressions


def test_static_initializer_classification_is_typed_and_storage_owned(environment: ConditionalEnvironment) -> None:
    relative = "analyzer/validation/Storage.btrc"
    declarations = _program(relative, environment).declarations
    category = next(
        declaration
        for declaration in declarations
        if type(declaration).__name__ == "EnumDecl" and declaration.name == "StaticInitializerCategory"
    )
    assert [value.name for value in category.values] == [
        "STATIC_INITIALIZER_INVALID",
        "STATIC_INITIALIZER_INTEGER",
        "STATIC_INITIALIZER_ARITHMETIC",
        "STATIC_INITIALIZER_ADDRESS",
    ]

    validator = next(
        declaration
        for declaration in declarations
        if type(declaration).__name__ == "ClassDecl" and declaration.name == "StorageValidator"
    )
    classifier = next(member for member in validator.members if member.name == "staticInitializerCategory")
    assert classifier.return_type.base == "StaticInitializerCategory"
    assert re.search(r"\bSC_(?:INVALID|INTEGER|ARITHMETIC|ADDRESS)\b", _path(relative).read_text()) is None

    storage = _path(relative).read_text()
    declaration_source = _path("analyzer/validation/Declarations.btrc").read_text()
    assert "bool hasStaticStorage = isGlobal" in storage
    assert "!self.staticInitializer(" in storage
    assert "self.storage.staticInitializer(" in declaration_source
    assert "StaticInitializerCategory" not in declaration_source
    assert "staticInitializerCategory(" not in declaration_source


def test_static_initializer_lowering_uses_structured_constant_operators() -> None:
    expressions = _path("ir/lowering/Expressions.btrc").read_text()
    statements = _path("ir/lowering/Statements.btrc").read_text()
    static_lowering = expressions[
        expressions.index("private IRNode lowerStaticBinaryInitializer(") : expressions.index(
            "/* Bounded-depth lowering for long left-associated string concatenations. */"
        )
    ]

    for constructor in (
        "IRNode.binary(",
        "IRNode.unary(",
        "IRNode.cast(",
        "IRNode.ternary(",
        "IRNode.addressOf(",
        "IRNode.indexAccess(",
    ):
        assert constructor in static_lowering
    assert "__btrc_div" not in static_lowering
    assert "__btrc_mod" not in static_lowering
    assert statements.count("self.expressions.lowerStaticInitializer(") >= 3

    runtime_numeric = expressions[
        expressions.index("public IRNode lowerNumericValues(") : expressions.index(
            "public IRNode lowerNumericComparisonValues("
        )
    ]
    assert 'if (op == "/" || op == "%")' in runtime_numeric
    assert 'string helper = "__btrc_div";' in runtime_numeric
    assert 'if (op == "%") { helper = "__btrc_mod"; }' in runtime_numeric


def test_expression_lowering_has_no_uninitialized_managed_ir_locals() -> None:
    offenders = {
        relative: match.group(0).strip()
        for relative in EXPECTED_BTRC_FILES
        for match in re.finditer(
            r"(?m)^\s*IRNode\s+[A-Za-z_][A-Za-z0-9_]*\s*;",
            _without_comments(_path(relative).read_text()),
        )
    }
    assert offenders == {}


def test_ir_binary_nodes_use_the_canonical_typed_kind(environment: ConditionalEnvironment) -> None:
    model = _program("ir/Model.btrc", environment)
    ir_kind = next(
        declaration
        for declaration in model.declarations
        if type(declaration).__name__ == "EnumDecl" and declaration.name == "IRKind"
    )
    variants = {value.name for value in ir_kind.values}
    assert "IRK_BINOP" in variants
    assert "IRK_BINARY" not in variants
    assert all(re.search(r"\bIRK_BINARY\b", _path(relative).read_text()) is None for relative in EXPECTED_BTRC_FILES)


def test_concurrency_requires_the_contexts_bound_module() -> None:
    context = _path("ir/lowering/Context.btrc").read_text()
    concurrency = _path("ir/lowering/Concurrency.btrc").read_text()
    assert "public IRModule activeModule()" in context
    assert "if (self.module == null)" in context
    assert "IRModule module = self.context.activeModule();" in concurrency
    assert "self.context.module.functions" not in concurrency


def test_same_owner_method_calls_are_explicitly_qualified(environment: ConditionalEnvironment) -> None:
    unqualified: list[str] = []
    for relative in EXPECTED_BTRC_FILES:
        for declaration in _program(relative, environment).declarations:
            if type(declaration).__name__ != "ClassDecl":
                continue
            methods = [member for member in declaration.members if type(member).__name__ == "MethodDecl"]
            method_names = {method.name for method in methods if not method.is_constructor}
            for method in methods:
                for node in _ast_nodes(method.body):
                    if type(node).__name__ != "CallExpr":
                        continue
                    callee = node.callee
                    if type(callee).__name__ == "Identifier" and callee.name in method_names:
                        unqualified.append(f"{relative}:{node.line} {declaration.name}.{method.name} -> {callee.name}")

    assert unqualified == []


def test_only_explicit_external_probes_are_definition_only(environment: ConditionalEnvironment) -> None:
    classes = _class_declarations(environment)
    interfaces = {
        declaration.name: declaration
        for relative in EXPECTED_BTRC_FILES
        for declaration in _program(relative, environment).declarations
        if type(declaration).__name__ == "InterfaceDecl"
    }
    methods = {
        (owner, member.name): member
        for owner, (_, declaration) in classes.items()
        for member in declaration.members
        if type(member).__name__ == "MethodDecl"
    }
    references: Counter[tuple[str, str]] = Counter()
    unresolved_names: set[str] = set()

    def count_callable(body: object, parameters: list[object], current: str | None) -> None:
        bindings = _callable_bindings(body, parameters, current, classes)
        for node, scope in _scoped_ast_nodes(body, current, bindings, classes):
            if type(node).__name__ == "FieldAccessExpr":
                owner = _receiver_owner(node.obj, current, scope, classes)
                target = _declaring_method(classes, owner, node.field)
                if target is None:
                    implementations = _interface_method_targets(classes, interfaces, owner, node.field)
                    if implementations:
                        references.update(implementations)
                    else:
                        unresolved_names.add(node.field)
                else:
                    references[(target[0], target[1].name)] += 1
            elif (
                current is not None and type(node).__name__ == "CallExpr" and type(node.callee).__name__ == "Identifier"
            ):
                target = _declaring_method(classes, current, node.callee.name)
                if target is not None:
                    references[(target[0], target[1].name)] += 1

    for _, declaration in classes.values():
        for member in declaration.members:
            if type(member).__name__ == "MethodDecl" and member.body is not None:
                count_callable(member.body, member.params, declaration.name)
            elif type(member).__name__ == "FieldDecl" and member.initializer is not None:
                # A field initializer runs in every constructor, so a call in it is a use.
                count_callable(member.initializer, [], declaration.name)
    for relative in EXPECTED_BTRC_FILES:
        for declaration in _program(relative, environment).declarations:
            if type(declaration).__name__ == "FunctionDecl" and declaration.body is not None:
                count_callable(declaration.body, declaration.params, None)

    identities_by_name: dict[str, set[tuple[str, str]]] = {}
    for identity in methods:
        identities_by_name.setdefault(identity[1], set()).add(identity)
    for name in unresolved_names:
        identities = identities_by_name.get(name, set())
        if len(identities) == 1:
            references[next(iter(identities))] += 1

    definition_only = {
        identity
        for identity, method in methods.items()
        if method.body is not None
        and not method.is_abstract
        and not method.is_constructor
        # ARC calls destructors implicitly, just as construction calls constructors.
        and method.name != "__del__"
        and references[identity] == 0
    }
    assert definition_only == INTENTIONAL_DEFINITION_ONLY_METHODS


def test_lexer_owns_its_cursor_and_literal_scanning(environment: ConditionalEnvironment) -> None:
    declarations = _program("lexer/Lexer.btrc", environment).declarations
    classes = [declaration for declaration in declarations if type(declaration).__name__ == "ClassDecl"]

    assert [declaration.name for declaration in classes] == ["Lexer"]
    lexer = classes[0]
    fields = [member for member in lexer.members if type(member).__name__ == "FieldDecl"]
    methods = [member for member in lexer.members if type(member).__name__ == "MethodDecl"]

    assert {field.name for field in fields if field.access == "public"} == {"failed", "diagnostic"}
    assert {field.name for field in fields if field.access == "private"} == {
        "source",
        "sourceLen",
        "grammar",
        "pos",
        "line",
        "col",
        "tokens",
        "docBlocks",
        "complete",
    }
    assert {method.name for method in methods if method.access == "public"} == {"Lexer", "tokenize", "docComments"}
    assert {"readNumber", "readString", "readChar", "readFstring", "appendEscape"} <= {
        method.name for method in methods if method.access == "private"
    }
    assert not any(parameter.type.base == "Lexer" for method in methods for parameter in method.params)


def test_stage_manifests_are_import_only_and_no_source_is_textually_included() -> None:
    included_sources = {
        relative: _BTRC_INCLUDE.findall(_without_comments(_path(relative).read_text()))
        for relative in EXPECTED_BTRC_FILES
        if _BTRC_INCLUDE.search(_without_comments(_path(relative).read_text()))
    }
    assert included_sources == {}

    for relative in STAGE_MANIFESTS:
        body = _without_comments(_path(relative).read_text())
        statements = [line.strip() for line in body.splitlines() if line.strip()]
        assert statements
        assert all(re.fullmatch(r"import\s+[^;]+;", statement) for statement in statements), relative


def test_imports_resolve_form_a_dag_and_reach_every_unit() -> None:
    graph = _import_graph()

    assert _cycle_residue(graph) == set()

    reachable: set[str] = set()
    pending = list(PUBLIC_ENTRY_POINTS)
    while pending:
        relative = pending.pop()
        if relative in reachable:
            continue
        reachable.add(relative)
        pending.extend(graph[relative])

    assert reachable == EXPECTED_BTRC_FILES


def test_retained_collaborators_form_a_dag_without_composition_root_leaks(environment: ConditionalEnvironment) -> None:
    graph = _retained_owner_graph(environment)

    assert _cycle_residue(graph) == set()

    forbidden_roots = {"IRLowerer", "SemanticAnalyzer", "Compiler"}
    leaked_roots = {
        owner: sorted(dependencies & forbidden_roots)
        for owner, dependencies in graph.items()
        if dependencies & forbidden_roots
    }
    assert leaked_roots == {}
    assert graph["Compiler"] & {"CompilerPipeline"} == {"CompilerPipeline"}

    for state_name in ("LoweringContext", "SemanticValidationState"):
        retained_services = {
            dependency
            for dependency in graph[state_name]
            if dependency.endswith(
                (
                    "Analyzer",
                    "Catalog",
                    "Lowerer",
                    "Pipeline",
                    "Registry",
                    "Repository",
                    "Resolver",
                    "Semantics",
                    "Validator",
                )
            )
        }
        assert retained_services == set(), state_name


def test_hosted_abi_is_pipeline_owned_and_injected_only_into_query_owners() -> None:
    expected_owners = {
        "analyzer/Declarations.btrc",
        "analyzer/Expressions.btrc",
        "analyzer/Realtime.btrc",
        # The source-macro namespace asks which directives are the stdlib's (M2).
        "analyzer/SourceMacros.btrc",
        "analyzer/validation/Borrows.btrc",
        "analyzer/validation/Calls.btrc",
        "analyzer/validation/ControlFlow.btrc",
        "analyzer/validation/Declarations.btrc",
        "analyzer/validation/Names.btrc",
        "analyzer/validation/Ownership.btrc",
        # Goto's plain-C-object policy queries the generated hosted type names.
        "analyzer/validation/Types.btrc",
        "ir/lowering/Callables.btrc",
        "ir/lowering/Calls.btrc",
        "ir/lowering/Concurrency.btrc",
        "ir/lowering/Declarations.btrc",
        "ir/lowering/Expressions.btrc",
        "ir/lowering/Functions.btrc",
        "ir/lowering/ownership/Semantics.btrc",
        "ir/lowering/Statements.btrc",
        "ir/lowering/Strings.btrc",
        "ir/lowering/Types.btrc",
        # Callee classification asks whether a hosted function is callback-capable.
        "ir/optimization/exceptions/Effects.btrc",
        "pipeline/Pipeline.btrc",
    }
    actual_owners = {
        relative
        for relative in EXPECTED_BTRC_FILES
        if "private HostedAbiRepository hostedAbi;" in _path(relative).read_text()
    }
    assert actual_owners == expected_owners
    assert all("self.hostedAbi." in _path(relative).read_text() for relative in actual_owners)

    pipeline = _path("pipeline/Pipeline.btrc").read_text()
    analyzer = _path("analyzer/Analyzer.btrc").read_text()
    lowerer = _path("ir/lowering/Lowerer.btrc").read_text()
    models = _path("analyzer/Models.btrc").read_text()
    validation_state = _path("analyzer/validation/Types.btrc").read_text()
    hosted_abi = _path("analyzer/HostedAbi.btrc").read_text()
    declarations = _path("analyzer/Declarations.btrc").read_text()

    assert pipeline.count("HostedAbiRepository(") == 1
    assert "self.hostedAbi = HostedAbiRepository(" in pipeline
    assert "HostedAbiRepository" not in models
    # The state transports semantic facts; the following TypeValidator owns
    # ABI queries and receives the pipeline's repository through its constructor.
    state_declaration = validation_state.split("class SemanticValidationState", 1)[1].split("class TypeValidator", 1)[0]
    assert "hostedAbi" not in state_declaration
    assert "HostedAbiRepository(" not in validation_state
    assert "HostedAbiRepository" not in analyzer.split("public SemanticAnalyzer(", 1)[0]
    assert "HostedAbiRepository" not in lowerer.split("public IRLowerer(", 1)[0]
    assert "HostedAbiRepository" not in _path("ir/optimization/Optimizer.btrc").read_text()
    assert "IROptimizer(runtimeHelpers, ErrorEffectAnalysis(self.hostedAbi, runtimeHelpers))" in pipeline
    assert "lexicalBindingCName" not in models
    assert "string name, bool typeConflict" in hosted_abi
    assert "public string sourceFunctionSymbol(string name)" in declarations
    assert "class string sourceFunctionSymbol" not in declarations

    service_location = {
        relative: marker
        for relative in EXPECTED_BTRC_FILES
        for marker in (".analyzed.hostedAbi", ".state.analyzed.hostedAbi")
        if marker in _path(relative).read_text()
    }
    assert service_location == {}


def test_only_explicit_process_entry_points_have_top_level_behavior(environment: ConditionalEnvironment) -> None:
    actual: dict[str, list[str]] = {}
    for relative in EXPECTED_BTRC_FILES:
        functions = [
            declaration.name
            for declaration in _program(relative, environment).declarations
            if type(declaration).__name__ == "FunctionDecl"
        ]
        if functions:
            actual[relative] = functions

    assert actual == {relative: ["main"] for relative in PUBLIC_ENTRY_POINTS}


def test_retired_facades_and_parallel_compilers_cannot_return() -> None:
    combined = "\n".join(_path(relative).read_text() for relative in EXPECTED_BTRC_FILES)

    for retired in (
        "IRGen",
        "SemanticAnalyzerMixin",
        "CycleRuntimeSourceCatalog",
        "CycleRuntimeDependencyCatalog",
        "_UserGenericEmitter",
        "bindCollaborators",
        "bindGenerics",
    ):
        assert retired not in combined

    assert not any(
        "utils" in Path(relative).stem or "helpers" in Path(relative).stem for relative in EXPECTED_BTRC_FILES
    )


def test_pipeline_exposes_the_six_stage_ir_boundary_explicitly() -> None:
    pipeline = _path("pipeline/Pipeline.btrc").read_text()
    lowerer = _path("ir/lowering/Lowerer.btrc").read_text()
    optimizer = _path("ir/optimization/Optimizer.btrc").read_text()
    runtime_catalog = _path("ir/runtime/Catalog.btrc").read_text()
    effects = _path("ir/optimization/exceptions/Effects.btrc").read_text()
    guards = _path("ir/optimization/exceptions/Guards.btrc").read_text()
    cycle_boundaries = _path("ir/lowering/ownership/CycleBoundaries.btrc").read_text()
    context = _path("ir/lowering/Context.btrc").read_text()
    model = _path("ir/Model.btrc").read_text()

    lower_call = pipeline.index("IRModule module = lowerer.lower(program);")
    optimize_call = pipeline.index("optimizer.optimize(module, options.runDce);")
    emit_call = pipeline.index("emitter.emit(module)")
    assert lower_call < optimize_call < emit_call

    for forbidden in (
        "../optimization/",
        "../runtime/References.btrc",
        "setDceEnabled",
        "dceEnabled",
        "collectHelpers",
        "IROptimizer",
        "SetjmpSafetyPlanner",
        "CleanupSlotValidator",
        "installProgramBoundary",
    ):
        assert forbidden not in lowerer

    optimize = optimizer[
        optimizer.index("public void optimize(") : optimizer.index("private void eliminateUnreachable(")
    ]
    # The normative Stage 5 order (error-return-exceptions.md section 4.6), which
    # test_python_compiler_structure.py pins for the reference optimizer too.
    stage_five = (
        "RealtimeIRVerifier(module).validate(module);",
        "JavaAdapterValidator(module).validate();",
        "self.eliminateUnreachable(module",
        "GpuModuleVerifier.validate(module.gpuModule)",
        # Step 3: error effects, then the program entries' cycle drains.
        "self.applyErrorEffects(module)",
        "self.deleteUnneededProgramBoundaries(module, ",
        "self.eliminateDeadDeclarations(module)",
        "self.normalizeUnusedParameters(module)",
        "self.orderPrototypes(module)",
        "self.renumberAdapters(module)",
        "self.renumberTemporaries(module)",
        "materializeInto(",
    )
    whole_program = optimize[: optimize.index("public void optimizeModuleUnit(")]
    module_unit = optimize[
        optimize.index("public void optimizeModuleUnit(") : optimize.index("public Vector<string> unavailableHosted")
    ]
    for cascade in (whole_program, module_unit):
        positions = [cascade.index(step) for step in stage_five]
        assert positions == sorted(positions), cascade
    reachability = optimizer[
        optimizer.index("private void eliminateUnreachable(") : optimizer.index(
            "private void eliminateDeadDeclarations("
        )
    ]
    declarations = optimizer[
        optimizer.index("private void eliminateDeadDeclarations(") : optimizer.index("class bool isUnitLocalAdapter(")
    ]
    assert "if (gpuEntries) { self.pruneGpuEntries(module); }" in reachability
    assert "eliminateDeadExterns" not in reachability and "eliminateDeadTypeDeclarations" not in reachability
    assert declarations.index("self.eliminateDeadExterns(module);") < declarations.index(
        "self.eliminateDeadTypeDeclarations(module);"
    )
    assert "private GpuPipeline" not in optimizer

    # Cycle boundaries are installed by lowering; Stage 5 only deletes a
    # program entry's drains, and names no installer.
    functions = _path("ir/lowering/Functions.btrc").read_text()
    assert "self.cycleReturns.installProgramBoundary(fn);" in functions
    assert "self.cycleReturns.installBatchedReleaseBoundary(fn, " in functions
    assert "installProgramBoundary" not in optimizer
    assert "installBatchedReleaseBoundary" not in optimizer
    assert "public bool installProgramBoundary(IRFunction definition)" in cycle_boundaries

    assert "public void materializeInto(" in runtime_catalog
    assert "class CycleReturnBoundaryLowerer {" in cycle_boundaries
    # Return temporaries are allocated per function, collision-free against
    # the function's own declarations, not from the lowering counter.
    assert "private Map<string, bool> localNames" in cycle_boundaries
    assert "IRTemporaryNames" not in cycle_boundaries
    assert (
        "LoweringContext"
        not in cycle_boundaries[
            cycle_boundaries.index("class CycleReturnBoundaryLowerer {") : cycle_boundaries.index(
                "class CycleBoundaryLowerer {"
            )
        ]
    )
    assert "class IRTemporaryNames {" in model
    assert "public IRTemporaryNames temporaryNames;" in model
    assert "private IRTemporaryNames temporaryNameState;" in context
    assert "module.temporaryNames = self.temporaryNameState;" in context

    assert "private HostedAbiRepository hostedAbi;" in effects
    assert "GeneratedHostedAbiData" not in effects
    assert "var guards = ErrorGuardPruner(module, analysis, solution);" in optimizer
    assert "else { guards.prune(flows); }" in optimizer
    assert "ErrorEffectSolution solution" in guards
