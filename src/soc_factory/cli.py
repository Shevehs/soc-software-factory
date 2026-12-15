"""The command line of soc-factory. The parser and the commands move here from factory.py (ADR 0013)."""

from soc_factory import factory


def main(argv=None):
    """Run the command; return its exit code."""
    return factory.main(argv)
