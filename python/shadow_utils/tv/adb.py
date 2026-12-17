#!/usr/bin/env python3
################################################################################
# File: adb.py
# Path: {PROJECT_ROOT}/python/shadow_utils/tv/adb.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: The adb layer for shadow_utils.tv: TvError, the UNKNOWN, UNSET and
#              NONE markers, the Reading result, and Adb, which runs the adb
#              binary through an injectable runner with a timeout on every call
#              and -s <serial> on every device command.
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
import shlex
import subprocess
from dataclasses import dataclass
from typing import Any, Callable, Optional

DEFAULT_TIMEOUT = 10.0

_CONNECTED = re.compile(r"^(?:already )?connected to ", re.IGNORECASE | re.MULTILINE)
_SERIAL = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:\-]*$")


class TvError(Exception):
    """A write failed, an argument was refused, or a command could not run.

    Carries the command, the exit code (None when the command never ran to an
    exit) and the combined output, so the message names all three.
    """

    def __init__(
        self,
        message: str,
        *,
        command: str = "",
        returncode: Optional[int] = None,
        output: str = "",
    ) -> None:
        self.reason = message
        self.command = command
        self.returncode = returncode
        self.output = output
        text = message
        if command:
            text += f" (command: {command}; exit code: {returncode}; output: {output.strip()!r})"
        super().__init__(text)


class Marker:
    """A named singleton such as UNKNOWN. Compare with `is`."""

    __slots__ = ("name",)

    def __init__(self, name: str) -> None:
        self.name = name

    def __repr__(self) -> str:
        return self.name

    def __copy__(self) -> "Marker":
        return self

    def __deepcopy__(self, memo: Any) -> "Marker":
        return self


UNKNOWN = Marker("UNKNOWN")
UNSET = Marker("UNSET")
NONE = Marker("NONE")


@dataclass(frozen=True)
class Reading:
    """What a read returns: a value, or UNKNOWN with the reason it is unknown."""

    value: Any
    reason: str = ""

    def __post_init__(self) -> None:
        if self.value is UNKNOWN and not self.reason:
            raise ValueError("an UNKNOWN reading needs a reason")
        if self.value is not UNKNOWN and self.reason:
            raise ValueError("only an UNKNOWN reading carries a reason")

    @property
    def known(self) -> bool:
        return self.value is not UNKNOWN


def unknown(reason: str, output: str = "") -> Reading:
    """An UNKNOWN reading. The raw output, when there is any, goes in the reason."""
    text = reason if not output.strip() else f"{reason}: {output.strip()!r}"
    return Reading(UNKNOWN, text)


def quote(text: str) -> str:
    """Quote one argument for the device's shell."""
    return shlex.quote(text)


def shell_join(*parts: str) -> str:
    return " ".join(quote(part) for part in parts)


def subprocess_runner(argv: list, timeout: float):
    """The default runner. Failures to run become TvError, never an empty result."""
    text = "exec-out" not in argv
    command = " ".join(argv)
    try:
        if text:
            return subprocess.run(
                argv, capture_output=True, text=True, errors="replace", timeout=timeout
            )
        return subprocess.run(argv, capture_output=True, text=False, timeout=timeout)
    except FileNotFoundError as error:
        raise TvError("adb binary not found", command=command, output=str(error)) from error
    except subprocess.TimeoutExpired as error:
        raise TvError(f"timed out after {timeout}s", command=command) from error
    except OSError as error:
        raise TvError("adb could not be run", command=command, output=str(error)) from error


def _text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return "" if value is None else str(value)


def _check_timeout(value: Any, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        raise TvError(f"{what} must be a positive number of seconds, got {value!r}")
    return value


class Adb:
    """Runs adb against one device. The runner is injectable: a callable taking
    (argv, timeout) and returning an object with returncode, stdout and stderr."""

    def __init__(
        self,
        serial: str,
        *,
        runner: Optional[Callable] = None,
        adb_path: str = "adb",
        timeout: float = DEFAULT_TIMEOUT,
    ) -> None:
        if not isinstance(serial, str) or not _SERIAL.match(serial):
            raise TvError(f"serial is not a valid adb serial: {serial!r}")
        if not isinstance(adb_path, str) or not adb_path:
            raise TvError("adb_path must be a non-empty string")
        self.serial = serial
        self._adb_path = adb_path
        self._runner = runner or subprocess_runner
        self._timeout = _check_timeout(timeout, "timeout")

    def _call(self, tail: list, timeout: Optional[float]):
        seconds = self._timeout if timeout is None else _check_timeout(timeout, "timeout")
        argv = [self._adb_path, *tail]
        return argv, self._runner(argv, seconds)

    def _device(self, tail: list, timeout: Optional[float]):
        argv, result = self._call(["-s", self.serial, *tail], timeout)
        if result.returncode != 0:
            raise TvError(
                "adb command failed",
                command=" ".join(argv),
                returncode=result.returncode,
                output=_text(result.stdout) + _text(result.stderr),
            )
        return result

    def connect(self, timeout: Optional[float] = None) -> None:
        """Connect to the device. Judged on the output text: adb exits 0 either way."""
        argv, result = self._call(["connect", self.serial], timeout)
        output = _text(result.stdout) + _text(result.stderr)
        if not _CONNECTED.search(output):
            raise TvError(
                "adb connect did not report a connection",
                command=" ".join(argv),
                returncode=result.returncode,
                output=output,
            )

    def shell(self, command: str, timeout: Optional[float] = None) -> str:
        """Run a command on the device and return its stdout. Non-zero exit raises."""
        if not isinstance(command, str) or not command.strip():
            raise TvError("shell command must be a non-empty string")
        result = self._device(["shell", command], timeout)
        return _text(result.stdout).replace("\r\n", "\n")

    def exec_out(self, command: str, timeout: Optional[float] = None) -> bytes:
        """Run a command on the device and return its stdout as raw bytes."""
        if not isinstance(command, str) or not command.strip():
            raise TvError("exec-out command must be a non-empty string")
        result = self._device(["exec-out", command], timeout)
        if not isinstance(result.stdout, bytes):
            raise TvError("exec-out did not return bytes", command=command)
        return result.stdout

    def push(self, local: str, remote: str, timeout: Optional[float] = None) -> None:
        """Copy a local file to the device."""
        self._device(["push", str(local), remote], timeout)
