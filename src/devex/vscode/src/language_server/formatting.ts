import type * as vscode from 'vscode';
import type {
    DocumentFormattingParams,
    LanguageClient,
    TextEdit,
} from 'vscode-languageclient/node';

/** The slice of an editor's options a formatting request carries. */
export interface EditorIndentation {
    tabSize?: number | string;
    insertSpaces?: boolean | string;
}

/**
 * Owns the "btrc: Format Document" command.
 *
 * The command sends one ``textDocument/formatting`` request for the active
 * btrc editor to the btrc language server and applies its edits, whichever
 * formatter VS Code would otherwise choose. Format on save is VS Code's own
 * ``editor.formatOnSave``, which the manifest turns on for btrc files.
 */
export class FormatDocumentCommand {
    static readonly ID = 'btrc.formatDocument';
    // The protocol method, named here so this module loads without VS Code.
    static readonly METHOD = 'textDocument/formatting';
    static readonly DEFAULT_TAB_SIZE = 4;

    constructor(
        private readonly editor: typeof vscode,
        private readonly client: () => LanguageClient | undefined,
    ) {}

    register(context: vscode.ExtensionContext): void {
        context.subscriptions.push(
            this.editor.commands.registerCommand(
                FormatDocumentCommand.ID,
                () => this.run(),
            ),
        );
    }

    /** Format the active btrc document; true when edits were applied. */
    async run(): Promise<boolean> {
        const active = this.editor.window.activeTextEditor;
        if (!active || active.document.languageId !== 'btrc') { return false; }
        const client = this.client();
        if (!client?.isRunning()) {
            void this.editor.window.showWarningMessage(
                'The btrc language server is not running, so the document was not formatted.',
            );
            return false;
        }
        const edits = await client.sendRequest<TextEdit[] | null>(
            FormatDocumentCommand.METHOD,
            FormatDocumentCommand.request(
                active.document.uri.toString(),
                active.options,
            ),
        );
        if (!edits || edits.length === 0) { return false; }
        const workspaceEdit = new this.editor.WorkspaceEdit();
        workspaceEdit.set(
            active.document.uri,
            await client.protocol2CodeConverter.asTextEdits(edits),
        );
        return this.editor.workspace.applyEdit(workspaceEdit);
    }

    /** The request for one document, indented the way its editor indents. */
    static request(
        uri: string,
        indentation: EditorIndentation,
    ): DocumentFormattingParams {
        const tabSize = typeof indentation.tabSize === 'number'
            && Number.isInteger(indentation.tabSize)
            && indentation.tabSize >= 1
            ? indentation.tabSize
            : FormatDocumentCommand.DEFAULT_TAB_SIZE;
        return {
            textDocument: { uri },
            options: {
                tabSize,
                insertSpaces: indentation.insertSpaces === true,
            },
        };
    }
}
