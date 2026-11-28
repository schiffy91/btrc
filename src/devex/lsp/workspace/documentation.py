"""The ``///`` and ``//!`` documentation of parsed units, for hover, completion and signature help.

A parse keeps its blocks in ``Program.doc_comments``, each with the position of
the declaration it documents (docs/design/doc-comments.md). ``UnitDocumentation``
binds one file's blocks to its declaration nodes; ``DocumentationIndex`` answers
for every unit one analysis composed, the stdlib's included, and resolves the
``@platform`` annotations in force on a declaration: its own, its type's, its
module's (``//!``) and its package's (``Package.btrc``), the innermost winning.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from types import MappingProxyType

# The six platforms of the @platform tag, as the wiki names them.
PLATFORM_NAMES = MappingProxyType(
    {
        "linux": "Linux",
        "macos": "macOS",
        "windows": "Windows",
        "ios": "iOS",
        "android": "Android",
        "web": "Web",
    }
)
# The levels whose annotation is a caveat worth showing.
CAVEAT_LEVELS = frozenset({"partial", "unsupported"})
# The declaration lists a documented node may hold (ast.asdl field names).
_MEMBER_LISTS = ("members", "methods", "fields", "values", "variants")
_TAG = re.compile(r"@([a-z]+)(?:[ \t]+|$)")
_FENCE = re.compile(r"^\s*```")
PACKAGE_DOCUMENTATION_FILE = "Package.btrc"
PACKAGE_MANIFEST = "btrc.toml"


@dataclass(frozen=True, slots=True)
class PlatformNote:
    """One ``@platform os level [reason]`` annotation."""

    platform: str
    level: str
    reason: str

    def markdown(self) -> str:
        name = PLATFORM_NAMES.get(self.platform, self.platform)
        return f"- {name}: {self.level}" + (f". {self.reason}" if self.reason else "")


@dataclass(frozen=True, slots=True)
class DocBlock:
    """One documentation block, read by the tag grammar of doc-comments.md."""

    description: str = ""
    params: tuple[tuple[str, str], ...] = ()
    returns: str = ""
    throws: tuple[str, ...] = ()
    see: tuple[str, ...] = ()
    platforms: tuple[PlatformNote, ...] = ()
    examples: tuple[tuple[str, str], ...] = ()

    @classmethod
    def parse(cls, text: str) -> DocBlock:
        """Split a block into its description and tags.

        A tag line starts, in its first column, with ``@`` and a lowercase
        name; every later line belongs to the latest tag. A line inside a code
        fence is never a tag line. Continuation lines of ``@param``,
        ``@returns``, ``@throws`` and ``@platform`` join with single spaces;
        an ``@example``'s lines are its code.
        """

        description: list[str] = []
        tags: list[tuple[str, str, list[str]]] = []
        fenced = False
        for line in text.split("\n"):
            match = None if fenced else _TAG.match(line)
            if match is not None:
                tags.append((match.group(1), line[match.end() :], []))
            elif tags:
                tags[-1][2].append(line)
            else:
                description.append(line)
            if _FENCE.match(line):
                fenced = not fenced
        params: list[tuple[str, str]] = []
        returns = ""
        throws: list[str] = []
        see: list[str] = []
        platforms: list[PlatformNote] = []
        examples: list[tuple[str, str]] = []
        for name, head, rest in tags:
            if name == "example":
                examples.append((head.strip(), cls._example_code(rest)))
                continue
            joined = " ".join(part.strip() for part in (head, *rest) if part.strip())
            if name == "param":
                parameter, _, meaning = joined.partition(" ")
                if parameter:
                    params.append((parameter, meaning.strip()))
            elif name == "returns":
                returns = joined
            elif name == "throws":
                throws.append(joined)
            elif name == "see":
                if joined:
                    see.append(joined.split()[0])
            elif name == "platform":
                words = joined.split(" ", 2)
                if len(words) >= 2 and words[0] in PLATFORM_NAMES:
                    platforms.append(PlatformNote(words[0], words[1], words[2] if len(words) > 2 else ""))
        return cls(
            description="\n".join(description).strip("\n"),
            params=tuple(params),
            returns=returns,
            throws=tuple(throws),
            see=tuple(see),
            platforms=tuple(platforms),
            examples=tuple(examples),
        )

    @staticmethod
    def _example_code(lines: list[str]) -> str:
        """An example's code: a fenced block's contents, or indented lines less one indent."""

        body = list(lines)
        while body and not body[-1].strip():
            body.pop()
        while body and not body[0].strip():
            body.pop(0)
        if body and _FENCE.match(body[0]):
            closing = next((index for index in range(len(body) - 1, 0, -1) if _FENCE.match(body[index])), len(body))
            return "\n".join(body[1:closing])
        return "\n".join(
            line[4:] if line.startswith("    ") else line[1:] if line.startswith("\t") else line for line in body
        )

    @property
    def summary(self) -> str:
        """The first paragraph of the description."""

        return self.description.split("\n\n", 1)[0].strip()

    def param(self, name: str) -> str | None:
        return next((text for parameter, text in self.params if parameter == name), None)

    def platform(self, platform: str) -> PlatformNote | None:
        return next((note for note in self.platforms if note.platform == platform), None)

    def markdown(self, caveats: tuple[PlatformNote, ...] = (), *, examples: bool = True) -> str:
        """The block as Markdown: description, tags, then the platform caveats in force."""

        sections: list[str] = []
        if self.description:
            sections.append(self.description)
        lines: list[str] = []
        if self.params:
            lines.append("**Parameters**")
            lines.extend(f"- `{name}`" + (f": {text}" if text else "") for name, text in self.params)
        if self.returns:
            lines.append(f"**Returns** {self.returns}")
        lines.extend(f"**Throws** {text}" for text in self.throws)
        if lines:
            sections.append("\n".join(lines))
        if caveats:
            sections.append("\n".join(["**Platforms**", *(note.markdown() for note in caveats)]))
        if self.see:
            sections.append("See also: " + ", ".join(f"`{symbol}`" for symbol in self.see))
        if examples:
            for title, code in self.examples:
                heading = f"**Example: {title}**\n" if title else "**Example**\n"
                sections.append(f"{heading}```btrc\n{code}\n```")
        return "\n\n".join(sections)


class UnitDocumentation:
    """The documentation blocks of one parsed file, bound to its declaration nodes."""

    def __init__(self, path: str, declarations: list, doc_comments: Iterable) -> None:
        self.path = path
        blocks = list(doc_comments)
        module = "\n\n".join(block.text for block in blocks if block.is_module)
        self.module = DocBlock.parse(module) if module else None
        targets = {
            (block.target_line, block.target_col): block.text
            for block in blocks
            if not block.is_module and block.target_line > 0
        }
        # id(node) -> (node, its block or None, the type that declares it or None)
        self._nodes: dict[int, tuple[object, DocBlock | None, object | None]] = {}
        for node, owner in self._walk(declarations, None):
            text = targets.get((getattr(node, "line", 0), getattr(node, "col", 0)))
            self._nodes[id(node)] = (node, DocBlock.parse(text) if text is not None else None, owner)

    @classmethod
    def _walk(cls, nodes: list, owner: object | None) -> Iterator[tuple[object, object | None]]:
        for node in nodes:
            yield node, owner
            for name in _MEMBER_LISTS:
                children = getattr(node, name, None)
                if isinstance(children, list):
                    yield from cls._walk(children, node)

    def entry(self, node: object) -> tuple[DocBlock | None, object | None] | None:
        """The block and declaring type of a node of this file, or None for a node of another file."""

        found = self._nodes.get(id(node))
        if found is None or found[0] is not node:
            return None
        return found[1], found[2]


class DocumentationIndex:
    """The documentation of every unit one analysis composed.

    ``package_documentation`` finds the ``//!`` block of the package that holds
    a file; it is asked lazily, the first time a declaration of that package
    is shown.
    """

    def __init__(
        self,
        units: Iterable,
        package_documentation: Callable[[str], DocBlock | None] | None = None,
    ) -> None:
        self._units = tuple(units)
        self._package_documentation = package_documentation
        self._declarations: dict[str, object] | None = None

    @classmethod
    def empty(cls) -> DocumentationIndex:
        return cls(())

    def declaration(self, name: str) -> object | None:
        """The first file-scope declaration named ``name`` in the composed units."""

        if self._declarations is None:
            declarations: dict[str, object] = {}
            for unit in self._units:
                for node in unit.decls:
                    declared = getattr(node, "name", None) or getattr(node, "alias", None)
                    if isinstance(declared, str) and declared:
                        declarations.setdefault(declared, node)
            self._declarations = declarations
        return self._declarations.get(name)

    def _find(self, node: object) -> tuple[UnitDocumentation, DocBlock | None, object | None] | None:
        if node is None:
            return None
        for unit in self._units:
            documentation = unit.documentation()
            entry = documentation.entry(node)
            if entry is not None:
                return documentation, entry[0], entry[1]
        return None

    def block(self, node: object) -> DocBlock | None:
        """The block written above ``node``, if any."""

        found = self._find(node)
        return found[1] if found else None

    def caveats(self, node: object) -> tuple[PlatformNote, ...]:
        """The ``partial`` and ``unsupported`` annotations in force on ``node``, innermost first per platform."""

        found = self._find(node)
        if found is None:
            return ()
        unit, block, owner = found
        owner_entry = unit.entry(owner) if owner is not None else None
        chain: list[DocBlock | None] = [block, owner_entry[0] if owner_entry else None, unit.module]
        if self._package_documentation is not None:
            chain.append(self._package_documentation(unit.path))
        notes: list[PlatformNote] = []
        for platform in PLATFORM_NAMES:
            note = next((entry.platform(platform) for entry in chain if entry and entry.platform(platform)), None)
            if note is not None and note.level in CAVEAT_LEVELS:
                notes.append(note)
        return tuple(notes)

    def markdown(self, node: object, *, examples: bool = True) -> str:
        """A declaration's documentation as Markdown, or "" when it has none and no caveat applies."""

        block = self.block(node) or DocBlock()
        return block.markdown(self.caveats(node), examples=examples)


class PackageDocumentation:
    """Find and read the ``Package.btrc`` block of the package that holds a file.

    A package is the nearest directory, from the file upwards, that holds a
    ``btrc.toml``; its description and package-wide ``@platform`` lines are
    the ``//!`` block of the ``Package.btrc`` beside that manifest. One
    instance serves one analysis, so each package is read once however many
    of its declarations a completion list shows.
    """

    def __init__(self, read_unit: Callable[[str], object | None]) -> None:
        self._read_unit = read_unit
        self._roots: dict[str, str | None] = {}
        self._blocks: dict[str, DocBlock | None] = {}

    def __call__(self, path: str) -> DocBlock | None:
        root = self._package_root(os.path.dirname(os.path.abspath(path)))
        if root is None:
            return None
        if root not in self._blocks:
            unit = self._read_unit(os.path.join(root, PACKAGE_DOCUMENTATION_FILE))
            self._blocks[root] = unit.documentation().module if unit is not None else None
        return self._blocks[root]

    def _package_root(self, directory: str) -> str | None:
        if directory in self._roots:
            return self._roots[directory]
        visited = []
        current = directory
        root = None
        while True:
            if current in self._roots:
                root = self._roots[current]
                break
            visited.append(current)
            if os.path.isfile(os.path.join(current, PACKAGE_MANIFEST)):
                root = current
                break
            parent = os.path.dirname(current)
            if parent == current:
                break
            current = parent
        for entry in visited:
            self._roots[entry] = root
        return root
