const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { createRequire } = require('node:module');
const test = require('node:test');
const extensionBuild = path.resolve(__dirname, '..', '..', '..', 'build', 'devex', 'vscode');
const extensionSource = path.resolve(__dirname, '..', '..', '..', 'src', 'devex', 'vscode');
const extensionRequire = createRequire(path.join(extensionBuild, 'package.json'));
const textmate = extensionRequire('vscode-textmate');
const oniguruma = extensionRequire('vscode-oniguruma');

async function loadGrammar() {
    const wasmPath = extensionRequire.resolve('vscode-oniguruma/release/onig.wasm');
    const wasm = fs.readFileSync(wasmPath).buffer;
    await oniguruma.loadWASM(wasm);

    const grammarPath = path.join(extensionSource, 'config', 'grammar.json');
    const rawGrammar = textmate.parseRawGrammar(
        fs.readFileSync(grammarPath, 'utf8'),
        grammarPath,
    );
    const registry = new textmate.Registry({
        onigLib: Promise.resolve({
            createOnigScanner: (sources) => new oniguruma.OnigScanner(sources),
            createOnigString: (source) => new oniguruma.OnigString(source),
        }),
        loadGrammar: async (scopeName) => scopeName === 'source.btrc' ? rawGrammar : null,
    });
    return registry.loadGrammar('source.btrc');
}

test('f-string interpolation scopes variable identifiers', async () => {
    const grammar = await loadGrammar();
    const line = 'var command = f"printf {label} >&2";';

    const tokens = grammar.tokenizeLine(line).tokens;
    const label = tokens.find((token) => line.slice(token.startIndex, token.endIndex) === 'label');

    assert(label);
    assert(label.scopes.includes('meta.interpolation.btrc'));
    assert(label.scopes.includes('variable.other.readwrite.btrc'));
});

test('f-string escaped braces are not interpolation', async () => {
    const grammar = await loadGrammar();
    const line = 'var command = f"printf {{label}} {label}";';

    const tokens = grammar.tokenizeLine(line).tokens;
    const escapedStart = line.indexOf('{{label}}');
    const escapedEnd = escapedStart + '{{label}}'.length;
    const escapedTokens = tokens.filter((token) => token.startIndex >= escapedStart && token.endIndex <= escapedEnd);
    const liveLabel = tokens.find((token) => line.slice(token.startIndex, token.endIndex) === 'label' && token.startIndex > escapedEnd);

    assert(escapedTokens.length > 0);
    assert(escapedTokens.every((token) => !token.scopes.includes('meta.interpolation.btrc')));
    assert(liveLabel);
    assert(liveLabel.scopes.includes('meta.interpolation.btrc'));
});

test('glob imports do not open an unterminated block comment', async () => {
    const grammar = await loadGrammar();
    const lines = [
        'import ./semu/core/*;',
        'import ./semu/cli/**;',
        'import Library.{Vector, Strings}',
        'import Library.*',
        'import "quoted/path.btrc";',
        '',
        'class SemuApp {',
        '    class int run(int argc, char** argv) { return main(argc, argv); }',
        '}',
        'string launcherNameFromProgram(string program) {',
        '    if (!base.startsWith("semu-")) {',
    ];

    let ruleStack = textmate.INITIAL;
    for (const line of lines) {
        const result = grammar.tokenizeLine(line, ruleStack);
        for (const token of result.tokens) {
            for (const scope of token.scopes) {
                assert(
                    !scope.startsWith('comment.block'),
                    `unexpected scope ${scope} on line ${JSON.stringify(line)}`,
                );
            }
        }
        ruleStack = result.ruleStack;
    }
});

test('import keyword is scoped keyword.control.import.btrc', async () => {
    const grammar = await loadGrammar();
    const lines = [
        'import Library.{Vector, Strings}',
        'import Library.*',
        'import Library.name',
        'import ./relative/path.btrc;',
        'import ./dir/*;',
        'import ./dir/**;',
        'import "quoted/path.btrc";',
    ];

    for (const line of lines) {
        const tokens = grammar.tokenizeLine(line).tokens;
        const keyword = tokens.find((token) => line.slice(token.startIndex, token.endIndex) === 'import');
        assert(keyword, `no import token in ${JSON.stringify(line)}`);
        assert(
            keyword.scopes.includes('keyword.control.import.btrc'),
            `${JSON.stringify(line)}: got scopes ${keyword.scopes.join(', ')}`,
        );
    }
});

test('real block comments still highlight and do not trigger the import rule', async () => {
    const grammar = await loadGrammar();

    const singleLine = 'int y = 0; /* block */ int z = 1;';
    const singleTokens = grammar.tokenizeLine(singleLine).tokens;
    const block = singleTokens.find((token) => singleLine.slice(token.startIndex, token.endIndex).includes('block'));
    assert(block);
    assert(block.scopes.includes('comment.block.btrc'));

    const first = grammar.tokenizeLine('/* import Library.*', textmate.INITIAL);
    assert(first.tokens.every((token) => token.scopes.includes('comment.block.btrc')));
    assert(first.tokens.every((token) => !token.scopes.includes('keyword.control.import.btrc')));

    const second = grammar.tokenizeLine('still comment */', first.ruleStack);
    const still = second.tokens.find((token) => 'still comment */'.slice(token.startIndex, token.endIndex).includes('still'));
    assert(still);
    assert(still.scopes.includes('comment.block.btrc'));

    const third = grammar.tokenizeLine('int after = 1;', second.ruleStack);
    assert(third.tokens.every((token) => token.scopes.every((scope) => !scope.startsWith('comment.block'))));
});

test('line comments still highlight and do not trigger the import rule', async () => {
    const grammar = await loadGrammar();
    const line = 'int x = 1; // import ./dir/*;';

    const tokens = grammar.tokenizeLine(line).tokens;
    const comment = tokens.find((token) => token.scopes.includes('comment.line.double-slash.btrc'));

    assert(comment);
    assert(tokens.every((token) => !token.scopes.includes('keyword.control.import.btrc')));
});

test('import inside a string literal does not trigger the import rule', async () => {
    const grammar = await loadGrammar();
    const line = 'var s = "import ./dir/*;";';

    const tokens = grammar.tokenizeLine(line).tokens;
    const inString = tokens.filter((token) => token.scopes.includes('string.quoted.double.btrc'));

    assert(inString.length > 0);
    assert(tokens.every((token) => !token.scopes.includes('keyword.control.import.btrc')));
});

function scopesOf(grammar, line, text, occurrence = 1) {
    let seen = 0;
    const token = grammar.tokenizeLine(line).tokens.find((candidate) => {
        if (line.slice(candidate.startIndex, candidate.endIndex) !== text) { return false; }
        seen += 1;
        return seen === occurrence;
    });
    assert(token, `no token ${JSON.stringify(text)} in ${JSON.stringify(line)}`);
    return token.scopes;
}

test('the grammar is generated, never hand-edited', () => {
    const grammar = JSON.parse(fs.readFileSync(path.join(extensionSource, 'config', 'grammar.json'), 'utf8'));
    assert.match(grammar.comment, /Generated from src\/language\/grammar\.ebnf/);
});

test('doc comments are documentation and four slashes are a plain comment', async () => {
    const grammar = await loadGrammar();
    assert(scopesOf(grammar, '/// Adds two numbers.', '/// Adds two numbers.')
        .includes('comment.line.documentation.btrc'));
    assert(scopesOf(grammar, '//! The module.', '//! The module.')
        .includes('comment.line.documentation.module.btrc'));
    assert(scopesOf(grammar, '//// banner', '//// banner')
        .includes('comment.line.double-slash.btrc'));
});

test('keywords take the scope of the productions that use them', async () => {
    const grammar = await loadGrammar();
    const line = 'public keep int total(string name) { if (self == null) { return sizeof(int); } }';
    assert(scopesOf(grammar, line, 'public').includes('storage.modifier.btrc'));
    assert(scopesOf(grammar, line, 'keep').includes('storage.modifier.btrc'));
    assert(scopesOf(grammar, line, 'int').includes('storage.type.builtin.btrc'));
    assert(scopesOf(grammar, line, 'string').includes('storage.type.builtin.btrc'));
    assert(scopesOf(grammar, line, 'total').includes('entity.name.function.definition.btrc'));
    assert(scopesOf(grammar, line, 'if').includes('keyword.control.btrc'));
    assert(scopesOf(grammar, line, 'self').includes('constant.language.btrc'));
    assert(scopesOf(grammar, line, 'null').includes('constant.language.btrc'));
    assert(scopesOf(grammar, line, 'sizeof').includes('keyword.operator.expression.btrc'));
});

test('property accessors are words only where the syntax puts them', async () => {
    const grammar = await loadGrammar();
    const property = 'public int value { get; set { self.raw = value; } }';
    assert(scopesOf(grammar, property, 'get').includes('keyword.other.contextual.btrc'));
    assert(scopesOf(grammar, property, 'set').includes('keyword.other.contextual.btrc'));
    const call = 'int v = map.get(key);';
    assert(scopesOf(grammar, call, 'get').includes('entity.name.function.member.btrc'));
});

test('annotations, numbers and operators come from the grammar', async () => {
    const grammar = await loadGrammar();
    const line = '@realtime int f() { return 0x1Fu + .5f >= x ?? y; }';
    assert(scopesOf(grammar, line, '@realtime').includes('storage.modifier.annotation.btrc'));
    assert(scopesOf(grammar, line, '0x1Fu').includes('constant.numeric.integer.btrc'));
    assert(scopesOf(grammar, line, '.5f').includes('constant.numeric.float.btrc'));
    assert(scopesOf(grammar, line, '>=').includes('keyword.operator.comparison.btrc'));
    assert(scopesOf(grammar, line, '??').includes('keyword.operator.null-coalescing.btrc'));
    assert(scopesOf(grammar, line, '{').includes('punctuation.section.brace.begin.btrc'));
});
