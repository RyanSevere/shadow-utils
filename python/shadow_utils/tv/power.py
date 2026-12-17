#!/usr/bin/env python3
################################################################################
# File: power.py
# Path: {PROJECT_ROOT}/python/shadow_utils/tv/power.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Power control for one TV: state() reads the wakefulness and gives
#              AWAKE, ASLEEP or UNKNOWN; wake() sends the wake key; sleep() sends
#              the sleep key, re-reads after a wait, retries once, then raises.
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
from typing import Callable

from .adb import Adb, Marker, Reading, TvError, unknown

AWAKE = Marker("AWAKE")
ASLEEP = Marker("ASLEEP")

DEFAULT_SLEEP_WAIT = 2.0

_WAKEFULNESS = re.compile(r"mWakefulness=(\w+)")
_STATES = {"awake": AWAKE, "asleep": ASLEEP, "dozing": ASLEEP}


class Power:
    def __init__(self, adb: Adb, sleep: Callable[[float], None]) -> None:
        self._adb = adb
        self._sleep = sleep

    def state(self) -> Reading:
        """AWAKE, ASLEEP (Dozing counts) or UNKNOWN with the reason."""
        try:
            output = self._adb.shell("dumpsys power | grep mWakefulness=")
        except TvError as error:
            return unknown("power state could not be read", f"{error}")
        match = _WAKEFULNESS.search(output)
        if not match:
            return unknown("no mWakefulness= value in the output", output)
        state = _STATES.get(match.group(1).lower())
        if state is None:
            return unknown(f"unrecognised wakefulness {match.group(1)!r}", output)
        return Reading(state)

    def wake(self) -> None:
        self._adb.shell("input keyevent KEYCODE_WAKEUP")

    def sleep(self, wait: float = DEFAULT_SLEEP_WAIT) -> None:
        """Put the TV to sleep, checked. A TV already asleep gets no key.

        Presses the sleep key, waits, re-reads; presses once more if it is not
        asleep, waits, re-reads, and raises if it still is not.
        """
        if isinstance(wait, bool) or not isinstance(wait, (int, float)) or wait < 0:
            raise TvError(f"wait must be zero or more seconds, got {wait!r}")
        current = self.state()
        if current.value is ASLEEP:
            return
        for _ in range(2):
            self._adb.shell("input keyevent KEYCODE_SLEEP")
            self._sleep(wait)
            current = self.state()
            if current.value is ASLEEP:
                return
        shown = current.reason if not current.known else repr(current.value)
        raise TvError(f"the TV did not go to sleep after two tries; last read: {shown}")
