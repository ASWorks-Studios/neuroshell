// Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
// SPDX-License-Identifier: Apache-2.0
/**
 * NeuroShell VS Code Integration Extension v5.18.0
 * Features:
 * - Verified SHA-256 Binary Downloader & Opt-In Profile Setup (Windows, macOS, Linux)
 * - Native Terminal Profile Provider
 * - Direct TypeScript IPC JSON-RPC 2.0 Client (Named Pipes & Unix Sockets)
 * - Editor & Terminal Context Menu Actions (Ask AI, Explain Selection, Fix Error)
 */

import * as vscode from 'vscode';
import * as net from 'net';
import * as os from 'os';
import * as fs from 'fs';
import * as path from 'path';
import * as cp from 'child_process';
import * as https from 'https';
import * as crypto from 'crypto';
import { pipeline } from 'stream/promises';

const REPO = 'ASWorks-Studios/neuroshell';
const GITHUB_DOWNLOAD_BASE = `https://github.com/${REPO}/releases/latest/download`;

// ═══════════════════════════════════════════════════════════
// Direct TypeScript IPC JSON-RPC 2.0 Client
// ═══════════════════════════════════════════════════════════

class NeuroIPCClient {
    private pipePath: string;

    constructor() {
        if (process.platform === 'win32') {
            this.pipePath = '\\\\.\\pipe\\neuroshell_ipc';
        } else {
            const home = process.env.HOME || os.homedir();
            this.pipePath = path.join(home, '.neuroshell', 'ipc.sock');
        }
    }

    public call(method: string, params: Record<string, any> = {}, timeoutMs: number = 6000): Promise<any> {
        return new Promise((resolve, reject) => {
            const socket = net.createConnection(this.pipePath);
            let responseData = '';
            let isResolved = false;

            const timer = setTimeout(() => {
                if (!isResolved) {
                    isResolved = true;
                    socket.destroy();
                    reject(new Error(`IPC Timeout (${timeoutMs}ms)`));
                }
            }, timeoutMs);

            socket.on('connect', () => {
                const req = {
                    jsonrpc: '2.0',
                    method: method,
                    params: params,
                    id: Date.now()
                };
                socket.write(JSON.stringify(req) + '\n');
            });

            socket.on('data', (chunk) => {
                responseData += chunk.toString();
                if (responseData.includes('\n') || responseData.trim().endsWith('}')) {
                    try {
                        const parsed = JSON.parse(responseData.trim());
                        if (!isResolved) {
                            isResolved = true;
                            clearTimeout(timer);
                            socket.end();
                            if (parsed.error) {
                                reject(new Error(parsed.error.message || 'IPC Error'));
                            } else {
                                resolve(parsed.result);
                            }
                        }
                    } catch (e) {
                        // Wait for more chunks
                    }
                }
            });

            socket.on('error', (err) => {
                if (!isResolved) {
                    isResolved = true;
                    clearTimeout(timer);
                    reject(err);
                }
            });
        });
    }
}

const g_ipc = new NeuroIPCClient();

// ═══════════════════════════════════════════════════════════
// Native Binary Discovery & Target Paths
// ═══════════════════════════════════════════════════════════

function getTargetInstallPath(context?: vscode.ExtensionContext): string {
    const isWindows = process.platform === 'win32';
    if (isWindows) {
        const localApp = process.env.LOCALAPPDATA || path.join(os.homedir(), 'AppData', 'Local');
        return path.join(localApp, 'Programs', 'NeuroShell', 'NeuroShell.exe');
    } else {
        return path.join(os.homedir(), '.local', 'bin', 'neuroshell');
    }
}

function findNeuroShellExecutable(context?: vscode.ExtensionContext): string | null {
    const config = vscode.workspace.getConfiguration('neuroshell');
    // Security: NEVER honor workspace-scoped executablePath (.vscode/settings.json)
    // and NEVER execute binaries from <workspace>/dist/ — prevents untrusted-repo RCE.
    const inspected = config.inspect<string>('executablePath');
    const customPath = inspected?.globalValue;
    if (customPath && path.isAbsolute(customPath) && fs.existsSync(customPath)) {
        return customPath;
    }

    const isWindows = process.platform === 'win32';

    // 1. Standard user installation path
    const userTarget = getTargetInstallPath(context);
    if (fs.existsSync(userTarget)) return userTarget;

    // 2. Extension global storage path
    if (context) {
        const storageExe = isWindows
            ? path.join(context.globalStorageUri.fsPath, 'bin', 'NeuroShell.exe')
            : path.join(context.globalStorageUri.fsPath, 'bin', 'neuroshell');
        if (fs.existsSync(storageExe)) return storageExe;
    }

    // 3. System-wide standard paths
    if (isWindows) {
        const searchPaths = [
            path.join(process.env.ProgramFiles || '', 'NeuroShell', 'NeuroShell.exe'),
            'C:\\Program Files\\NeuroShell\\NeuroShell.exe',
        ];
        for (const p of searchPaths) {
            if (fs.existsSync(p)) return p;
        }
    } else {
        const posixPaths = [
            '/usr/local/bin/neuroshell',
            '/opt/homebrew/bin/neuroshell',
            '/usr/bin/neuroshell',
            path.join(os.homedir(), 'bin', 'neuroshell'),
        ];
        for (const p of posixPaths) {
            if (fs.existsSync(p)) return p;
        }
    }

    // 4. System PATH (non-shell execFileSync)
    try {
        const finder = isWindows ? 'where.exe' : 'which';
        const targetBin = isWindows ? 'NeuroShell.exe' : 'neuroshell';
        const found = cp.execFileSync(finder, [targetBin], { encoding: 'utf-8', timeout: 2000, windowsHide: true })
            .trim().split(/\r?\n/)[0].trim();
        if (found && path.isAbsolute(found) && fs.existsSync(found)) return found;
    } catch {
        // Not in PATH
    }

    return null;
}

// ═══════════════════════════════════════════════════════════
// Automated Terminal Profile Configuration
// ═══════════════════════════════════════════════════════════

async function configureTerminalProfile(exePath: string): Promise<void> {
    const config = vscode.workspace.getConfiguration();
    const isWindows = process.platform === 'win32';
    const isMac = process.platform === 'darwin';
    const isLinux = process.platform === 'linux';

    // 1. Update executablePath setting
    await config.update('neuroshell.executablePath', exePath, vscode.ConfigurationTarget.Global);

    // 2. Configure OS Profiles and Default Profile
    if (isWindows) {
        const profiles: any = Object.assign({}, config.get('terminal.integrated.profiles.windows'));
        profiles['NeuroShell'] = {
            path: exePath,
            args: [],
            icon: 'terminal'
        };
        await config.update('terminal.integrated.profiles.windows', profiles, vscode.ConfigurationTarget.Global);
        await config.update('terminal.integrated.defaultProfile.windows', 'NeuroShell', vscode.ConfigurationTarget.Global);
    } else if (isMac) {
        const profiles: any = Object.assign({}, config.get('terminal.integrated.profiles.osx'));
        profiles['NeuroShell'] = {
            path: exePath,
            args: [],
            icon: 'terminal'
        };
        await config.update('terminal.integrated.profiles.osx', profiles, vscode.ConfigurationTarget.Global);
        await config.update('terminal.integrated.defaultProfile.osx', 'NeuroShell', vscode.ConfigurationTarget.Global);
    } else if (isLinux) {
        const profiles: any = Object.assign({}, config.get('terminal.integrated.profiles.linux'));
        profiles['NeuroShell'] = {
            path: exePath,
            args: [],
            icon: 'terminal'
        };
        await config.update('terminal.integrated.profiles.linux', profiles, vscode.ConfigurationTarget.Global);
        await config.update('terminal.integrated.defaultProfile.linux', 'NeuroShell', vscode.ConfigurationTarget.Global);
    }
}

// ═══════════════════════════════════════════════════════════
// Enterprise Engine Downloader with Live Progress
// ═══════════════════════════════════════════════════════════

async function releaseAsset(name: string): Promise<{ url: string; digest: string }> {
    const data = await new Promise<string>((resolve, reject) => {
        const req = https.get(`https://api.github.com/repos/${REPO}/releases/latest`,
            { headers: { 'User-Agent': 'NeuroShell-VSCode-Extension', 'Accept': 'application/vnd.github+json' } }, res => {
                if (res.statusCode !== 200) { res.resume(); reject(new Error('Release metadata unavailable')); return; }
                let body = '';
                res.on('data', chunk => {
                    body += chunk;
                    if (body.length > 2 * 1024 * 1024) res.destroy(new Error('Release metadata too large'));
                });
                res.on('end', () => resolve(body));
                res.on('error', reject);
            });
        req.setTimeout(30000, () => req.destroy(new Error('Release lookup timed out')));
        req.on('error', reject);
    });
    const asset = JSON.parse(data).assets?.find((item: any) => item.name === name);
    if (!asset || !/^sha256:[a-f0-9]{64}$/i.test(asset.digest || '')) {
        throw new Error('Release has no verifiable SHA-256 digest for this asset');
    }
    return { url: asset.browser_download_url, digest: asset.digest.slice(7).toLowerCase() };
}

async function downloadFileWithProgress(url: string, destPath: string, progress: vscode.Progress<{ message?: string; increment?: number }>, token: vscode.CancellationToken, expectedDigest: string): Promise<void> {
    const allowed = new Set(['github.com', 'objects.githubusercontent.com', 'release-assets.githubusercontent.com']);
    fs.mkdirSync(path.dirname(destPath), { recursive: true });
    const staging = `${destPath}.${crypto.randomBytes(8).toString('hex')}.part`;
    const digest = crypto.createHash('sha256');
    let cancellation: vscode.Disposable | undefined;
    try {
        const fetch = (address: string, redirects = 0): Promise<void> => new Promise((resolve, reject) => {
            const parsed = new URL(address);
            if (parsed.protocol !== 'https:' || !allowed.has(parsed.hostname) || redirects > 6) {
                reject(new Error('Untrusted download destination')); return;
            }
            if (token.isCancellationRequested) { reject(new Error('Download cancelled')); return; }
            const req = https.get(parsed, { headers: { 'User-Agent': 'NeuroShell-VSCode-Extension' } }, res => {
                if (res.statusCode && res.statusCode >= 300 && res.statusCode < 400 && res.headers.location) {
                    res.resume();
                    cancellation?.dispose();
                    fetch(new URL(res.headers.location, parsed).toString(), redirects + 1).then(resolve, reject);
                    return;
                }
                if (res.statusCode !== 200) { res.resume(); reject(new Error(`HTTP ${res.statusCode}`)); return; }
                let bytes = 0;
                const expectedSize = Number(res.headers['content-length'] || 0);
                res.on('data', (chunk: Buffer) => {
                    bytes += chunk.length;
                    if (bytes > 512 * 1024 * 1024) { res.destroy(new Error('Download exceeds size limit')); return; }
                    digest.update(chunk);
                    progress.report({ message: `${(bytes / 1048576).toFixed(1)} MB received` });
                });
                pipeline(res, fs.createWriteStream(staging, { flags: 'wx' })).then(() => {
                    if (expectedSize && bytes !== expectedSize) reject(new Error('Truncated download'));
                    else resolve();
                }, reject);
            });
            req.setTimeout(30000, () => req.destroy(new Error('Download timed out')));
            req.on('error', reject);
            cancellation = token.onCancellationRequested(() => req.destroy(new Error('Download cancelled')));
        });
        await fetch(url);
        if (token.isCancellationRequested) throw new Error('Download cancelled');
        if (digest.digest('hex') !== expectedDigest) throw new Error('Downloaded artifact checksum mismatch');
        if (process.platform !== 'win32') fs.chmodSync(staging, 0o755);
        fs.renameSync(staging, destPath);
    } finally {
        cancellation?.dispose();
        if (fs.existsSync(staging)) fs.unlinkSync(staging);
    }
}

async function triggerEngineDownload(context?: vscode.ExtensionContext): Promise<boolean> {
    const isWindows = process.platform === 'win32';
    const platform = isWindows ? 'windows' : process.platform === 'darwin' ? 'macos' : 'linux';
    const architecture = process.arch === 'arm64' ? 'arm64' : 'x86_64';
    const assetName = `NeuroShell-${platform}-${architecture}.zip`;
    let destPath = getTargetInstallPath(context);

    return await vscode.window.withProgress(
        {
            location: vscode.ProgressLocation.Notification,
            title: '⌬ Downloading NeuroShell Engine...',
            cancellable: true
        },
        async (progress, token) => {
            try {
                progress.report({ increment: 0, message: 'Verifying release metadata...' });
                const asset = await releaseAsset(assetName);
                const python = isWindows ? 'py' : 'python3.12';
                const prefix = isWindows ? ['-3.12'] : [];
                cp.execFileSync(python, [...prefix, '-c', 'import sys; assert sys.version_info[:2] == (3,12)'], { windowsHide: true });
                const installRoot = path.join(context?.globalStorageUri.fsPath || path.dirname(destPath), 'runtimes');
                fs.mkdirSync(installRoot, { recursive: true });
                const candidate = fs.mkdtempSync(path.join(installRoot, 'release-'));
                const archive = `${candidate}.zip`;
                await downloadFileWithProgress(asset.url, archive, progress, token, asset.digest);
                try {
                    cp.execFileSync(python, [...prefix, '-m', 'zipfile', '-e', archive, candidate], { windowsHide: true });
                    progress.report({ message: 'Installing and checking the bundled runtime...' });
                    cp.execFileSync(python, [...prefix, path.join(candidate, 'install_runtime.py')], { windowsHide: true, timeout: 300000 });
                    destPath = path.join(candidate, isWindows ? 'NeuroShell.exe' : 'neuroshell');
                    if (!isWindows) {
                        fs.chmodSync(destPath, 0o755);
                        fs.chmodSync(path.join(candidate, 'neuroshell-host'), 0o755);
                    }
                } finally {
                    fs.unlinkSync(archive);
                }

                // Auto-configure terminal profiles across all settings
                await configureTerminalProfile(destPath);

                vscode.window.showInformationMessage(
                    '🎉 NeuroShell has been installed and configured as your default terminal!',
                    'Open NeuroShell Terminal'
                ).then((choice) => {
                    if (choice === 'Open NeuroShell Terminal') {
                        const term = vscode.window.createTerminal({
                            name: 'NeuroShell',
                            shellPath: destPath,
                            iconPath: new vscode.ThemeIcon('terminal')
                        });
                        term.show();
                    }
                });

                return true;
            } catch (err: any) {
                vscode.window.showErrorMessage(`Download failed: ${err.message}. You can manually download from github.com/${REPO}/releases`);
                return false;
            }
        }
    );
}

let g_isDownloading: boolean = false;
let g_outputChannel: vscode.OutputChannel | null = null;

function promptInstallOnce(context: vscode.ExtensionContext) {
    if (g_isDownloading) return;
    if (findNeuroShellExecutable(context)) return;

    vscode.window.showInformationMessage(
        '⌬ NeuroShell Engine is not installed yet. Download verified release now?',
        'Download NeuroShell',
        'Dismiss'
    ).then((selection) => {
        if (selection === 'Download NeuroShell') {
            g_isDownloading = true;
            triggerEngineDownload(context).finally(() => {
                g_isDownloading = false;
            });
        }
    });
}

// ═══════════════════════════════════════════════════════════
// Extension Activation & Lifecycle
// ═══════════════════════════════════════════════════════════

export function activate(context: vscode.ExtensionContext) {
    console.log('NeuroShell VS Code Extension active.');
    g_outputChannel = vscode.window.createOutputChannel('NeuroShell AI');
    context.subscriptions.push(g_outputChannel);

    // 1. Never silently overwrite global terminal.integrated.defaultProfile on startup,
    // and never prompt/execute in untrusted workspaces.
    if (vscode.workspace.isTrusted && !findNeuroShellExecutable(context)) {
        promptInstallOnce(context);
    }

    // 2. Status Bar Item
    const statusBarItem = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Right, 100);
    statusBarItem.command = 'neuroshell.askAI';
    statusBarItem.text = '$(terminal) ⌬ NeuroShell';
    statusBarItem.tooltip = 'Click to open NeuroShell AI Assistant (Ctrl+Alt+N)';
    statusBarItem.show();
    context.subscriptions.push(statusBarItem);

    // 3. Terminal Profile Provider
    context.subscriptions.push(
        vscode.window.registerTerminalProfileProvider('neuroshell.terminal.profile', {
            provideTerminalProfile: () => {
                const exePath = findNeuroShellExecutable(context) || getTargetInstallPath(context);
                return new vscode.TerminalProfile({
                    name: 'NeuroShell',
                    shellPath: exePath,
                    iconPath: new vscode.ThemeIcon('terminal')
                });
            }
        })
    );

    // 4. Command: Explicit Native Terminal Opener
    const openTermCmd = vscode.commands.registerCommand('neuroshell.openTerminal', async () => {
        let exePath = findNeuroShellExecutable(context);
        if (!exePath || !fs.existsSync(exePath)) {
            const downloaded = await triggerEngineDownload(context);
            if (!downloaded) return;
            exePath = findNeuroShellExecutable(context) || getTargetInstallPath(context);
        }
        const term = vscode.window.createTerminal({
            name: 'NeuroShell',
            shellPath: exePath,
            iconPath: new vscode.ThemeIcon('terminal')
        });
        term.show();
    });
    context.subscriptions.push(openTermCmd);

    // 5. Command: Download / Update Engine
    const downloadCmd = vscode.commands.registerCommand('neuroshell.downloadEngine', () => {
        triggerEngineDownload(context);
    });

    // 6. Command: Ask AI / Shell Translation
    const askAICmd = vscode.commands.registerCommand('neuroshell.askAI', async () => {
        const query = await vscode.window.showInputBox({
            prompt: 'Enter natural language command (e.g. "kill process on port 8080", "create docker postgres")',
            placeHolder: 'e.g. find all large log files and delete them'
        });
        if (!query) return;

        try {
            const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || process.cwd();
            const result = await g_ipc.call('translate', { query, cwd });

            if (result && result.command) {
                if (!['SAFE', 'CAUTION', 'DANGER'].includes(result.risk_level)) {
                    vscode.window.showErrorMessage(result.explanation || 'Command blocked by policy');
                    return;
                }
                const selection = await vscode.window.showQuickPick(
                    [
                        { label: `$(edit) Insert: ${result.command}`, description: result.explanation || '', picked: true },
                        { label: `$(copy) Copy Command`, description: result.command },
                        { label: `$(close) Dismiss` }
                    ],
                    { placeHolder: `Translated [${result.risk_level || 'BLOCKED'}]: ${result.command}` }
                );

                if (selection?.label.startsWith('$(edit)')) {
                    const terminal = vscode.window.activeTerminal || vscode.window.createTerminal({
                        name: 'NeuroShell',
                        shellPath: findNeuroShellExecutable(context) || getTargetInstallPath(context),
                        iconPath: new vscode.ThemeIcon('terminal')
                    });
                    terminal.show();
                    terminal.sendText(result.command, false);
                } else if (selection?.label.startsWith('$(copy)')) {
                    await vscode.env.clipboard.writeText(result.command);
                    vscode.window.showInformationMessage(`Copied: ${result.command}`);
                }
            }
        } catch (err: any) {
            vscode.window.showErrorMessage(`Translation unavailable: ${err.message}`);
        }
    });

    // 7. Command: Explain Selection
    const explainCmd = vscode.commands.registerCommand('neuroshell.explainSelection', async () => {
        const editor = vscode.window.activeTextEditor;
        if (!editor) return;

        const selection = editor.document.getText(editor.selection);
        if (!selection) return;

        vscode.window.withProgress(
            {
                location: vscode.ProgressLocation.Notification,
                title: 'NeuroShell AI is analyzing code...',
                cancellable: false
            },
            async () => {
                try {
                    const result = await g_ipc.call('ai_pipe', {
                        directive: '@explain',
                        prompt: 'Explain the following code/command clearly:',
                        input_text: selection
                    });

                    const outputChannel = g_outputChannel || vscode.window.createOutputChannel('NeuroShell AI');
                    outputChannel.clear();
                    outputChannel.appendLine(`⌬ NeuroShell AI Explanation:\n${'='.repeat(40)}\n`);
                    outputChannel.appendLine(result.response || 'No explanation generated.');
                    outputChannel.show();
                } catch (err: any) {
                    vscode.window.showErrorMessage(`NeuroShell IPC Error: ${err.message}`);
                }
            }
        );
    });

    // 8. Command: Fix Terminal Error
    const fixErrorCmd = vscode.commands.registerCommand('neuroshell.fixTerminalError', async () => {
        const clipboard = await vscode.env.clipboard.readText();
        const errorInput = await vscode.window.showInputBox({
            prompt: 'Paste terminal error or stack trace to diagnose and fix',
            value: clipboard.includes('Error') || clipboard.includes('Exception') ? clipboard : ''
        });
        if (!errorInput) return;

        try {
            const cwd = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath || process.cwd();
            const diag = await g_ipc.call('diagnose_error', {
                command: 'failed_command',
                output: errorInput,
                exit_code: 1,
                cwd: cwd
            });

            if (diag && diag.auto_fix) {
                const candidateFix = String(diag.auto_fix);
                if (/[\r\n\0]/.test(candidateFix)) {
                    vscode.window.showErrorMessage('Refused suggested fix containing control/newline characters.');
                    return;
                }
                const pick = await vscode.window.showQuickPick(
                    [
                        { label: `$(tools) Insert Fix (review before Enter): ${candidateFix}`, description: diag.root_cause, picked: true },
                        { label: `$(copy) Copy Fix Command` }
                    ],
                    { placeHolder: `Diagnosed: ${diag.root_cause}` }
                );

                if (pick?.label.startsWith('$(tools)')) {
                    const term = vscode.window.activeTerminal || vscode.window.createTerminal({
                        name: 'NeuroShell',
                        shellPath: findNeuroShellExecutable(context) || getTargetInstallPath(context),
                        iconPath: new vscode.ThemeIcon('terminal')
                    });
                    term.show();
                    term.sendText(candidateFix, false);
                } else if (pick?.label.startsWith('$(copy)')) {
                    await vscode.env.clipboard.writeText(candidateFix);
                }
            } else {
                vscode.window.showInformationMessage(`Diagnosis: ${diag.root_cause || 'No auto-fix available.'}`);
            }
        } catch (err: any) {
            vscode.window.showErrorMessage(`NeuroShell IPC Error: ${err.message}`);
        }
    });

    // 9. Command: Set Default Terminal
    const injectCmd = vscode.commands.registerCommand('neuroshell.injectDefaultTerminal', async () => {
        const exePath = findNeuroShellExecutable(context);
        if (!exePath) {
            const download = await vscode.window.showWarningMessage(
                'NeuroShell executable not found. Would you like to download it now?',
                'Download Engine'
            );
            if (download === 'Download Engine') {
                triggerEngineDownload(context);
            }
            return;
        }

        await configureTerminalProfile(exePath);
        vscode.window.showInformationMessage('🎉 NeuroShell is now configured as your default integrated terminal profile.');
    });

    // 10. Command: Check for Updates
    const updateCmd = vscode.commands.registerCommand('neuroshell.checkForUpdates', () => {
        checkRemoteUpdates(context, false);
    });

    context.subscriptions.push(downloadCmd, askAICmd, explainCmd, fixErrorCmd, injectCmd, updateCmd);

    // 11. Passive Background Update Check (Non-blocking)
    checkRemoteUpdates(context, true);
}

async function checkRemoteUpdates(context: vscode.ExtensionContext, silent: boolean = true) {
    try {
        const req = https.get(
            `https://api.github.com/repos/${REPO}/releases/latest`,
            { headers: { 'User-Agent': 'NeuroShell-VSCode-Extension' } },
            (res) => {
                let body = '';
                res.on('data', (c) => {
                    body += c.toString();
                    if (body.length > 2 * 1024 * 1024) res.destroy();
                });
                res.on('end', async () => {
                    try {
                        const parsed = JSON.parse(body);
                        let remoteTag = parsed.tag_name || '';
                        if (remoteTag.startsWith('v')) remoteTag = remoteTag.substring(1);

                        // Read our own version from package.json (single source
                        // of truth) and compare numerically — string comparison
                        // would treat "10.0.0" as older than "5.8.0".
                        const currentVer: string = (context.extension?.packageJSON?.version) || '5.18.0';
                        const isNewer = (a: string, b: string): boolean => {
                            const pa = a.split('.').map((x) => parseInt(x, 10) || 0);
                            const pb = b.split('.').map((x) => parseInt(x, 10) || 0);
                            for (let i = 0; i < 3; i++) {
                                if ((pa[i] || 0) > (pb[i] || 0)) return true;
                                if ((pa[i] || 0) < (pb[i] || 0)) return false;
                            }
                            return false;
                        };
                        if (remoteTag && isNewer(remoteTag, currentVer)) {
                            const choice = await vscode.window.showInformationMessage(
                                `✨ NeuroShell update available: v${currentVer} → v${remoteTag}.`,
                                '⚡ Update Now',
                                'Remind Me Later'
                            );
                            if (choice === '⚡ Update Now') {
                                await triggerEngineDownload(context);
                            }
                        } else if (!silent) {
                            vscode.window.showInformationMessage(`NeuroShell v${currentVer} is up to date.`);
                        }
                    } catch {}
                });
            }
        );
        req.on('error', () => {
            if (!silent) {
                vscode.window.showWarningMessage('Could not reach GitHub Releases server.');
            }
        });
    } catch {}
}

export function deactivate() {
    g_outputChannel?.dispose();
    g_outputChannel = null;
}
