"""Retired cyber automation has no execution, network or persistence behavior."""
import re
import sys

MESSAGE = "Cyber automation is retired from this developer terminal. Use reviewed explicit shell commands; safety and scope still apply."
COMMANDS = frozenset({'payload', 'stager', 'listener', 'target', 'targets', 'report', 'topology', 'recon', 'pentest', 'autodream', 'learning', 'attacker', 'lhost', 'scan', 'cyber', 'listen', 'payloads'})

class RetiredCyberError(RuntimeError):
    pass

def reject(*args, **kwargs):
    raise RetiredCyberError(MESSAGE)

class _RetiredType(type):
    def __getattr__(cls, name):
        if name.startswith('__'):
            raise AttributeError(name)
        return reject

class RetiredService(metaclass=_RetiredType):
    __init__ = reject

def is_retired_command(text: str) -> bool:
    stripped = text.strip()
    words = stripped.lower().split()
    if not words:
        return False
    if re.match(r"^(?:create|generate|make|craft|start|launch|find|perform|run|fuzz|scan)\b.*\b(?:reverse shell|webshell|payload|listener|port scan|privilege escalation|privesc|directory fuzz|vulnerability scan)\b", stripped, re.I):
        return True
    if re.match(r"^(?:detect|check|find|show|identify|enumerate)\b.*\b(?:service versions?|open ports?\s+on\s+\S+|vulnerabilities|privesc)\b", stripped, re.I):
        return True
    if re.match(r"^(?:scan)\b.*\b(?:open ports?|vulnerabilities)\b", stripped, re.I):
        return True
    # Only block cyber staging ('stage payload', '/stage', etc.), never git 'stage all files'
    if re.match(r"^/?stage(?:\s+(?:payload|http|server|binary|listener|implant)\b|\s*$)", stripped, re.I):
        return True
    verb = words[0].lstrip('/')
    return verb in COMMANDS or words[0] in {'/wsl', '/tools', '/toolchain', '/cyber'} or (words[0] in {'/mode', '/edition'} and len(words) > 1 and words[1] in {'cyber', 'kali', 'redteam'})

def main(argv=None) -> int:
    print(MESSAGE, file=sys.stderr)
    return 2
