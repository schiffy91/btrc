"""Document and range formatting through the ``btrc-format`` engine."""

from __future__ import annotations

from dataclasses import replace

from lsprotocol import types as lsp

from src.devex.formatter import BtrcFormatter, FormatError, StyleConfig
from src.devex.lsp.analysis.document import DocumentText


class FormattingProvider:
    """Answer ``textDocument/formatting`` and ``textDocument/rangeFormatting``.

    The layout is ``btrc-format``'s default style with the client's
    indentation: ``insertSpaces`` and ``tabSize`` choose the indent style and
    width, as the protocol intends. Edits are the changed line runs, so text the
    formatter keeps is never replaced. A source the formatter refuses (a syntax
    error, or a range whose edit alone would change the token stream) yields no
    edits and a message saying why.
    """

    def __init__(self, base_style: StyleConfig | None = None) -> None:
        self.base_style = base_style or StyleConfig()

    def style(self, options: lsp.FormattingOptions | None) -> StyleConfig:
        if options is None:
            return self.base_style
        width = options.tab_size if isinstance(options.tab_size, int) and options.tab_size >= 1 else None
        return replace(
            self.base_style,
            indent_style="spaces" if options.insert_spaces else "tabs",
            indent_width=width or self.base_style.indent_width,
        )

    def format_document(
        self, path: str, source: str, options: lsp.FormattingOptions | None
    ) -> tuple[list[lsp.TextEdit], str | None]:
        """The edits that format ``source``, and why there are none when it is refused."""

        try:
            formatted = BtrcFormatter(self.style(options)).format(source, path)
        except FormatError as error:
            return [], self._refusal(path, error)
        return self.edits(source, formatted), None

    def format_range(
        self, path: str, source: str, selection: lsp.Range, options: lsp.FormattingOptions | None
    ) -> tuple[list[lsp.TextEdit], str | None]:
        """The edits that format the lines ``selection`` touches."""

        text = DocumentText(source)
        start = text.source_position(selection.start)
        end = text.source_position(selection.end)
        last = end.line if end.character > 0 or end.line == start.line else end.line - 1
        try:
            formatted = BtrcFormatter(self.style(options)).format_lines(source, start.line + 1, last + 1, path)
        except FormatError as error:
            return [], self._refusal(path, error)
        return self.edits(source, formatted), None

    @staticmethod
    def edits(before: str, after: str) -> list[lsp.TextEdit]:
        """One edit per changed run of lines, positioned in the client's UTF-16 columns."""

        if before == after:
            return []
        line_count = len(BtrcFormatter.physical_lines(before))
        end_of_document = FormattingProvider._end_position(before)
        return [
            lsp.TextEdit(
                range=lsp.Range(
                    start=FormattingProvider._line_start(start, line_count, end_of_document),
                    end=FormattingProvider._line_start(end, line_count, end_of_document),
                ),
                new_text="".join(replacement),
            )
            for start, end, replacement in BtrcFormatter.changed_runs(before, after)
        ]

    @staticmethod
    def _line_start(index: int, line_count: int, end_of_document: lsp.Position) -> lsp.Position:
        return lsp.Position(line=index, character=0) if index < line_count else end_of_document

    @staticmethod
    def _end_position(source: str) -> lsp.Position:
        line = source.count("\n")
        tail = source[source.rfind("\n") + 1 :]
        return lsp.Position(line=line, character=DocumentText.utf16_length(tail))

    @staticmethod
    def _refusal(path: str, error: FormatError) -> str:
        return f"btrc-format: {path}:{error.line}:{error.column}: {error}"
