"""Exact retirement boundary for the legacy in-process Python extension loader."""
MESSAGE = ("Legacy Python plugins are retired. No plugin was loaded or trust record changed. "
           "Use explicit reviewed project commands; existing plugin files are preserved.")


class RetiredPythonPluginError(RuntimeError):
    pass


def is_retired_python_plugin_request(text: str) -> bool:
    words = text.strip().lower().split()
    return bool(words) and words[0] in {'/plugin', '/plugins'}


def reject(*args, **kwargs):
    raise RetiredPythonPluginError(MESSAGE)
