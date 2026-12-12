"""Stage-five optimization owners."""

from collections.abc import Callable, Sequence
from typing import Any

from ..nodes import IRFunctionDef

# Every pass receives results in function order. The mapper may run the
# read-only analyses in parallel.
FunctionMap = Callable[[Sequence[IRFunctionDef], Callable[[IRFunctionDef], Any]], list[Any]]
