#!/usr/bin/env python3
################################################################################
# File: __init__.py
# Path: {PROJECT_ROOT}/python/shadow_utils/tv/__init__.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Product-agnostic control of an Android TV over adb. Tv ties one
#              Adb connection to a DeviceProfile and exposes the parts: power,
#              keys, apps, settings, kiosk, screen and message. Every read returns
#              a Reading that is UNKNOWN, with a reason, when it cannot be trusted.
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


import time
from typing import Callable

from .adb import NONE, UNKNOWN, UNSET, Adb, Reading, TvError
from .apps import Apps
from .keys import Keys
from .kiosk import Kiosk
from .message import Message
from .power import ASLEEP, AWAKE, Power
from .profile import DeviceProfile
from .screen import Screen
from .settings import Settings

__all__ = [
    "Tv",
    "Adb",
    "DeviceProfile",
    "TvError",
    "Reading",
    "UNKNOWN",
    "UNSET",
    "NONE",
    "AWAKE",
    "ASLEEP",
]


class Tv:
    """One TV. Holds no global state and takes no locks: one call at a time per TV
    is the caller's job. `sleep` and `clock` are injectable so tests run instantly."""

    def __init__(
        self,
        adb: Adb,
        profile: DeviceProfile,
        *,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.adb = adb
        self.profile = profile
        self.power = Power(adb, sleep)
        self.keys = Keys(adb, profile)
        self.apps = Apps(adb, profile)
        self.settings = Settings(adb, profile)
        self.kiosk = Kiosk(adb, profile, self.apps, sleep, clock)
        self.screen = Screen(adb)
        self.message = Message(
            adb, profile, self.power, self.apps, self.kiosk, self.screen, sleep, clock
        )

    def connect(self) -> None:
        """Connect over the network; already connected succeeds."""
        self.adb.connect()
