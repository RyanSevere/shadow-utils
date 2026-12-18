#!/usr/bin/env python3
################################################################################
# File: profile.py
# Path: {PROJECT_ROOT}/python/shadow_utils/tv/profile.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-18
# Description: DeviceProfile, the frozen description of one kind of TV that the
#              caller passes in: the launcher package, the kiosk component and
#              settings path, and the key, app and settings allowlists. Refused
#              at construction, naming the field, when anything is missing.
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


import dataclasses
import re
from dataclasses import dataclass
from typing import Any, Iterable, Mapping

from .adb import TvError

PACKAGE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$")
COMPONENT = re.compile(r"^([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+)/(\.?[A-Za-z0-9_.$]+)$")
DEVICE_PATH = re.compile(r"^/[A-Za-z0-9_.\-/]+$")
KEY = re.compile(r"^[A-Za-z0-9_]+$")
NAMESPACES = ("system", "secure", "global")
SETTING = re.compile(r"^(system|secure|global)/[A-Za-z0-9_.\-]+$")


def _text(field: str, value: Any, pattern: "re.Pattern[str]") -> str:
    if not isinstance(value, str) or not value.strip():
        raise TvError(f"profile field {field} is empty or missing")
    if not pattern.match(value):
        raise TvError(f"profile field {field} is malformed: {value!r}")
    return value


def _allowlist(
    field: str, value: Any, pattern: "re.Pattern[str]", *, allow_empty: bool
) -> frozenset:
    if value is None or isinstance(value, (str, bytes)) or not isinstance(value, Iterable):
        raise TvError(f"profile field {field} must be a collection of strings")
    try:
        items = frozenset(value)
    except TypeError as error:
        raise TvError(f"profile field {field} holds an entry that is not text: {error}") from error
    if not items and not allow_empty:
        raise TvError(f"profile field {field} is empty: an empty allowlist is refused")
    for item in items:
        if not isinstance(item, str) or not pattern.match(item):
            raise TvError(f"profile field {field} holds a malformed entry: {item!r}")
    return items


@dataclass(frozen=True)
class DeviceProfile:
    """Everything product-specific about a TV. The library names no product."""

    launcher_package: str
    kiosk_component: str
    kiosk_settings_path: str
    allowed_keys: frozenset
    allowed_apps: frozenset
    allowed_settings: frozenset

    def __post_init__(self) -> None:
        _text("launcher_package", self.launcher_package, PACKAGE)
        _text("kiosk_component", self.kiosk_component, COMPONENT)
        _text("kiosk_settings_path", self.kiosk_settings_path, DEVICE_PATH)
        for field, pattern, allow_empty in (
            ("allowed_keys", KEY, False),
            ("allowed_apps", PACKAGE, True),
            ("allowed_settings", SETTING, True),
        ):
            value = _allowlist(field, getattr(self, field), pattern, allow_empty=allow_empty)
            object.__setattr__(self, field, value)

    @property
    def kiosk_package(self) -> str:
        """The package half of kiosk_component."""
        return self.kiosk_component.split("/", 1)[0]

    @classmethod
    def from_mapping(cls, data: Mapping[str, Any]) -> "DeviceProfile":
        """Build from a plain mapping, such as parsed JSON, naming any missing or unknown field."""
        names = [field.name for field in dataclasses.fields(cls)]
        missing = [name for name in names if name not in data]
        if missing:
            raise TvError(f"profile is missing the field {', '.join(missing)}")
        extra = sorted(set(data) - set(names))
        if extra:
            raise TvError(f"profile has an unknown field {', '.join(extra)}")
        return cls(**{name: data[name] for name in names})
