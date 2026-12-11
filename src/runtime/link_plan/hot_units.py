"""Per-unit optimization for development builds.

A development build compiles most units at a low level, so an edit rebuilds
quickly, and the units that carry signal-processing or GPU code at a higher
one, so the program still runs at speed. A generated unit is hot when one of
the `.btrc` sources its `#line` directives name declares `@realtime`, `@dsp`
or `@gpu` code, or lies under a hot path; a native unit is hot when its own
source lies under a hot path. Only debug builds stamp `#line`, so a build
without debug info finds no hot generated units.
"""

from __future__ import annotations

import os
import re
import threading
from collections.abc import Iterable, Sequence
from pathlib import Path

# A `#line N "file.btrc"` directive; the emitter escapes `\` and `"` in names.
_LINE = re.compile(rb'^#line [0-9]+ "((?:[^"\\\n]|\\.)*\.btrc)"$', re.M)
_ESCAPE = re.compile(r"\\(.)")
# Comments and string or character literals, which may mention an annotation
# without declaring one.
_INERT = re.compile(r'//[^\n]*|/\*.*?\*/|"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'', re.S)
_ANNOTATION = re.compile(r"@(?:realtime|dsp|gpu)(?![A-Za-z0-9_])")


class HotUnits:
    """Which units of one build compile at the hot optimization level."""

    def __init__(self, level: int, paths: Sequence[Path | str] = ()) -> None:
        """`level` is the hot units' level; `paths` are hot files or directories."""
        if type(level) is not int or level not in range(4):
            raise ValueError("hot optimization must be an integer from 0 through 3")
        self.level = level
        self.paths = tuple(dict.fromkeys(self._canonical(str(path)) for path in paths))
        self._sources: dict[str, bool] = {}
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

    def unit_is_hot(self, sources: Iterable[str]) -> bool:
        """Whether a generated unit built from these `.btrc` sources is hot."""
        return any(self.source_is_hot(source) for source in sources)

    def source_is_hot(self, source: str) -> bool:
        """Whether one `.btrc` source is hot; each file is read once per build."""
        with self._lock:
            known = self._sources.get(source)
        if known is not None:
            return known
        canonical = self._canonical(source)
        hot = self._under_paths(canonical)
        if not hot:
            try:
                hot = self.declares_hot_code(Path(canonical).read_text(encoding="utf-8", errors="replace"))
            except OSError:
                hot = False
        with self._lock:
            self._sources[source] = hot
        return hot

    def native_is_hot(self, path: Path) -> bool:
        """Whether a native C, C++ or Objective-C unit lies under a hot path."""
        return self._under_paths(self._canonical(str(path)))

    def _under_paths(self, canonical: str) -> bool:
        return any(canonical == path or canonical.startswith(path.rstrip(os.sep) + os.sep) for path in self.paths)

    @staticmethod
    def _canonical(path: str) -> str:
        return os.path.normcase(os.path.realpath(path))
