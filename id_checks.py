"""Refuse anything but plain numbers where a Basecamp ID is expected.

IDs are placed straight into request addresses, so a value containing ``/``,
``..``, ``?`` or ``#`` could send a request somewhere else. Decorating the client
class checks every method parameter named ``*_id`` or ``*_ids``, so a new method
is covered by following the naming.
"""

from __future__ import annotations

import functools
import inspect
import re

# ASCII digits only: ``\d`` and ``str.isdigit`` accept other scripts.
_NUMBER = re.compile(r"[0-9]+")
_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
_UNSAFE_IN_ENDPOINT = ("..", "?", "#", "%", "\\")


def require_id(name, value) -> None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return
    if isinstance(value, str) and _NUMBER.fullmatch(value):
        return
    raise ValueError(f"{name} must be a numeric Basecamp ID, got {str(value)[:40]!r}")


def require_date(name, value) -> None:
    if not isinstance(value, str) or not _DATE.fullmatch(value):
        raise ValueError(f"{name} must be a date as YYYY-MM-DD, got {str(value)[:40]!r}")


def require_safe_endpoint(endpoint: str) -> None:
    """Backstop for addresses built outside the checked methods."""
    if any(part in endpoint for part in _UNSAFE_IN_ENDPOINT):
        raise ValueError(f"Refusing unsafe Basecamp endpoint {endpoint[:80]!r}")


def _checked(method):
    signature = inspect.signature(method)
    id_params = {
        name: param.default is not inspect.Parameter.empty
        for name, param in signature.parameters.items()
        # account_id is server configuration, not caller input.
        if name.endswith(("_id", "_ids")) and name != "account_id"
    }
    if not id_params:
        return method

    @functools.wraps(method)
    def wrapper(*args, **kwargs):
        bound = signature.bind(*args, **kwargs)
        for name, optional in id_params.items():
            value = bound.arguments.get(name)
            # None or "" means "not given" for an optional parameter.
            if name not in bound.arguments or (optional and value in (None, "")):
                continue
            if name.endswith("_ids") and isinstance(value, (list, tuple, set)):
                for item in value:
                    require_id(name, item)
            else:
                require_id(name, value)
        return method(*args, **kwargs)

    return wrapper


def checked_ids(cls):
    """Class decorator: apply the ID check to every method that takes an ID."""
    for name, member in list(vars(cls).items()):
        if inspect.isfunction(member):
            setattr(cls, name, _checked(member))
    return cls
