"""Strict, bounded JSON decoding for the local IPC trust boundary."""
from __future__ import annotations

import json
import math
from typing import Any


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON member")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("Non-finite JSON number")


def _finite_float(value: str) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Non-finite JSON number")
    return number


MAX_JSON_DEPTH = 64
MAX_JSON_NODES = 10_000


def _check_no_surrogates(text: str) -> None:
    if any(0xD800 <= ord(ch) <= 0xDFFF for ch in text):
        raise ValueError("Lone UTF-16 surrogate in JSON")


def _validate_tree(node: Any) -> None:
    """Enforce bounded node count and reject lone surrogates without recursion."""
    stack = [node]
    count = 0
    while stack:
        current = stack.pop()
        count += 1
        if count > MAX_JSON_NODES:
            raise ValueError("JSON node limit exceeded")
        if isinstance(current, str):
            _check_no_surrogates(current)
        elif isinstance(current, dict):
            for k, v in current.items():
                count += 1
                if count > MAX_JSON_NODES:
                    raise ValueError("JSON node limit exceeded")
                if isinstance(k, str):
                    _check_no_surrogates(k)
                stack.append(v)
        elif isinstance(current, list):
            stack.extend(current)


def decode_message(payload: str | bytes) -> Any:
    """Reject ambiguous objects, non-standard numbers, surrogates, and excessive nesting/nodes."""
    if isinstance(payload, bytes):
        payload = payload.decode("utf-8")
    depth, quoted, escaped = 0, False, False
    for char in payload:
        if quoted:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char in "[{":
            depth += 1
            if depth > MAX_JSON_DEPTH:
                raise ValueError("JSON nesting limit exceeded")
        elif char in "]}":
            depth -= 1
    try:
        parsed = json.loads(payload, object_pairs_hook=_unique_object, parse_constant=_reject_constant,
                            parse_float=_finite_float)
    except RecursionError as exc:
        raise ValueError("JSON nesting limit exceeded") from exc
    _validate_tree(parsed)
    return parsed
