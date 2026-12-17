#!/usr/bin/env python3
################################################################################
# File: settings.py
# Path: {PROJECT_ROOT}/python/shadow_utils/tv/settings.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Android settings over the system, secure and global namespaces.
#              get() maps the literal null to UNSET and an unreadable value to
#              UNKNOWN; put() and delete() are limited to the profile's list.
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


import re

from .adb import UNSET, Adb, Reading, TvError, shell_join, unknown
from .profile import NAMESPACES, DeviceProfile

_KEY = re.compile(r"^[A-Za-z0-9_.\-]+$")


def _check(namespace: str, key: str) -> None:
    if namespace not in NAMESPACES:
        raise TvError(f"settings namespace must be one of {', '.join(NAMESPACES)}, got {namespace!r}")
    if not isinstance(key, str) or not _KEY.match(key):
        raise TvError(f"settings key is malformed: {key!r}")


class Settings:
    def __init__(self, adb: Adb, profile: DeviceProfile) -> None:
        self._adb = adb
        self._profile = profile

    def get(self, namespace: str, key: str) -> Reading:
        """The setting's value as text, UNSET when it is not set, or UNKNOWN."""
        _check(namespace, key)
        try:
            output = self._adb.shell(shell_join("settings", "get", namespace, key))
        except TvError as error:
            return unknown("the setting could not be read", f"{error}")
        lines = output.strip().splitlines()
        if len(lines) != 1:
            return unknown("expected one line from settings get", output)
        value = lines[0].strip()
        if value.startswith(("Error", "Exception", "java.lang.")):
            return unknown("settings get printed an error", output)
        if value == "null":
            return Reading(UNSET)
        return Reading(value)

    def _allowed(self, namespace: str, key: str) -> None:
        _check(namespace, key)
        if f"{namespace}/{key}" not in self._profile.allowed_settings:
            raise TvError(f"setting {namespace}/{key} is not in the profile's allowed_settings")

    def put(self, namespace: str, key: str, value: str) -> None:
        """Set a setting. Only entries in the profile's allowlist are written."""
        self._allowed(namespace, key)
        if not isinstance(value, str) or not value or "\n" in value or "\r" in value or "\0" in value:
            raise TvError("a setting value must be a non-empty single line of text")
        self._adb.shell(shell_join("settings", "put", namespace, key, value))

    def delete(self, namespace: str, key: str) -> None:
        """Delete a setting. Only entries in the profile's allowlist are deleted."""
        self._allowed(namespace, key)
        self._adb.shell(shell_join("settings", "delete", namespace, key))
