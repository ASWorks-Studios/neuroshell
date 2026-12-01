"""Exact migration boundary for the removed duplicate HTTP API."""
MESSAGE = ("The auxiliary HTTP API is retired. No server was started or changed. "
           "Use the local terminal; the browser terminal is also retired.")


class RetiredAuxiliaryAPIError(RuntimeError):
    pass


def is_retired_api_request(text: str) -> bool:
    words = text.strip().lower().split()
    if not words:
        return False
    return words[0] == '/api' or words[:2] in [
        ['api', 'start'], ['start', 'api'], ['api', 'stop'], ['stop', 'api'],
        ['api', 'status'], ['api', 'restart'], ['restart', 'api']]


def reject(*args, **kwargs):
    raise RetiredAuxiliaryAPIError(MESSAGE)
