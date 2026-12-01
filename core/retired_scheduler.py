"""Migration boundary for the optional natural-language scheduler, not OS tools."""
MESSAGE = ("Natural-language scheduling is retired. No task was installed or changed. "
           "Use an explicit reviewed crontab, schtasks or systemd command.")


class RetiredSchedulerError(RuntimeError):
    pass


def reject(*args, **kwargs):
    raise RetiredSchedulerError(MESSAGE)


def is_retired_schedule_request(text: str) -> bool:
    words = text.strip().lower().split()
    if not words:
        return False
    if words[0] in {'schedule', '/schedule', '/workflow'}:
        return True
    if len(words) < 2 or words[0] != 'every':
        return False
    return words[1] in {'day', 'monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'} or (
        words[1].isascii() and words[1].isdigit())
