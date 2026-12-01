"""Bounded, dependency-free admission for newline-delimited MCP JSON frames."""
import json

MAX_FRAME_BYTES = 262144  # Includes the newline (and CR in CRLF).
MAX_JSON_DEPTH = 32
MAX_JSON_NODES = 16384


class InvalidFrame(ValueError):
    pass


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidFrame("Duplicate JSON member")
        result[key] = value
    return result


def _constant(value):
    raise InvalidFrame("Non-finite JSON number")


def decode_frame(frame: bytes) -> object:
    if len(frame) > MAX_FRAME_BYTES or not frame.endswith(b"\n"):
        raise InvalidFrame("Oversized or incomplete frame")
    try:
        text = frame.decode("utf-8")
        depth, quoted, escaped = 0, False, False
        for char in text:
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
                    raise InvalidFrame("JSON nesting exceeds limit")
            elif char in "]}":
                depth -= 1
        value = json.loads(text, object_pairs_hook=_object, parse_constant=_constant)
        pending, nodes = [value], 0
        while pending:
            item = pending.pop()
            nodes += 1
            if nodes > MAX_JSON_NODES:
                raise InvalidFrame("JSON structure exceeds limit")
            if isinstance(item, str):
                item.encode("utf-8")  # Reject escaped lone surrogates too.
            elif isinstance(item, dict):
                pending.extend(item.keys())
                pending.extend(item.values())
            elif isinstance(item, list):
                pending.extend(item)
            elif isinstance(item, float):
                import math
                if not math.isfinite(item):
                    raise InvalidFrame("Non-finite JSON number")
        return value
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise InvalidFrame("Invalid JSON frame") from exc
