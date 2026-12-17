#!/usr/bin/env python3
################################################################################
# File: message.py
# Path: {PROJECT_ROOT}/python/shadow_utils/tv/message.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Show a text message full screen on a TV. show() wakes the TV, pushes
#              the page, loads it in the kiosk and confirms it by pixel; watch()
#              polls until the outcome is known; restore() puts the TV back as it
#              was. The page's background colour is the protocol read by pixel.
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


import importlib.resources
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import quote as url_quote

from .adb import NONE, UNKNOWN, Adb, TvError
from .apps import Apps
from .kiosk import Kiosk
from .power import ASLEEP, AWAKE, Power
from .profile import DeviceProfile
from .screen import Screen

# Where the page is pushed on the device. The same path is overwritten each time.
# /data/local/tmp/ is readable as a file:// URL without the kiosk holding storage
# permission, which a page under /sdcard would need.
DEVICE_PAGE_PATH = "/data/local/tmp/shadow_utils_tv_message.html"

MAX_TEXT = 280
MIN_MINUTES = 1
MAX_MINUTES = 120

# The pixel the page's background colour is read from.
PROBE = (100, 100)

# Outcomes. SHOWING is reported only while polling. "replaced" is the caller's
# to record, when a second message takes over; the library never produces it.
SHOWING = "showing"
DISMISSED = "dismissed"
TIMED_OUT = "timed_out"
TV_OFF = "tv_off"
LEFT = "left"
FAILED = "failed"


@dataclass(frozen=True)
class Outcome:
    kind: str
    reason: str = ""


@dataclass(frozen=True)
class Before:
    """The TV's state before a message: the caller keeps it and passes it to restore()."""

    power: Any
    front: Any
    kiosk_url: Optional[str] = None


def page_html() -> str:
    """The message page, loaded from the package data."""
    return importlib.resources.files(__package__).joinpath("message.html").read_text(encoding="utf-8")


def classify(pixel: tuple) -> str:
    """Read the page's state from the probe pixel: showing, timed out or dismissed."""
    r, g, b = pixel[0], pixel[1], pixel[2]
    if r + g + b > 30:
        return SHOWING
    if b >= 10:
        return TIMED_OUT
    return DISMISSED


def _validate(text: Any, minutes: Any) -> None:
    if not isinstance(text, str) or not text.strip():
        raise TvError("message text must not be empty")
    # The page cuts the text with .slice(0, 280), which counts UTF-16 code units, so
    # count the same unit here: a character outside the BMP is two units, not one.
    units = len(text.encode("utf-16-le", "surrogatepass")) // 2
    if units > MAX_TEXT:
        raise TvError(f"message text is {units} UTF-16 units; the limit is {MAX_TEXT}")
    if isinstance(minutes, bool) or not isinstance(minutes, int):
        raise TvError(f"minutes must be a whole number, got {minutes!r}")
    if not MIN_MINUTES <= minutes <= MAX_MINUTES:
        raise TvError(f"minutes must be {MIN_MINUTES} to {MAX_MINUTES}, got {minutes}")


def _positive(name: str, value: Any, allow_zero: bool = False) -> None:
    bad = isinstance(value, bool) or not isinstance(value, (int, float))
    if bad or value < 0 or (value == 0 and not allow_zero):
        raise TvError(f"{name} must be a positive number, got {value!r}")


class Message:
    def __init__(
        self,
        adb: Adb,
        profile: DeviceProfile,
        power: Power,
        apps: Apps,
        kiosk: Kiosk,
        screen: Screen,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
    ) -> None:
        self._adb = adb
        self._profile = profile
        self._power = power
        self._apps = apps
        self._kiosk = kiosk
        self._screen = screen
        self._sleep = sleep
        self._clock = clock

    def show(self, text: str, minutes: int, *, confirm_wait: float = 10.0, poll: float = 1.0) -> None:
        """Show a message and confirm by pixel that it is showing; raise if it is not.

        A second show while one is showing replaces it. The caller records that.
        """
        _validate(text, minutes)
        _positive("confirm_wait", confirm_wait)
        _positive("poll", poll)
        self._power.wake()
        with tempfile.TemporaryDirectory() as folder:
            local = Path(folder) / "message.html"
            local.write_bytes(page_html().encode("utf-8"))
            self._adb.push(str(local), DEVICE_PAGE_PATH)
        query = f"t={url_quote(text, safe='')}&m={minutes}"
        self._kiosk.load_url(f"file://{DEVICE_PAGE_PATH}?{query}")
        deadline = self._clock() + confirm_wait
        while True:
            reading = self._screen.pixel(*PROBE)
            if reading.known and classify(reading.value) == SHOWING:
                return
            if self._clock() >= deadline:
                seen = reading.reason if not reading.known else classify(reading.value)
                raise TvError(f"the message was not confirmed showing; last read: {seen}")
            self._sleep(poll)

    def _look(self) -> tuple:
        """One look at the TV: (Outcome, "") when known, (None, reason) when not."""
        power = self._power.state()
        if not power.known:
            return None, power.reason
        if power.value is ASLEEP:
            return Outcome(TV_OFF), ""
        front = self._apps.front()
        if not front.known:
            return None, front.reason
        if front.value != self._profile.kiosk_package:
            return Outcome(LEFT, f"front app: {front.value!r}"), ""
        try:
            pixel = self._screen.pixel(*PROBE)
        except TvError as error:
            return None, str(error)
        if not pixel.known:
            return None, pixel.reason
        return Outcome(classify(pixel.value)), ""

    def watch(
        self,
        minutes: int,
        *,
        poll: float = 2.0,
        grace: float = 30.0,
        max_unknown: int = 5,
        on_poll: Optional[Callable[[Outcome], None]] = None,
    ) -> Outcome:
        """Poll until the outcome is known and return it.

        SHOWING goes only to on_poll, once per poll. The watch gives up as FAILED
        after max_unknown unreadable polls in a row, or when the message has
        outlived its minutes plus grace seconds.
        """
        _positive("minutes", minutes)
        _positive("poll", poll)
        _positive("grace", grace, allow_zero=True)
        if isinstance(max_unknown, bool) or not isinstance(max_unknown, int) or max_unknown < 1:
            raise TvError(f"max_unknown must be 1 or more, got {max_unknown!r}")
        deadline = self._clock() + minutes * 60 + grace
        unreadable = 0
        while True:
            outcome, why = self._look()
            if outcome is None:
                unreadable += 1
                if unreadable >= max_unknown:
                    return Outcome(FAILED, f"{unreadable} unreadable polls in a row; last: {why}")
            else:
                unreadable = 0
                if outcome.kind != SHOWING:
                    return outcome
                if on_poll is not None:
                    on_poll(outcome)
            if self._clock() >= deadline:
                return Outcome(FAILED, "the deadline passed with the message still showing")
            self._sleep(poll)

    def capture(self, kiosk_url: Optional[str] = None) -> Before:
        """Read the TV's state before a message. A state that cannot be read stays UNKNOWN."""
        return Before(self._power.state().value, self._apps.front().value, kiosk_url)

    def restore(self, before: Before, outcome: Outcome) -> bool:
        """Put the TV back as `before` found it. Returns False when it did nothing.

        Nothing is done after TV_OFF or LEFT: the TV was switched off, or someone
        moved on, and that is not ours to undo. A before state that was not read
        is refused, never guessed at.
        """
        if outcome.kind in (TV_OFF, LEFT):
            return False
        if before.power is ASLEEP:
            self._power.sleep()
            return True
        if before.power is not AWAKE or before.front is UNKNOWN:
            raise TvError("the state before the message was not read; nothing was restored")
        front = before.front
        if front is NONE or front == self._profile.launcher_package:
            self._adb.shell("input keyevent KEYCODE_HOME")
        elif front == self._profile.kiosk_package:
            if not before.kiosk_url:
                raise TvError("the kiosk was in front but its page was not recorded; nothing was restored")
            self._kiosk.load_url(before.kiosk_url)
        else:
            self._apps.open(front)
        return True
