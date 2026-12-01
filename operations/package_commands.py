"""Literal identifiers accepted by supported package managers."""
from __future__ import annotations

import re


def validate_package_id(value: str, system: str) -> str:
    patterns = {
        'Windows': r'[A-Za-z0-9][A-Za-z0-9._+-]*',
        'Darwin': r'[A-Za-z0-9][A-Za-z0-9._+-]*(?:/[A-Za-z0-9][A-Za-z0-9._+-]*){0,2}',
        'Linux': r'[a-z0-9][a-z0-9+.-]*(?::[a-z0-9-]+)?',
    }
    if system not in patterns:
        raise ValueError(f'Application management is unsupported on {system}')
    if not isinstance(value, str) or len(value) > 256 or not re.fullmatch(patterns[system], value):
        raise ValueError('A valid, unambiguous package identifier is required')
    return value
