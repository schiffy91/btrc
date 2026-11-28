import * as path from 'node:path';

import type * as vscode from 'vscode';

import { HostRuntime } from '../runtime/process';
import { PythonRuntimeProbe } from '../runtime/python';

export interface DebugAdapterLaunch {
    args: string[];
    cwd: string;
}

/**
 * The toolchain a debug build runs: the btrc compiler and the native-plan
 * builder that links what the compiler's link plan names.
 */
export interface CompilerLaunch {
    command: string[];
    cwd?: string;
    nativePlan?: string[];
}

const REFERENCE_COMPILER_MODULE = 'src.compiler.python.main';
const NATIVE_PLAN_MODULE = 'src.runtime.link_plan.native_plan';

/** Resolves and registers the btrc debug adapter and compiler launch plans. */
export class DebugLaunchResolver implements
    vscode.DebugAdapterDescriptorFactory,
    vscode.DebugConfigurationProvider {
    constructor(
        private readonly extensionPath: string,
        private readonly workspaceRoot: string | undefined,
        private readonly pythonCommand: string,
        private readonly python: PythonRuntimeProbe,
        private readonly host: HostRuntime,
        private readonly editor: typeof vscode,
    ) {}

    register(context: vscode.ExtensionContext): void {
        context.subscriptions.push(
            this.editor.debug.registerDebugAdapterDescriptorFactory('btrc', this),
            this.editor.debug.registerDebugConfigurationProvider('btrc', this),
        );
    }

    createDebugAdapterDescriptor(
        _session: vscode.DebugSession,
        _executable: vscode.DebugAdapterExecutable | undefined,
    ): vscode.ProviderResult<vscode.DebugAdapterDescriptor> {
        const adapter = this.resolveAdapter();
        if (!adapter) {
            this.editor.window.showErrorMessage(
                'btrc debug adapter package not found. Open the btrc project '
                + 'folder or reinstall the extension.',
            );
            return undefined;
        }
        return new this.editor.DebugAdapterExecutable(
            this.pythonCommand,
            adapter.args,
            { cwd: adapter.cwd },
        );
    }

    async resolveDebugConfiguration(
        _folder: vscode.WorkspaceFolder | undefined,
        configuration: vscode.DebugConfiguration,
        token?: vscode.CancellationToken,
    ): Promise<vscode.DebugConfiguration | undefined> {
        if (!configuration.type && !configuration.request && !configuration.name) {
            const editor = this.editor.window.activeTextEditor;
            if (!editor || editor.document.languageId !== 'btrc') {
                return undefined;
            }
            configuration.type = 'btrc';
            configuration.request = 'launch';
            configuration.name = 'btrc: debug current file';
            configuration.program = '${file}';
            configuration.stopOnEntry = false;
        }

        if (!configuration.compiler && !configuration.btrcpy) {
            const cancellation = new AbortController();
            if (token?.isCancellationRequested) { cancellation.abort(); }
            const subscription = token?.onCancellationRequested(
                () => cancellation.abort(),
            );
            let compiler: CompilerLaunch | undefined;
            try {
                compiler = await this.resolveCompiler(cancellation.signal);
            } finally {
                subscription?.dispose();
            }
            if (token?.isCancellationRequested) { return undefined; }
            if (compiler) {
                configuration.compiler = compiler.command;
                if (compiler.nativePlan && !configuration.nativePlan) {
                    configuration.nativePlan = compiler.nativePlan;
                }
                if (compiler.cwd) {
                    configuration.compilerCwd = configuration.compilerCwd
                        || compiler.cwd;
                    configuration.cwd = configuration.cwd || compiler.cwd;
                }
            }
        }
        return configuration;
    }

    resolveAdapter(): DebugAdapterLaunch | undefined {
        const candidates = [
            path.join(this.extensionPath, 'server'),
            path.resolve(this.extensionPath, '..', '..', '..'),
        ];
        if (this.workspaceRoot) { candidates.push(this.workspaceRoot); }

        for (const cwd of candidates) {
            const entrypoint = path.join(
                cwd,
                'src',
                'devex',
                'debug',
                '__main__.py',
            );
            if (this.host.exists(entrypoint)) {
                return { args: ['-m', 'src.devex.debug'], cwd };
            }
        }
        return undefined;
    }

    /**
     * Find the toolchain for a debug build: the workspace's self-hosted
     * ``bin/btrcc``, its ``bin/btrcpy`` wrapper or reference compiler module,
     * a ``btrcc`` on PATH, then the extension's bundled reference compiler.
     * A Python reference compiler links with the native-plan module under the
     * same interpreter; ``btrcc`` with ``btrc-native-plan`` on PATH, else that
     * module from the workspace or the bundle.
     */
    async resolveCompiler(
        signal?: AbortSignal,
    ): Promise<CompilerLaunch | undefined> {
        if (signal?.aborted) { return undefined; }
        let pythonSupport: Promise<boolean> | undefined;
        const supportsPython = () => {
            pythonSupport ??= this.python.supports(this.pythonCommand, signal);
            return pythonSupport;
        };
        const nativePlanModule = [this.pythonCommand, '-m', NATIVE_PLAN_MODULE];
        const packagedNativePlan = this.host.resolveCommand('btrc-native-plan');

        if (this.workspaceRoot) {
            const selfHosted = path.join(this.workspaceRoot, 'bin', 'btrcc');
            if (this.host.isLaunchableFile(selfHosted)) {
                let nativePlan = packagedNativePlan ? [packagedNativePlan] : undefined;
                const workspaceNativePlan = path.join(
                    this.workspaceRoot, 'src', 'runtime', 'link_plan', 'native_plan.py',
                );
                if (
                    this.host.exists(workspaceNativePlan)
                    && await supportsPython()
                ) {
                    nativePlan = nativePlanModule;
                }
                if (signal?.aborted) { return undefined; }
                return { command: [selfHosted], cwd: this.workspaceRoot, nativePlan };
            }

            const wrapper = path.join(this.workspaceRoot, 'bin', 'btrcpy');
            if (
                this.host.isLaunchableFile(wrapper)
                && await supportsPython()
            ) {
                return {
                    command: [this.pythonCommand, wrapper],
                    cwd: this.workspaceRoot,
                    nativePlan: nativePlanModule,
                };
            }
            if (signal?.aborted) { return undefined; }

            const compilerModule = path.join(
                this.workspaceRoot,
                'src',
                'compiler',
                'python',
                'main.py',
            );
            if (
                this.host.exists(compilerModule)
                && await supportsPython()
            ) {
                return {
                    command: [this.pythonCommand, '-m', REFERENCE_COMPILER_MODULE],
                    cwd: this.workspaceRoot,
                    nativePlan: nativePlanModule,
                };
            }
            if (signal?.aborted) { return undefined; }
        }

        const bundledRoot = path.join(this.extensionPath, 'server');
        const installed = this.host.resolveCommand('btrcc');
        if (installed) {
            const bundledNativePlan = path.join(
                bundledRoot, 'src', 'runtime', 'link_plan', 'native_plan.py',
            );
            if (packagedNativePlan) {
                return { command: [installed], cwd: this.workspaceRoot, nativePlan: [packagedNativePlan] };
            }
            if (this.host.exists(bundledNativePlan) && await supportsPython()) {
                return { command: [installed], cwd: bundledRoot, nativePlan: nativePlanModule };
            }
            if (signal?.aborted) { return undefined; }
        }

        const bundledCompiler = path.join(
            bundledRoot, 'src', 'compiler', 'python', 'main.py',
        );
        if (
            this.host.exists(bundledCompiler)
            && await supportsPython()
        ) {
            return {
                command: [this.pythonCommand, '-m', REFERENCE_COMPILER_MODULE],
                cwd: bundledRoot,
                nativePlan: nativePlanModule,
            };
        }
        return undefined;
    }
}
