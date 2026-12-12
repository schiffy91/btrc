"""Per-unit optimization for development builds.

A development build compiles the code being edited at a low level, so an edit
rebuilds quickly, and the rest at a higher one, so the program still runs at
speed. A generated unit is hot when one of the `.btrc` sources its `#line`
directives name declares `@realtime`, `@dsp` or `@gpu` code, or lies under a
hot path. With workspace paths, a unit that holds no code from a workspace
source is hot too: the standard library, the runtime and generated glue are
not edited while an app is, so they cost only a cold build. A native unit is
hot when its source lies under a hot path or outside the workspace.

Only debug builds stamp `#line`, and standard-library units may carry none;
such a unit counts as library code.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Iterable, Sequence
from pathlib import Path

# A `#line N "file.btrc"` directive. The emitter escapes `\` and `"` in names;
# a name holding a quote is not read, which keeps this scan of every unit fast.
_LINE = re.compile(rb'\n#line [0-9]+ "([^"\n]*\.btrc)"')
_ESCAPE = re.compile(r"\\(.)")
# Comments and string or character literals, which may mention an annotation
# without declaring one.
_INERT = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'', re.S)
_ANNOTATION = re.compile(r"@(?:realtime|dsp|gpu)(?![A-Za-z0-9_])")


class HotUnits:
    """Which units of one build compile at the hot optimization level."""

    def __init__(self, level: int, paths: Sequence[Path | str] = (), workspace: Sequence[Path | str] = ()) -> None:
        """`level` is the hot units' level; `paths` are hot files or directories;
        `workspace` holds the sources being edited."""
        if type(level) is not int or level not in range(4):
            raise ValueError("hot optimization must be an integer from 0 through 3")
        self.level = level
        self.paths = tuple(dict.fromkeys(self._canonical(str(path)) for path in paths))
        self.workspace = tuple(dict.fromkeys(self._canonical(str(path)) for path in workspace))
        self._sources: dict[str, tuple[bool, bool]] = {}
        self._lock = threading.Lock()

    @staticmethod
    def line_sources(raw: bytes) -> frozenset[str]:
        """The `.btrc` files a generated unit's `#line` directives name."""
        names = {match.decode("utf-8", errors="surrogateescape") for match in _LINE.findall(raw)}
        return frozenset(_ESCAPE.sub(r"\1", name) for name in names)

    @staticmethod
    def declares_hot_code(text: str) -> bool:
        """Whether BTRC source text declares `@realtime`, `@dsp` or `@gpu` code."""
        return _ANNOTATION.search(_INERT.sub(" ", text)) is not None

    @property
    def library_is_hot(self) -> bool:
        """Whether code from outside the workspace, such as the runtime, is hot."""
        return bool(self.workspace)

    def unit_is_hot(self, sources: Iterable[str]) -> bool:
        """Whether a generated unit built from these `.btrc` sources is hot."""
        edited = False
        for source in sources:
            hot, in_workspace = self._classify(source)
            if hot:
                return True
            edited = edited or in_workspace
        return self.library_is_hot and not edited

    def source_is_hot(self, source: str) -> bool:
        """Whether one `.btrc` source is hot by annotation or hot path."""
        return self._classify(source)[0]

    def native_is_hot(self, path: Path) -> bool:
        """Whether a native C, C++ or Objective-C unit is hot."""
        canonical = self._canonical(str(path))
        return self._under(canonical, self.paths) or (
            self.library_is_hot and not self._under(canonical, self.workspace)
        )

    def _classify(self, source: str) -> tuple[bool, bool]:
        """Whether a source is hot, and whether it lies in the workspace; each
        file is read once per build."""
        with self._lock:
            known = self._sources.get(source)
        if known is not None:
            return known
        canonical = self._canonical(source)
        in_workspace = self._under(canonical, self.workspace)
        hot = self._under(canonical, self.paths)
        if not hot and (in_workspace or not self.workspace):
            try:
                hot = self.declares_hot_code(Path(canonical).read_text(encoding="utf-8", errors="replace"))
            except OSError:
                hot = False
        result = (hot, in_workspace)
        with self._lock:
            self._sources[source] = result
        return result

    @staticmethod
    def _under(canonical: str, roots: tuple[str, ...]) -> bool:
        return any(canonical == root or canonical.startswith(root.rstrip(os.sep) + os.sep) for root in roots)

    @staticmethod
    def _canonical(path: str) -> str:
        return os.path.normcase(os.path.realpath(path))
