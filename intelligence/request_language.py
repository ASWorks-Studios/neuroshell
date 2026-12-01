"""Conservative surface normalization; never rewrite a user's literal arguments."""
from __future__ import annotations

import re

_PREFIX = re.compile(
    r"^(?:hey\b[,\s]+|hi\b[,\s]+|hello\b[,\s]+|please\s+|just\s+|go\s+ahead\s+and\s+"
    r"|(?:can|could|would|will)\s+you\s+|i\s+(?:would\s+like|want|need|wanna)\s+to\s+"
    r"|i['’]d\s+(?:like|love|want)\s+to\s+|help\s+me\s+(?!understand\b)"
    r"|tell\s+me\s+(?!(?:what\b.+\bdoes\b|why\b|how\s+to\b)))",
    re.I,
)
_VIEW_PREFIX = re.compile(r"^(?:show\s+me|give\s+me|let\s+me\s+see)\s+", re.I)
_LITERAL = re.compile(r'''"(?:[^"\\]|\\.)*"|'(?:[^']|'')*' '''.rstrip())
_NUMBER_WORDS = {word: value for value, word in enumerate(
    ('zero', 'one', 'two', 'three', 'four', 'five', 'six', 'seven', 'eight', 'nine',
     'ten', 'eleven', 'twelve', 'thirteen', 'fourteen', 'fifteen', 'sixteen',
     'seventeen', 'eighteen', 'nineteen'))}
_NUMBER_WORDS.update(dict(zip(('twenty', 'thirty', 'forty', 'fifty', 'sixty', 'seventy', 'eighty', 'ninety'), range(20, 100, 10), strict=True)))


def normalize_request(query: str) -> str:
    """Remove conversational prefixes while keeping case, spaces, and literals."""
    value = query.strip()
    while match := _PREFIX.match(value):
        value = value[match.end():].lstrip()
    if view_match := _VIEW_PREFIX.match(value):
        value = "show " + value[view_match.end():].lstrip()
    return value


def unquoted_text(query: str) -> str:
    return _LITERAL.sub(lambda match: ' ' * len(match.group()), query)


def constraint_numbers(query: str) -> set[str]:
    """Recognize common written quantities for rejection of mismatching recipes."""
    text = unquoted_text(query).lower()
    numbers = set(re.findall(r'\b\d+\b', text))
    words = '|'.join(_NUMBER_WORDS)
    for match in re.finditer(rf'\b({words})(?:[ -]({words}))?\s+(?:seconds?|minutes?|hours?|days?|weeks?|months?|years?|files?|processes?|commits?)\b', text):
        count = _NUMBER_WORDS[match[1]] + (_NUMBER_WORDS[match[2]] if match[2] else 0)
        numbers.add(str(count))
    return numbers
