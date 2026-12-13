"""Language adapters: everything language-specific sits behind one interface."""

from gauntlet.adapters.base import LanguageAdapter
from gauntlet.adapters.python import PythonAdapter

ADAPTERS: dict[str, LanguageAdapter] = {"python": PythonAdapter()}


def get_adapter(language: str) -> LanguageAdapter:
    try:
        return ADAPTERS[language]
    except KeyError:
        raise ValueError(f"no adapter for language {language!r}") from None
