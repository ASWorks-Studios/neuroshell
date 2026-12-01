"""Inert migration boundaries for capabilities outside the developer terminal."""
import re
import sys

from core.retired_auxiliary import is_retired_api_request
from core.retired_cyber import is_retired_command
from core.retired_python_plugins import is_retired_python_plugin_request
from core.retired_scheduler import is_retired_schedule_request

RETIRED_FEATURES = frozenset({'scrape', 'harvest', 'rag', 'kb', 'cve'})
MESSAGE = ('Scraping, harvesting, and RAG knowledge-base services are retired from '
           'this developer terminal. Use explicit local commands or /help.')


class RetiredFeatureError(RuntimeError):
    pass


def is_retired_request(text: str) -> bool:
    # Match whole command tokens, not filenames, quoted shell strings or archive extraction.
    return is_retired_python_plugin_request(text) or is_retired_schedule_request(text) or is_retired_api_request(text) or is_retired_command(text) or bool(re.match(r"^/?(?:scrape|harvest|rag|kb|cve)(?:\s|$)", text.strip(), re.I)
                or re.match(r"^(?:crawl\s+(?:websites?\s+|urls?\s+)?https?://|extract\s+(?:all\s+)?(?:tables?|links?|urls?|documents?|pdfs?|data|text|content)\s+(?:from\s+)?https?://)", text.strip(), re.I))


def reject(*args, **kwargs):
    raise RetiredFeatureError(MESSAGE)


def main(argv=None) -> int:
    print(MESSAGE, file=sys.stderr)
    return 2


def retirement_message(text: str) -> str:
    if is_retired_python_plugin_request(text):
        from core.retired_python_plugins import MESSAGE as plugin_message
        return plugin_message
    if is_retired_schedule_request(text):
        from core.retired_scheduler import MESSAGE as schedule_message
        return schedule_message
    if is_retired_api_request(text):
        from core.retired_auxiliary import MESSAGE as api_message
        return api_message
    if is_retired_command(text):
        from core.retired_cyber import MESSAGE as cyber_message
        return cyber_message
    return MESSAGE
