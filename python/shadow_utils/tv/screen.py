#!/usr/bin/env python3
################################################################################
# File: screen.py
# Path: {PROJECT_ROOT}/python/shadow_utils/tv/screen.py
# Created by: Ryan Severe
# Created: 2026-12-16
# Last Updated: 2026-12-16
# Description: Screen reads from the screencap header and pixel data. size() uses
#              the 12-byte header (width, height, format), never wm size, which
#              can report a different size; pixel() reads one RGBA pixel.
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


import struct
from typing import Optional, Tuple

from .adb import Adb, Reading, TvError, unknown

HEADER_BYTES = 12
MAX_DIMENSION = 20000
# screencap pixel formats whose bytes are R, G, B, then A or padding.
RGB_ORDER_FORMATS = (1, 2)


class Screen:
    def __init__(self, adb: Adb) -> None:
        self._adb = adb

    def _header(self) -> Tuple[Optional[Tuple[int, int, int]], Optional[Reading]]:
        try:
            raw = self._adb.exec_out(f"screencap | head -c {HEADER_BYTES}")
        except TvError as error:
            return None, unknown("the screen header could not be read", f"{error}")
        if len(raw) != HEADER_BYTES:
            return None, unknown(f"expected {HEADER_BYTES} header bytes, got {len(raw)}", raw.hex())
        width, height, fmt = struct.unpack("<III", raw)
        if not (0 < width <= MAX_DIMENSION and 0 < height <= MAX_DIMENSION):
            return None, unknown(f"implausible screen size {width}x{height}", raw.hex())
        return (width, height, fmt), None

    def size(self) -> Reading:
        """(width, height) of the framebuffer from the screencap header, or UNKNOWN."""
        header, failure = self._header()
        if header is None:
            return failure  # type: ignore[return-value]
        return Reading((header[0], header[1]))

    def pixel(self, x: int, y: int) -> Reading:
        """(r, g, b, a) of one pixel, or UNKNOWN. Outside the framebuffer is refused."""
        for name, value in (("x", x), ("y", y)):
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise TvError(f"{name} must be a non-negative integer, got {value!r}")
        header, failure = self._header()
        if header is None:
            return failure  # type: ignore[return-value]
        width, height, fmt = header
        if x >= width or y >= height:
            raise TvError(f"pixel ({x}, {y}) is outside the {width}x{height} framebuffer")
        if fmt not in RGB_ORDER_FORMATS:
            return unknown(f"unsupported screencap pixel format {fmt}")
        wanted = HEADER_BYTES + (y * width + x + 1) * 4
        try:
            raw = self._adb.exec_out(f"screencap | head -c {wanted}")
        except TvError as error:
            return unknown("the pixel could not be read", f"{error}")
        if len(raw) != wanted:
            return unknown(f"expected {wanted} bytes of screen data, got {len(raw)}")
        r, g, b, a = raw[-4:]
        return Reading((r, g, b, a))
