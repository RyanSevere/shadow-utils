#!/usr/bin/env python3
################################################################################
# File: kiosk.py
# Path: {PROJECT_ROOT}/python/shadow_utils/tv/kiosk.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Control of the kiosk browser the profile names: load_url() opens a
#              page in it, to_front() brings it forward, push_settings() writes
#              its settings file, restarts it and checks it is in front.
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


import json
import re
import tempfile
from pathlib import Path
from typing import Callable

from .adb import Adb, TvError, shell_join
from .apps import Apps
from .profile import DeviceProfile

DEFAULT_FRONT_WAIT = 10.0
POLL_SECONDS = 1.0

_URL = re.compile(r"^(?:https?|file)://[^\s\x00-\x1f]+$")
_AM_ERROR = re.compile(r"^(?:Error|Exception)\b", re.MULTILINE)


class Kiosk:
    def __init__(
        self,
        adb: Adb,
        profile: DeviceProfile,
        apps: Apps,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
    ) -> None:
        self._adb = adb
        self._profile = profile
        self._apps = apps
        self._sleep = sleep
        self._clock = clock

    def _start(self, *args: str) -> None:
        """Run am start. am prints Error text and still exits 0, so read the text."""
        command = shell_join("am", "start", *args)
        output = self._adb.shell(command)
        if _AM_ERROR.search(output):
            raise TvError("am start reported an error", command=command, returncode=0, output=output)

    def load_url(self, url: str) -> None:
        """Open a URL in the kiosk app: a VIEW intent aimed at the profile's component."""
        if not isinstance(url, str) or not _URL.match(url):
            raise TvError(f"url must be http, https or file with no whitespace, got {url!r}")
        self._start(
            "-a", "android.intent.action.VIEW", "-d", url, "-n", self._profile.kiosk_component
        )

    def to_front(self) -> None:
        """Bring the kiosk app to the front."""
        self._start("-n", self._profile.kiosk_component)

    def push_settings(self, json_text: str, wait: float = DEFAULT_FRONT_WAIT) -> None:
        """Write the kiosk's settings file, restart the app, and check it is in front."""
        if not isinstance(json_text, str) or not json_text.strip():
            raise TvError("settings text must be a non-empty string")
        try:
            json.loads(json_text)
        except ValueError as error:
            raise TvError(f"settings text is not valid JSON: {error}") from error
        with tempfile.TemporaryDirectory() as folder:
            local = Path(folder) / "settings.json"
            local.write_bytes(json_text.encode("utf-8"))
            self._adb.push(str(local), self._profile.kiosk_settings_path)
        self._adb.shell(shell_join("am", "force-stop", self._profile.kiosk_package))
        self.to_front()
        deadline = self._clock() + wait
        while True:
            reading = self._apps.front()
            if reading.value == self._profile.kiosk_package:
                return
            if self._clock() >= deadline:
                shown = reading.reason if not reading.known else repr(reading.value)
                raise TvError(f"the kiosk app is not in front after the restart; front: {shown}")
            self._sleep(POLL_SECONDS)
