"""textDocument/formatting and rangeFormatting through the btrc-format engine."""

from lsprotocol import types as lsp

from src.devex.formatter import BtrcFormatter, StyleConfig
from src.devex.lsp.analysis.document import DocumentText
from src.devex.lsp.features.formatting import FormattingProvider
from src.devex.lsp.protocol.server import BtrcLanguageServer

UNFORMATTED = """\
class Point {
public int x;
\tpublic int y;
        public Point(int x, int y) { self.x = x; self.y = y; }
}

int main() {
Point p = Point(1, 2);
        return p.x;
}
"""
TABS = lsp.FormattingOptions(tab_size=4, insert_spaces=False)
SPACES = lsp.FormattingOptions(tab_size=2, insert_spaces=True)
PROVIDER = FormattingProvider()


def apply(source: str, edits: list[lsp.TextEdit]) -> str:
    """Apply protocol edits, last first, the way a client does."""

    text = DocumentText(source)
    lines = source.split("\n")

    def offset(position: lsp.Position) -> int:
        line = min(position.line, len(lines) - 1)
        prefix = sum(len(lines[index]) + 1 for index in range(line))
        return prefix + text.utf16_to_codepoint(lines[line], position.character)

    for edit in sorted(edits, key=lambda item: (item.range.start.line, item.range.start.character), reverse=True):
        source = source[: offset(edit.range.start)] + edit.new_text + source[offset(edit.range.end) :]
        lines = source.split("\n")
        text = DocumentText(source)
    return source


def test_document_edits_produce_the_formatter_output():
    edits, refusal = PROVIDER.format_document("/work/Point.btrc", UNFORMATTED, TABS)

    assert refusal is None
    assert apply(UNFORMATTED, edits) == BtrcFormatter().format(UNFORMATTED)


def test_document_edits_replace_only_the_lines_that_change():
    edits, _refusal = PROVIDER.format_document("/work/Point.btrc", UNFORMATTED, TABS)

    # Line 2 is already tab-indented and lines 0, 4, 5, 6 and 9 are already in place.
    assert [(edit.range.start.line, edit.range.end.line) for edit in edits] == [(1, 2), (3, 4), (7, 8), (8, 9)]
    assert all(edit.range.start.character == 0 and edit.range.end.character == 0 for edit in edits)


def test_client_indentation_options_choose_the_indent_style_and_width():
    edits, _refusal = PROVIDER.format_document("/work/Point.btrc", UNFORMATTED, SPACES)

    assert apply(UNFORMATTED, edits) == BtrcFormatter(StyleConfig(indent_style="spaces", indent_width=2)).format(
        UNFORMATTED
    )
    assert "  public int y;\n" in apply(UNFORMATTED, edits)


def test_formatted_source_needs_no_edits():
    formatted = BtrcFormatter().format(UNFORMATTED)

    assert PROVIDER.format_document("/work/Point.btrc", formatted, TABS) == ([], None)


def test_range_formatting_changes_only_the_selected_lines():
    selection = lsp.Range(start=lsp.Position(line=7, character=0), end=lsp.Position(line=7, character=5))

    edits, refusal = PROVIDER.format_range("/work/Point.btrc", UNFORMATTED, selection, TABS)
    result = apply(UNFORMATTED, edits)

    assert refusal is None
    assert result.split("\n")[7] == "\tPoint p = Point(1, 2);"
    # Every line outside the selection keeps its text.
    assert [line for index, line in enumerate(result.split("\n")) if index != 7] == [
        line for index, line in enumerate(UNFORMATTED.split("\n")) if index != 7
    ]


def test_a_selection_ending_at_column_zero_excludes_that_line():
    selection = lsp.Range(start=lsp.Position(line=7, character=0), end=lsp.Position(line=8, character=0))

    edits, _refusal = PROVIDER.format_range("/work/Point.btrc", UNFORMATTED, selection, TABS)

    assert [(edit.range.start.line, edit.range.end.line) for edit in edits] == [(7, 8)]


def test_a_source_that_does_not_parse_has_no_edits_and_says_why():
    edits, refusal = PROVIDER.format_document("/work/Broken.btrc", "int main( {\n", TABS)

    assert edits == []
    assert refusal is not None and refusal.startswith("btrc-format: /work/Broken.btrc:")
    assert "Expected parameter name" in refusal


def test_edits_reach_the_end_of_a_document_without_a_final_newline():
    source = "int main() {\nint x = 1;\nreturn x;\n}"

    edits, _refusal = PROVIDER.format_document("/work/Main.btrc", source, TABS)

    assert apply(source, edits) == "int main() {\n\tint x = 1;\n\treturn x;\n}"


def test_an_edit_that_reaches_the_end_of_the_document_ends_at_its_utf16_column():
    before = 'int x;\n  string s = "\U0001f600";'
    after = 'int x;\n\tstring s = "\U0001f600";'

    (edit,) = FormattingProvider.edits(before, after)

    # The emoji is two UTF-16 code units: 2 + 12 + 2 + 2.
    assert edit.range == lsp.Range(start=lsp.Position(line=1, character=0), end=lsp.Position(line=1, character=18))
    assert apply(before, [edit]) == after


class _Document:
    def __init__(self, source):
        self.source = source


class _Workspace:
    def __init__(self, source):
        self.source = source

    def get_text_document(self, _uri):
        return _Document(self.source)


def _server(monkeypatch, source):
    server = BtrcLanguageServer(debounce_seconds=0)
    messages = []
    monkeypatch.setattr(server.protocol, "_workspace", _Workspace(source), raising=False)
    monkeypatch.setattr(server, "window_log_message", messages.append, raising=False)
    return server, messages


def test_server_advertises_document_and_range_formatting():
    features = BtrcLanguageServer(debounce_seconds=0).protocol.fm.features

    assert lsp.TEXT_DOCUMENT_FORMATTING in features
    assert lsp.TEXT_DOCUMENT_RANGE_FORMATTING in features


def test_server_formats_the_open_buffer(monkeypatch):
    server, messages = _server(monkeypatch, UNFORMATTED)

    edits = server.format_document(
        lsp.DocumentFormattingParams(
            text_document=lsp.TextDocumentIdentifier(uri="file:///work/Point.btrc"), options=TABS
        )
    )

    assert apply(UNFORMATTED, edits) == BtrcFormatter().format(UNFORMATTED)
    assert messages == []


def test_server_formats_a_range_of_the_open_buffer(monkeypatch):
    server, _messages = _server(monkeypatch, UNFORMATTED)

    edits = server.format_range(
        lsp.DocumentRangeFormattingParams(
            text_document=lsp.TextDocumentIdentifier(uri="file:///work/Point.btrc"),
            range=lsp.Range(start=lsp.Position(line=1, character=0), end=lsp.Position(line=1, character=1)),
            options=TABS,
        )
    )

    assert [(edit.range.start.line, edit.new_text) for edit in edits] == [(1, "\tpublic int x;\n")]


def test_server_logs_a_refusal_and_returns_no_edits(monkeypatch):
    server, messages = _server(monkeypatch, "int main( {\n")

    edits = server.format_document(
        lsp.DocumentFormattingParams(
            text_document=lsp.TextDocumentIdentifier(uri="file:///work/Broken.btrc"), options=TABS
        )
    )

    assert edits is None
    assert len(messages) == 1
    assert messages[0].type == lsp.MessageType.Warning
    assert "btrc-format:" in messages[0].message and "Broken.btrc" in messages[0].message
