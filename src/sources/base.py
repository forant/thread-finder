"""Source adapter interface + registry.

A *source* knows how to discover candidate :class:`Thread` objects for a
project. Everything downstream (intent, scoring, digest) is source-agnostic, so
adding YouTube / StackExchange / Hacker News later means writing one new
adapter and registering it here — no core changes.
"""
from __future__ import annotations

import abc
from typing import Callable, Type

from ..core.models import Thread
from ..core.project import Project

_REGISTRY: dict[str, Type["Source"]] = {}


def register(name: str) -> Callable[[Type["Source"]], Type["Source"]]:
    def deco(cls: Type["Source"]) -> Type["Source"]:
        _REGISTRY[name] = cls
        return cls
    return deco


def get_source(name: str) -> "Source":
    if name not in _REGISTRY:
        raise KeyError(
            f"Unknown source '{name}'. Registered: {sorted(_REGISTRY)}"
        )
    return _REGISTRY[name]()


def available_sources() -> list[str]:
    return sorted(_REGISTRY)


class Source(abc.ABC):
    """Base class every source adapter implements."""

    #: registry key, e.g. "reddit"
    name: str = ""
    #: broad category stamped onto Thread.source_type, e.g. "forum"
    source_type: str = ""

    @abc.abstractmethod
    def scan(self, project: Project) -> list[Thread]:
        """Discover candidate threads for ``project`` and return them normalized."""
        raise NotImplementedError
