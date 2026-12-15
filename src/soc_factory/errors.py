"""The error the commands report, and how a value is shown in a message."""

import re


class FactoryError(Exception):
    """A user-facing error: bad arguments, refused destination, or an unreadable lock file."""


def clean(text):
    """Printable ASCII only: names read from a target repository may carry control characters."""
    return re.sub(r"[^\x20-\x7e]", "?", str(text))
