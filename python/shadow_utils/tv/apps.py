#!/usr/bin/env python3
################################################################################
# File: apps.py
# Path: {PROJECT_ROOT}/python/shadow_utils/tv/apps.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-18
# Description: Apps on the TV: front() names the package in front (NONE when
#              nothing is resumed), installed() lists packages, open() starts an
#              app from the profile's allowlist, trying the TV launcher entry
#              before the phone-style one. No install, uninstall, enable
#              or disable, ever.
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

from .adb import NONE, Adb, Reading, TvError, shell_join, unknown
from .profile import DeviceProfile

_RESUMED = re.compile(r"mResumedActivity:.*?\bu\d+ ([^\s/]+)/")
_PACKAGE_LINE = re.compile(r"^package:(\S+)$")
# The TV entry first, then the phone-style one.
_CATEGORIES = (
    "android.intent.category.LEANBACK_LAUNCHER",
    "android.intent.category.LAUNCHER",
)
_NO_ACTIVITY = "No activities found to run"


class Apps:
    def __init__(self, adb: Adb, profile: DeviceProfile) -> None:
        self._adb = adb
        self._profile = profile

    def front(self) -> Reading:
        """The package in front, NONE when nothing is resumed, or UNKNOWN.

        No match from grep (exit 1, nothing printed) is normal while the TV is
        asleep, so it is NONE. Any other failure is UNKNOWN.
        """
        try:
            output = self._adb.shell("dumpsys activity activities | grep mResumedActivity")
        except TvError as error:
            if error.returncode == 1 and not error.output.strip():
                return Reading(NONE)
            return unknown("the front app could not be read", f"{error}")
        match = _RESUMED.search(output)
        if not match:
            return unknown("no resumed activity could be parsed", output)
        return Reading(match.group(1))

    def installed(self) -> Reading:
        """The set of installed package names, or UNKNOWN."""
        try:
            output = self._adb.shell("pm list packages")
        except TvError as error:
            return unknown("the package list could not be read", f"{error}")
        names = set()
        for line in output.splitlines():
            if not line.strip():
                continue
            match = _PACKAGE_LINE.match(line.strip())
            if not match:
                return unknown("unparseable line in the package list", output)
            names.add(match.group(1))
        if not names:
            return unknown("the package list is empty", output)
        return Reading(frozenset(names))

    def open(self, package: str) -> None:
        """Start an app. Only packages in the profile's allowlist are opened."""
        if not isinstance(package, str) or package not in self._profile.allowed_apps:
            raise TvError(f"app {package!r} is not in the profile's allowed_apps")
        for category in _CATEGORIES:
            command = shell_join("monkey", "-p", package, "-c", category, "1")
            try:
                output = self._adb.shell(command)
            except TvError as error:
                if _NO_ACTIVITY in error.output and category != _CATEGORIES[-1]:
                    continue
                raise
            if _NO_ACTIVITY in output:
                if category != _CATEGORIES[-1]:
                    continue
                raise TvError(
                    "the app could not be started", command=command, returncode=0, output=output
                )
            if "monkey aborted" in output:
                raise TvError(
                    "the app could not be started", command=command, returncode=0, output=output
                )
            return
