# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
# NeuroShell Bash Semantic Shell & AI Translation Integration (Bash 4.4+)
# Add to ~/.bashrc:
#   source /path/to/neuroshell/shell_integrations/neuroshell.bash

# Only initialize in interactive shells with a terminal (never break scp/rsync/SFTP)
if [[ $- != *i* ]] || [[ ! -t 0 ]] || [[ ! -t 1 ]]; then
    return 0 2>/dev/null || true
fi

# Keep guard shell-local (do NOT export) so subshells initialize cleanly.
if [[ -n "${NEUROSHELL_SHELL_INTEGRATION_ACTIVE:-}" ]]; then
    return 0
fi
NEUROSHELL_SHELL_INTEGRATION_ACTIVE=1

neuroshell_precmd() {
    local exit_code=$?
    printf "\033]133;D;%s\007" "$exit_code"
    printf "\033]7;file://%s%s\007" "$HOSTNAME" "$PWD"
    printf "\033]133;A\007"
}

# Chain into PROMPT_COMMAND safely without clobbering existing hooks
if [[ -z "${PROMPT_COMMAND:-}" ]]; then
    PROMPT_COMMAND="neuroshell_precmd"
elif [[ "$PROMPT_COMMAND" != *"neuroshell_precmd"* ]]; then
    PROMPT_COMMAND="neuroshell_precmd; $PROMPT_COMMAND"
fi

z() {
    if [[ $# -eq 0 ]]; then
        builtin cd ~
        return $?
    fi
    if [[ -d "$*" ]]; then
        builtin cd "$*"
        return $?
    fi

    local dest
    dest=$(command python3 -c "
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
" "$@" 2>/dev/null)

    if [[ -n "$dest" && -d "$dest" ]]; then
        builtin cd "$dest"
    else
        builtin cd "$@"
    fi
}

_neuroshell_bash_translate() {
    local input="$READLINE_LINE"
    if [[ -z "$input" ]]; then
        return
    fi

    local translated
    translated=$(command python3 -c "
import json, os, socket, sys
try:
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    sock.settimeout(2.0)
    sock.connect(os.path.expanduser('~/.neuroshell/ipc.sock'))
    req = {'jsonrpc': '2.0', 'method': 'translate', 'params': {'query': sys.argv[1], 'cwd': os.getcwd(), 'shell': 'bash'}, 'id': 1}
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

    if [[ -n "$translated" ]]; then
        READLINE_LINE="$translated"
        READLINE_POINT=${#READLINE_LINE}
    fi
}

# Bind to Ctrl+Space only when interactive readline is attached to a TTY
if [[ $- == *i* ]] && [[ -t 0 ]] && [[ -t 1 ]]; then
    bind -x '"\C-@": _neuroshell_bash_translate' 2>/dev/null
fi
