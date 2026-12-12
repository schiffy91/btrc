"""Exact production inventory and class ownership for the Python compiler.

The self-hosted compiler's tree is pinned by
``tests/unit/btrc/test_compiler_structure_contract.py``; this module pins the
Python side the same way, reading the normative tree from
``docs/design/compiler-structure.md`` so the document cannot drift from the
files on disk.
"""

from __future__ import annotations

import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[3]
PYTHON_COMPILER = REPO / "src/compiler/python"
EXPECTED_FILE_COUNT = 123
INVENTORY_DOCUMENTS = {
    "docs/design/compiler-structure.md": "The Python compiler contains exactly 123 production `.py` files:",
}
# Thin process and package entry points are the only module-level functions.
MODULE_LEVEL_FUNCTIONS = {
    "__init__.py": {"__getattr__"},
    "main.py": {"main"},
}


def _actual_files() -> set[str]:
    return {
        path.relative_to(REPO).as_posix() for path in PYTHON_COMPILER.rglob("*.py") if "__pycache__" not in path.parts
    }


def _documented_files(document: str, marker: str) -> set[str]:
    text = (REPO / document).read_text(encoding="utf-8")
    start = text.index("```text", text.index(marker)) + len("```text")
    block = text[start : text.index("```", start)]
    files: set[str] = set()
    stack: list[tuple[int, str]] = []
    for line in block.splitlines():
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        name = line.split()[0]
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if name.endswith("/"):
            stack.append((indent, name.rstrip("/")))
            continue
        files.add("/".join([*(part for _, part in stack), name]))
    return files


def test_python_compiler_tree_is_the_exact_documented_inventory() -> None:
    actual = _actual_files()

    assert len(actual) == EXPECTED_FILE_COUNT
    for document, marker in INVENTORY_DOCUMENTS.items():
        assert _documented_files(document, marker) == actual, document


def test_production_module_behavior_is_class_owned() -> None:
    loose: list[str] = []
    for relative in sorted(_actual_files()):
        tree = ast.parse((REPO / relative).read_text(encoding="utf-8"), filename=relative)
        allowed = MODULE_LEVEL_FUNCTIONS.get(relative.removeprefix("src/compiler/python/"), set())
        loose.extend(
            f"{relative}:{node.lineno}:{node.name}"
            for node in tree.body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name not in allowed
        )

    assert loose == []


def _owner_method(relative: str, owner: str, method: str) -> ast.FunctionDef:
    tree = ast.parse((PYTHON_COMPILER / relative).read_text(encoding="utf-8"), filename=relative)
    cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == owner)
    return next(node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == method)


def _self_calls(function: ast.FunctionDef) -> list[str]:
    """The methods ``function`` calls on ``self``, in source order."""
    calls = [
        node
        for node in ast.walk(function)
        if isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and isinstance(node.func.value, ast.Name)
        and node.func.value.id == "self"
    ]
    return [node.func.attr for node in sorted(calls, key=lambda node: (node.lineno, node.col_offset))]


def test_stage_five_runs_the_normative_order() -> None:
    """error-return-exceptions.md section 4.6; the self-hosted pin is in test_compiler_structure_contract.py.

    Realtime verification, the order's first step, is IRVerifier.validate_schema,
    which the pipeline runs before the optimizer.
    """
    relative = "ir/optimization/optimizer.py"
    assert _self_calls(_owner_method(relative, "IROptimizer", "optimize")) == [
        "_prune_externs",  # a module unit's early pass; step 4 prunes again
        "_prune_program_reachability",
        "_prune_gpu_entries",
        # An archive without DCE still drops what no export reaches.
        "_prune_program_reachability",
        # Step 3: error effects, then the program entries' cycle drains.
        "_apply_error_effects",
        "_delete_unneeded_program_boundaries",
        # Step 4 reads the helpers the module would be emitted with.
        "_live_helpers",
        "_rematerialized_helpers",
        "_prune_declarations",
        "_normalize_unused_parameters",
        "_order_prototypes",
        "_renumber_adapters",
        "_renumber_temporaries",
        # Fallback ARC descriptors become file-scope constants before helpers
        # are chosen, as in Optimizer.btrc.
        "_hoist_arc_descriptors",
        "_materialize_runtime_support",
        "_remove_generated_preprocessor",
        "_refresh_hosted_runtime_headers",
    ]
    assert _self_calls(_owner_method(relative, "IROptimizer", "_prune_declarations")) == [
        "_prune_program_reachability",
        "_prune_gpu_entries",
        "_live_helpers",
        "_prune_externs",
        "_prune_types",
    ]
    assert _self_calls(_owner_method(relative, "IROptimizer", "_materialize_runtime_support")) == [
        "_rematerialized_helpers",
        "_live_helpers",
    ]
    # Cycle boundaries are installed by lowering; Stage 5 only deletes a
    # program entry's drains, and names no installer.
    optimizer = (PYTHON_COMPILER / relative).read_text(encoding="utf-8")
    assert "install_program_boundary" not in optimizer
    assert "install_batched_release_boundary" not in optimizer
    functions = (PYTHON_COMPILER / "ir/lowering/functions.py").read_text(encoding="utf-8")
    assert "CycleReturnBoundaryLowerer.install_program_boundary(function)" in functions
    assert "CycleReturnBoundaryLowerer.install_batched_release_boundary(function)" in functions
    for stage, calls in (("application/pipeline.py", "optimize"), ("application/modules.py", "optimize_unit")):
        owner = "CompilationPipeline" if stage.endswith("pipeline.py") else "ModuleUnitCompiler"
        source = ast.unparse(_owner_method(stage, owner, calls))
        assert source.index("validate_schema()") < source.index("IROptimizer(")
