const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');

const extensionBuild = path.resolve(__dirname, '..', '..', '..', 'build', 'devex', 'vscode');
const extensionSource = path.resolve(__dirname, '..', '..', '..', 'src', 'devex', 'vscode');
const {
    FormatDocumentCommand,
} = require(path.join(extensionBuild, 'out', 'language_server', 'formatting.js'));
const manifest = JSON.parse(fs.readFileSync(
    path.join(extensionSource, 'package.json'),
    'utf8',
));

class FakeWorkspaceEdit {
    constructor() { this.entries = []; }

    set(uri, edits) { this.entries.push([uri, edits]); }
}

function fakeEditor({ languageId = 'btrc', options = { tabSize: 4, insertSpaces: false } } = {}) {
    const editor = {
        applied: [],
        warnings: [],
        registered: new Map(),
        WorkspaceEdit: FakeWorkspaceEdit,
        commands: {
            registerCommand: (id, callback) => {
                editor.registered.set(id, callback);
                return { dispose() {} };
            },
        },
        window: {
            activeTextEditor: {
                options,
                document: { languageId, uri: { toString: () => 'file:///work/Main.btrc' } },
            },
            showWarningMessage: (message) => { editor.warnings.push(message); },
        },
        workspace: {
            applyEdit: async (edit) => { editor.applied.push(edit); return true; },
        },
    };
    return editor;
}

function fakeClient(edits, { running = true } = {}) {
    return {
        requests: [],
        isRunning: () => running,
        sendRequest: async function (method, params) {
            this.requests.push([method, params]);
            return edits;
        },
        protocol2CodeConverter: {
            asTextEdits: async (items) => items.map((item) => ({ converted: item })),
        },
    };
}

test('btrc files format on save with the btrc formatter by default', () => {
    const defaults = manifest.contributes.configurationDefaults['[btrc]'];
    assert.equal(defaults['editor.formatOnSave'], true);
    assert.equal(defaults['editor.defaultFormatter'], `${manifest.publisher}.${manifest.name}`);
    // btrc-format's default layout indents with tabs.
    assert.equal(defaults['editor.insertSpaces'], false);
});

test('the format command is contributed for btrc editors', () => {
    const command = manifest.contributes.commands.find(
        (entry) => entry.command === FormatDocumentCommand.ID,
    );
    assert.ok(command);
    assert.equal(command.category, 'btrc');
    const palette = manifest.contributes.menus.commandPalette.find(
        (entry) => entry.command === FormatDocumentCommand.ID,
    );
    assert.equal(palette.when, 'editorLangId == btrc');
});

test('a request carries the editor indentation', () => {
    assert.deepEqual(
        FormatDocumentCommand.request('file:///a.btrc', { tabSize: 2, insertSpaces: true }),
        { textDocument: { uri: 'file:///a.btrc' }, options: { tabSize: 2, insertSpaces: true } },
    );
    // Unresolved editor options ("auto") fall back to tabs four wide.
    assert.deepEqual(
        FormatDocumentCommand.request('file:///a.btrc', { tabSize: 'auto', insertSpaces: 'auto' }),
        { textDocument: { uri: 'file:///a.btrc' }, options: { tabSize: 4, insertSpaces: false } },
    );
});

test('running the command applies the server edits to the active document', async () => {
    const editor = fakeEditor();
    const edits = [{ range: {}, newText: '\tint x;\n' }];
    const client = fakeClient(edits);
    const command = new FormatDocumentCommand(editor, () => client);
    const subscriptions = [];
    command.register({ subscriptions });

    assert.equal(subscriptions.length, 1);
    assert.equal(await editor.registered.get(FormatDocumentCommand.ID)(), true);
    assert.deepEqual(client.requests, [[
        'textDocument/formatting',
        { textDocument: { uri: 'file:///work/Main.btrc' }, options: { tabSize: 4, insertSpaces: false } },
    ]]);
    assert.equal(editor.applied.length, 1);
    assert.deepEqual(editor.applied[0].entries[0][1], [{ converted: edits[0] }]);
});

test('the command leaves other editors and an unchanged document alone', async () => {
    const other = fakeEditor({ languageId: 'c' });
    const client = fakeClient([{ range: {}, newText: '' }]);
    assert.equal(await new FormatDocumentCommand(other, () => client).run(), false);
    assert.deepEqual(client.requests, []);

    const unchanged = fakeEditor();
    assert.equal(await new FormatDocumentCommand(unchanged, () => fakeClient([])).run(), false);
    assert.equal(await new FormatDocumentCommand(unchanged, () => fakeClient(null)).run(), false);
    assert.deepEqual(unchanged.applied, []);
});

test('the command says so when the server is not running', async () => {
    const editor = fakeEditor();
    assert.equal(await new FormatDocumentCommand(editor, () => undefined).run(), false);
    assert.equal(
        await new FormatDocumentCommand(editor, () => fakeClient([], { running: false })).run(),
        false,
    );
    assert.equal(editor.warnings.length, 2);
    assert.match(editor.warnings[0], /not running/);
});

test('the controller registers the command with the live client', () => {
    const controller = fs.readFileSync(
        path.join(extensionSource, 'src', 'application', 'controller.ts'),
        'utf8',
    );
    assert.match(controller, /new FormatDocumentCommand\(vscode, \(\) => client\)\.register\(this\.context\);/);
});
