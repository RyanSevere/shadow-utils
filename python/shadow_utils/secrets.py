#!/usr/bin/env python3
################################################################################
# File: secrets.py
# Path: {PROJECT_ROOT}/python/shadow_utils/secrets.py
# Created by: Ryan Severe
# Created: 2026-09-19
# Last Updated: 2026-09-19
# Description: Secrets resolver with a TTL cache, an explicit backend selector,
#              per-path namespacing with collision detection, and thread-safe
#              single-flight fetching. The contract is in README.md.
################################################################################
# ===========================================================================
#
#
#            "~,
#                *m,
#                   *9m;
#                       *%pg
#                          "YRWu
#                              *9$&w
#                                  *R$&w
#   ;j]@@W;                   *w,      79&&w;
#   :|*%MT"                     7&&w,      ?78BWw
# . ,|*       -p     ~            *R$$$gw,     '*MU@m,
#            =W/?*%NMWgw             *T&$F ,@w;     "*4[%m,
#              7R$$$$$$$$g          yg$$Gg$@@Hh!j ,w     "*w|j=,
#       ..     ]K@ww[T$Fff            >*MB&&@@Hh ]hk{!!~^     "*v'
#          '|;, *M@@&&$P                 $$&@HHH\  ` ;w,,   ,~""
#            "|jj]]%@F"                  ]$@@H, ;*M%P)a$$C  c
#           . :|j[M"                     ]@@HHr TfR4&$NE*,/~<'
#             `!||j]@@@A`                ]@@Hh~ *TT"" "* ^ r  '~
#                *ojKM"                  l@Hh~  "*|"'   /        `
#                                        @HHkC ,;!"
#                                       ]HHhr/|!"'
#                                       #Hhr!||"
#                             ,@r       hkr!||'
#                                      [k{|!"
#                                     (r!!"        r
#                                     !!"        r
#                                      ";      /
#                                             '
#                                            '
# ===========================================================================


import logging
import os
import threading
import time
from typing import Callable, Dict, Optional

logger = logging.getLogger(__name__)

Fetcher = Callable[[str], Dict[str, str]]

PRODUCTION_ENVIRONMENTS = frozenset({"production", "prod"})


class SecretsError(RuntimeError):
    """Base for every failure this module raises."""


class ConfigurationError(SecretsError):
    """The resolver was misconfigured, or used before configure()."""


class SecretNotFound(SecretsError):
    """A required secret was absent or empty."""


class CollisionError(SecretsError):
    """The same key was served by two different paths."""


class _State:
    # In-memory only. The disk-persisted cache for `local: true` secrets is the
    # seventh delta and is not implemented - see #2.
    def __init__(self) -> None:
        self.configured = False
        self.host = ""
        self.project_id = ""
        self.environment = ""
        self.ttl_seconds = 0.0
        self.fetch: Optional[Fetcher] = None
        self.cache: Dict[str, Dict[str, str]] = {}
        self.expires_at: Dict[str, float] = {}
        self.path_locks: Dict[str, threading.Lock] = {}


_state = _State()
_lock = threading.RLock()


def reset() -> None:
    """Drop all configuration and cached values. Intended for tests."""
    global _state
    with _lock:
        _state = _State()


def _env_fetch(path: str) -> Dict[str, str]:
    """Read a path's secrets from the environment.

    Keys are namespaced as `<PATH>__<KEY>`, upper-cased, with separators
    normalised, so two paths cannot collide in a flat namespace by accident.
    """
    prefix = path.strip("/").replace("/", "_").replace("-", "_").upper() + "__"
    values = {
        name[len(prefix):]: value
        for name, value in os.environ.items()
        if name.startswith(prefix)
    }
    # An empty result and a wrong prefix are indistinguishable to the caller,
    # who just sees None. Names only - never the values.
    logger.debug(
        "env backend: prefix=%s matched=%d keys=%s",
        prefix, len(values), sorted(values),
    )
    return values


# Backends are supplied by the caller, not enumerated here. A utility that names
# a product has to be edited to support the next one, and this one is consumed
# by four repositories in two languages.
#
# 'env' is the exception and is not a product - it is the process environment,
# present in every runtime. An adapter owns its own authentication, which is
# where the isolate-auth-behind-one-function requirement now lives.
_NAMED_BACKENDS: Dict[str, Fetcher] = {
    "env": _env_fetch,
}


def configure(host: str, project_id: str, environment: str, ttl_seconds: float, backend) -> None:
    """Configure the resolver. Must be called before any read.

    `backend` has no default on purpose. The original silently preferred
    environment variables whenever they happened to be present, which is the
    same class of defect as an auth path that falls back instead of aborting.
    Pass 'env', or a callable taking a path and returning a dict.
    """
    if callable(backend):
        fetch: Fetcher = backend
        name = getattr(backend, "__name__", "callable")
    else:
        if backend not in _NAMED_BACKENDS:
            raise ConfigurationError(
                f"Unknown backend {backend!r}. Expected one of "
                f"{sorted(_NAMED_BACKENDS)}, or a callable."
            )
        name = backend
        if backend == "env" and environment.strip().lower() in PRODUCTION_ENVIRONMENTS:
            raise ConfigurationError(
                "Refusing the 'env' backend in a production environment. "
                "Production secrets come from the secrets backend, not from "
                "whatever happens to be in the process environment."
            )
        fetch = _NAMED_BACKENDS[backend]

    with _lock:
        _state.configured = True
        _state.host = host
        _state.project_id = project_id
        _state.environment = environment
        _state.ttl_seconds = float(ttl_seconds)
        _state.fetch = fetch
        _state.cache.clear()
        _state.expires_at.clear()
        _state.path_locks.clear()

    logger.info(
        "Secrets resolver configured: backend=%s environment=%s ttl=%ss project=%s",
        name, environment, ttl_seconds, project_id,
    )


def _require_configured() -> None:
    if not _state.configured:
        raise ConfigurationError("configure() must be called before reading a secret.")


def _fresh(path: str) -> bool:
    return path in _state.cache and time.monotonic() < _state.expires_at.get(path, 0.0)


def _check_collisions(path: str, values: Dict[str, str]) -> None:
    """Refuse to serve a key that another path already serves.

    The original merged every path into one dict, so a duplicate key silently
    overwrote whichever path was fetched first. Namespacing removes the
    overwrite; this makes the ambiguity loud rather than merely survivable.
    """
    for other_path, other_values in _state.cache.items():
        if other_path == path:
            continue
        for key in values:
            if key in other_values:
                raise CollisionError(
                    f"Key {key!r} is served by both {other_path!r} and {path!r}. "
                    "Rename one, or read it from a single path."
                )


def get_all(path: str) -> Dict[str, str]:
    """Return every secret under `path`, fetching if cold or expired."""
    _require_configured()

    with _lock:
        if _fresh(path):
            logger.debug("cache hit: path=%s", path)
            return dict(_state.cache[path])
        path_lock = _state.path_locks.setdefault(path, threading.Lock())

    # Fetch outside the global lock so one slow path cannot stall the others,
    # and under a per-path lock so a cold cache fetches exactly once.
    with path_lock:
        with _lock:
            if _fresh(path):
                # Reached only by a caller that queued behind the fetch below.
                logger.debug("joined in-flight fetch: path=%s", path)
                return dict(_state.cache[path])
            fetch = _state.fetch
            reason = "expired" if path in _state.cache else "cold"

        assert fetch is not None
        logger.debug("fetching: path=%s reason=%s", path, reason)
        values = dict(fetch(path))

        with _lock:
            _check_collisions(path, values)
            _state.cache[path] = values
            _state.expires_at[path] = time.monotonic() + _state.ttl_seconds
            return dict(values)


def get(path: str, key: str) -> Optional[str]:
    """Return one secret, or None when it is absent."""
    return get_all(path).get(key)


def require(path: str, key: str) -> str:
    """Return one secret, raising when it is absent or empty.

    Empty counts as absent. A blank credential fails later, further from the
    cause, and in a way that reads like a permissions problem.
    """
    value = get(path, key)
    if not value:
        raise SecretNotFound(
            f"Required secret {key!r} at path {path!r} is missing or empty. "
            "Refusing to continue without it."
        )
    return value
