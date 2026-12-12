"""Compile Windows resource scripts (.rc) into one COFF object.

btrc's builder compiles `language = "rc"` units itself, so every Windows row
and toolchain (zig, MinGW, an MSVC SDK) links the same bytes. The object has
the shape Microsoft's cvtres writes: the resource directory in `.rsrc$01`, the
resource data in `.rsrc$02`, and one ADDR32NB relocation from each directory
data entry to its data. Every Windows linker merges these into `.rsrc`.

The scripts are a subset of the resource-definition language, enough for
resources whose data is a file:

    // A comment, or /* a comment */
    LANGUAGE 0x09, 0x01
    1 24 "Application.manifest"
    Logo RCDATA "logo.png"

A resource is a name (a number or an identifier), a type (a number, RCDATA, or
an identifier naming a type of the program's own) and a quoted file name. The
file is read relative to the script and must sit in its directory or below.
LANGUAGE sets the language of the resources after it, 0x0409 until then, as
rc.exe's default. There is no preprocessor, so the RT_* macros of winuser.h
are not names here: the script writes their numbers. Resources that rc.exe
converts from another format (ICON, BITMAP, DIALOG, VERSIONINFO and the like)
are refused.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import ClassVar


class ResourceScriptError(ValueError):
    """A resource script is outside the supported subset or names a bad file."""


@dataclass(frozen=True, slots=True)
class Resource:
    type: int | str
    name: int | str
    language: int
    data: bytes


class ResourceScript:
    """Parse one script into resources, in the order it declares them."""

    # Statements rc.exe builds from structured text or converts from another format.
    CONVERTED = frozenset(
        {
            "ACCELERATORS",
            "BITMAP",
            "CURSOR",
            "DIALOG",
            "DIALOGEX",
            "DLGINCLUDE",
            "FONT",
            "HTML",
            "ICON",
            "MENU",
            "MENUEX",
            "MESSAGETABLE",
            "PLUGPLAY",
            "STRINGTABLE",
            "TEXTINCLUDE",
            "TOOLBAR",
            "VERSIONINFO",
            "VXD",
        }
    )
    RCDATA = 10
    DEFAULT_LANGUAGE = 0x0409
    _TOKEN = re.compile(
        r"""
        (?P<space>\s+)
        | (?P<line>//[^\n]*)
        | (?P<block>/\*.*?\*/)
        | (?P<string>"(?:[^"\n]|"")*")
        | (?P<number>0[xX][0-9A-Fa-f]+|[0-9]+)
        | (?P<word>[A-Za-z_][A-Za-z0-9_]*)
        | (?P<comma>,)
        """,
        re.VERBOSE | re.DOTALL,
    )

    def __init__(self, path: Path) -> None:
        self.path = path
        try:
            self.text = path.read_bytes().decode("utf-8")
        except (OSError, UnicodeDecodeError) as error:
            raise ResourceScriptError(f"{path}: cannot be read as UTF-8: {error}") from error

    def _tokens(self) -> list[tuple[str, str, int]]:
        tokens: list[tuple[str, str, int]] = []
        position = 0
        while position < len(self.text):
            match = self._TOKEN.match(self.text, position)
            line = self.text.count("\n", 0, position) + 1
            if match is None:
                if self.text[position] == "#":
                    raise self._error(line, "has no preprocessor; write resource types as numbers")
                raise self._error(line, f"has an unexpected {self.text[position]!r}")
            kind = match.lastgroup or ""
            if kind not in {"space", "line", "block"}:
                tokens.append((kind, match.group(), line))
            position = match.end()
        return tokens

    def _error(self, line: int, message: str) -> ResourceScriptError:
        return ResourceScriptError(f"{self.path}:{line}: {message}")

    def _number(self, token: tuple[str, str, int], limit: int, what: str) -> int:
        value = int(token[1], 0)
        if value > limit:
            raise self._error(token[2], f"{what} {token[1]} is larger than {limit}")
        return value

    def _identifier(self, token: tuple[str, str, int], what: str) -> int | str:
        kind, text, line = token
        if kind == "number":
            return self._number(token, 0xFFFF, what)
        if kind != "word":
            raise self._error(line, f"expects a {what}, not {text!r}")
        if text.upper().startswith("RT_"):
            raise self._error(line, f"{text} is a winuser.h macro; write its number")
        if text.upper() in self.CONVERTED:
            raise self._error(line, f"{text} resources are not supported; only file resources are")
        return text.upper()

    def _file(self, token: tuple[str, str, int]) -> bytes:
        kind, text, line = token
        if kind != "string":
            raise self._error(line, f"expects a quoted file name, not {text!r}")
        name = text[1:-1].replace('""', '"').replace("\\", "/")
        relative = Path(name)
        if not name or relative.is_absolute() or ".." in relative.parts:
            raise self._error(line, f"file {name!r} must be a relative path inside the script's directory")
        candidate = self.path.parent / relative
        base = self.path.parent.resolve()
        try:
            resolved = candidate.resolve(strict=True)
            if not resolved.is_relative_to(base) or not resolved.is_file():
                raise self._error(line, f"file {name!r} must be a regular file inside the script's directory")
            return resolved.read_bytes()
        except OSError as error:
            raise self._error(line, f"file {name!r} cannot be read: {error}") from error

    def resources(self) -> list[Resource]:
        tokens = self._tokens()
        language = self.DEFAULT_LANGUAGE
        found: list[Resource] = []
        index = 0
        while index < len(tokens):
            first = tokens[index]
            if first[0] == "word" and first[1].upper() == "LANGUAGE":
                window = tokens[index + 1 : index + 4]
                if len(window) != 3 or window[0][0] != "number" or window[1][0] != "comma" or window[2][0] != "number":
                    raise self._error(first[2], "LANGUAGE expects a primary and a sublanguage number")
                primary = self._number(window[0], 0x3FF, "primary language")
                sublanguage = self._number(window[2], 0x3F, "sublanguage")
                language = sublanguage << 10 | primary
                index += 4
                continue
            window = tokens[index : index + 3]
            if len(window) != 3:
                raise self._error(first[2], "expects a name, a type and a quoted file name")
            name = self._identifier(window[0], "resource name")
            type_token = window[1]
            resource_type = (
                self.RCDATA
                if type_token[0] == "word" and type_token[1].upper() == "RCDATA"
                else self._identifier(type_token, "resource type")
            )
            found.append(Resource(resource_type, name, language, self._file(window[2])))
            index += 3
        return found


class ResourceObject:
    """Lay resources out as a COFF object for one Windows machine."""

    # Machine and ADDR32NB relocation type.
    MACHINES: ClassVar[Mapping[str, tuple[int, int]]] = MappingProxyType(
        {"x86_64": (0x8664, 3), "aarch64": (0xAA64, 2)}
    )
    SECTION_FLAGS = 0x40000040  # initialized data, readable

    def __init__(self, resources: list[Resource], architecture: str) -> None:
        if architecture not in self.MACHINES:
            raise ResourceScriptError(f"resources have no COFF machine for {architecture}")
        self.machine, self.relocation = self.MACHINES[architecture]
        tree: dict[int | str, dict[int | str, dict[int, bytes]]] = {}
        for resource in resources:
            languages = tree.setdefault(resource.type, {}).setdefault(resource.name, {})
            if resource.language in languages:
                raise ResourceScriptError(
                    f"resource {resource.name} of type {resource.type} is declared twice "
                    f"for language 0x{resource.language:04x}"
                )
            languages[resource.language] = resource.data
        self.tree = tree

    @staticmethod
    def _ordered(keys) -> list:
        """Named entries first, by their UTF-16 text, then numbered entries ascending."""
        names = sorted((key for key in keys if isinstance(key, str)), key=lambda key: key.encode("utf-16-le"))
        return [*names, *sorted(key for key in keys if isinstance(key, int))]

    def encode(self) -> bytes:
        types = self._ordered(self.tree)
        pairs = [(kind, name) for kind in types for name in self._ordered(self.tree[kind])]
        leaves = [(kind, name, language) for kind, name in pairs for language in sorted(self.tree[kind][name])]

        def table_size(entries: int) -> int:
            return 16 + 8 * entries

        # Directory tables breadth first, then data entries, then strings.
        name_tables: dict[int | str, int] = {}
        language_tables: dict[tuple[int | str, int | str], int] = {}
        offset = table_size(len(types))
        for kind in types:
            name_tables[kind] = offset
            offset += table_size(len(self.tree[kind]))
        for kind, name in pairs:
            language_tables[(kind, name)] = offset
            offset += table_size(len(self.tree[kind][name]))
        entries: dict[tuple[int | str, int | str, int], int] = {}
        for leaf in leaves:
            entries[leaf] = offset
            offset += 16
        strings: dict[str, int] = {}
        for key in [*types, *(name for _, name in pairs)]:
            if isinstance(key, str) and key not in strings:
                strings[key] = offset
                offset += 2 + len(key.encode("utf-16-le"))
        directory = bytearray(offset + (-offset % 4))

        def label(key: int | str) -> int:
            return 0x80000000 | strings[key] if isinstance(key, str) else key

        def table(at: int, rows: list[tuple[int | str, int]]) -> None:
            named = sum(isinstance(key, str) for key, _ in rows)
            struct.pack_into("<IIHHHH", directory, at, 0, 0, 0, 0, named, len(rows) - named)
            for index, (key, target) in enumerate(rows):
                struct.pack_into("<II", directory, at + 16 + 8 * index, label(key), target)

        table(0, [(kind, 0x80000000 | name_tables[kind]) for kind in types])
        for kind in types:
            table(
                name_tables[kind],
                [(name, 0x80000000 | language_tables[(kind, name)]) for name in self._ordered(self.tree[kind])],
            )
        for kind, name in pairs:
            table(
                language_tables[(kind, name)],
                [(language, entries[(kind, name, language)]) for language in sorted(self.tree[kind][name])],
            )
        for key, at in strings.items():
            encoded = key.encode("utf-16-le")
            struct.pack_into("<H", directory, at, len(encoded) // 2)
            directory[at + 2 : at + 2 + len(encoded)] = encoded

        data = bytearray()
        placements: list[tuple[int, int]] = []  # data entry offset, data offset
        for leaf in leaves:
            payload = self.tree[leaf[0]][leaf[1]][leaf[2]]
            placements.append((entries[leaf], len(data)))
            struct.pack_into("<IIII", directory, entries[leaf], 0, len(payload), 0, 0)
            data += payload + bytes(-len(payload) % 8)

        # File header, two section headers, the directory and its relocations, the data, symbols.
        directory_at = 20 + 2 * 40
        relocations_at = directory_at + len(directory)
        data_at = relocations_at + 10 * len(placements)
        data_at += -data_at % 8
        symbols_at = data_at + len(data)
        symbols = bytearray()

        def symbol(name: bytes, value: int, section: int, auxiliary: bytes = b"") -> None:
            symbols.extend(struct.pack("<8sIhHBB", name, value, section, 0, 3, 1 if auxiliary else 0) + auxiliary)

        def section_auxiliary(length: int, relocations: int) -> bytes:
            return struct.pack("<IHHIHB3x", length, relocations, 0, 0, 0, 0)

        symbol(b".rsrc$01", 0, 1, section_auxiliary(len(directory), len(placements)))
        symbol(b".rsrc$02", 0, 2, section_auxiliary(len(data), 0))
        first_data_symbol = 4
        relocations = bytearray()
        for index, (entry, at) in enumerate(placements):
            symbol(f"$R{at:06X}".encode("ascii"), at, 2)
            relocations += struct.pack("<IIH", entry, first_data_symbol + index, self.relocation)
        symbol_count = len(symbols) // 18

        header = struct.pack("<HHIIIHH", self.machine, 2, 0, symbols_at, symbol_count, 0, 0)
        sections = struct.pack(
            "<8sIIIIIIHHI",
            b".rsrc$01",
            0,
            0,
            len(directory),
            directory_at,
            relocations_at,
            0,
            len(placements),
            0,
            self.SECTION_FLAGS,
        ) + struct.pack("<8sIIIIIIHHI", b".rsrc$02", 0, 0, len(data), data_at, 0, 0, 0, 0, self.SECTION_FLAGS)
        body = bytearray(header + sections + directory + relocations)
        body += bytes(data_at - len(body))
        return bytes(body + data + symbols + struct.pack("<I", 4))


class WindowsResources:
    """The builder's entry point: every rc unit of one program into one object."""

    @staticmethod
    def compile(scripts: list[Path], architecture: str, output: Path) -> None:
        resources = [resource for script in scripts for resource in ResourceScript(script).resources()]
        if not resources:
            raise ResourceScriptError(f"{', '.join(map(str, scripts))}: declares no resources")
        output.write_bytes(ResourceObject(resources, architecture).encode())
