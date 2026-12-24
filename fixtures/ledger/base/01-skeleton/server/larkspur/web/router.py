"""Matches a method and a path to a handler.

Patterns are literal paths in which {name} stands for one segment. Routes are tried in the order
they were added, so /api/payouts/quote has to be added before /api/payouts/{id}.
"""

import re
from collections.abc import Callable
from typing import NamedTuple

from larkspur.errors import MethodNotAllowed, NotFound

_PLACEHOLDER = re.compile(r"\{(\w+)\}")


class Route(NamedTuple):
    method: str
    pattern: str
    handler: Callable
    role: str | None


class Router:
    def __init__(self):
        self._routes: list[tuple[re.Pattern, Route]] = []

    def add(
        self, method: str, pattern: str, handler: Callable, role: str | None = "viewer"
    ) -> None:
        """Register a handler; a route with role None needs no session."""
        route = Route(method, pattern, handler, role)
        self._routes.append((_compile(pattern), route))

    def match(self, method: str, path: str) -> tuple[Route, dict[str, str]]:
        """Return the first fitting route and the values of its placeholders."""
        path_known = False
        for regex, route in self._routes:
            found = regex.fullmatch(path)
            if found is None:
                continue
            if route.method == method:
                return route, found.groupdict()
            path_known = True
        if path_known:
            raise MethodNotAllowed(f"{method} is not allowed on {path}")
        raise NotFound(f"no such address: {path}")


def _compile(pattern: str) -> re.Pattern:
    regex = ""
    end = 0
    for placeholder in _PLACEHOLDER.finditer(pattern):
        regex += re.escape(pattern[end : placeholder.start()])
        regex += f"(?P<{placeholder.group(1)}>[^/]+)"
        end = placeholder.end()
    return re.compile(regex + re.escape(pattern[end:]))
