#!/usr/bin/env python3
################################################################################
# File: keys.py
# Path: {PROJECT_ROOT}/python/shadow_utils/tv/keys.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Remote-control key presses, limited to the profile's allowlist. A
#              key outside it is refused before adb is called.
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


from .adb import Adb, TvError
from .profile import DeviceProfile


class Keys:
    def __init__(self, adb: Adb, profile: DeviceProfile) -> None:
        self._adb = adb
        self._profile = profile

    def press(self, key: str) -> None:
        """Send one key event. Only keys in the profile's allowlist are sent."""
        if not isinstance(key, str) or key not in self._profile.allowed_keys:
            raise TvError(f"key {key!r} is not in the profile's allowed_keys")
        self._adb.shell(f"input keyevent {key}")
