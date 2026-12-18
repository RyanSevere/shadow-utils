#!/usr/bin/env python3
################################################################################
# File: __init__.py
# Path: {PROJECT_ROOT}/python/shadow_utils/capmap/__init__.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-18
# Description: Package marker for the capability-map engine. Exports the run
#              entry point, the derivation rule, the map loader, the errors and
#              the source protocols; the shipped sources and the probe machinery
#              stay in their own modules.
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


from .model import MapError, load_map
from .probes import derive, roll
from .runner import run
from .sources import (
    CertError,
    ConfigurationError,
    HttpSource,
    PromSource,
    RepoSource,
    SourceError,
    TicketSource,
    UnplacedSource,
    UnplacedTicket,
)

__all__ = [
    "CertError",
    "ConfigurationError",
    "HttpSource",
    "MapError",
    "PromSource",
    "RepoSource",
    "SourceError",
    "TicketSource",
    "UnplacedSource",
    "UnplacedTicket",
    "derive",
    "load_map",
    "roll",
    "run",
]
