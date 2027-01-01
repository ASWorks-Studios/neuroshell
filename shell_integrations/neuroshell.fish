# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
# NeuroShell Fish Semantic Shell & AI Translation Integration
# Add to ~/.config/fish/config.fish:
#   source /path/to/neuroshell/shell_integrations/neuroshell.fish

if not status is-interactive
    return 0
end

# Use global non-exported (-g) guard so child shells still initialize cleanly.
if set -q NEUROSHELL_SHELL_INTEGRATION_ACTIVE
    return 0
end
set -g NEUROSHELL_SHELL_INTEGRATION_ACTIVE 1

function __neuroshell_postexec --on-event fish_postexec
    set -l exit_code $status
    printf "\033]133;D;%s\007" "$exit_code"
    printf "\033]7;file://%s%s\007" (hostname) "$PWD"
end

function __neuroshell_preexec --on-event fish_preexec
    printf "\033]133;C\007"
end

function __neuroshell_prompt_start --on-event fish_prompt
    printf "\033]133;A\007"
end

function z
    if test (count $argv) -eq 0
        builtin cd ~
        return $status
    end

    set -l query (string join " " -- $argv)
    if test -d "$query"
        builtin cd "$query"
        return $status
    end

    # Safe fallback via NeuroShell local bookmarks/frecency store (no nonexistent CLI flags)
    set -l dest (command python3 -c "
import json, os, pathlib, sys
q = ' '.join(sys.argv[1:]).strip().lower()
if not q:
    sys.exit(0)
store = pathlib.Path.home() / '.neuroshell' / 'desktop_nav.json'
if not store.is_file():
    sys.exit(0)
try:
    data = json.loads(store.read_text(encoding='utf-8'))
except Exception:
    sys.exit(0)
bookmarks = data.get('bookmarks') or {}
for k, v in bookmarks.items():
    if k.lower() == q and os.path.isdir(v):
        print(v)
        sys.exit(0)
best_path, best_score = '', -1.0
for p, score in (data.get('frecency') or {}).items():
    if q in os.path.basename(p).lower() or q in p.lower():
        if os.path.isdir(p) and float(score) > best_score:
            best_path, best_score = p, float(score)
if best_path:
    print(best_path)
" $argv 2>/dev/null)

    if test -n "$dest" -a -d "$dest"
        builtin cd "$dest"
    else
        builtin cd $argv
    end
end

function neuroshell_translate_widget
    set -l input (commandline)
    if test -z "$input"
        return
    end

    set -l translated (command python3 -c "
import json, os, socket, sys
try:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(2.0)
    sock.connect(os.path.expanduser('~/.neuroshell/ipc.sock'))
    req = {'jsonrpc': '2.0', 'method': 'translate', 'params': {'query': sys.argv[1], 'cwd': os.getcwd(), 'shell': 'fish'}, 'id': 1}
    sock.sendall((json.dumps(req) + '\n').encode('utf-8'))
    chunks = []
    while True:
        chunk = sock.recv(8192)
        if not chunk:
            break
        chunks.append(chunk)
        if b'\n' in chunk:
            break
    sock.close()
    raw = b''.join(chunks).decode('utf-8', errors='replace').splitlines()[0]
    resp = json.loads(raw)
    cmd = str((resp.get('result') or {}).get('command') or '')
    if cmd and '\r' not in cmd and '\n' not in cmd:
        print(cmd)
except Exception:
    pass
" "$input" 2>/dev/null)

    if test -n "$translated"
        commandline -r -- "$translated"
    end
end

bind \cg neuroshell_translate_widget
bind \e\x20 neuroshell_translate_widget # Alt+Space
