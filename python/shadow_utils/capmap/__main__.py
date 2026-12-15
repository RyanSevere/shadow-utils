#!/usr/bin/env python3
################################################################################
# File: __main__.py
# Path: {PROJECT_ROOT}/python/shadow_utils/capmap/__main__.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-14
# Description: Command line for the capability-map engine. Prints the JSON array
#              of documents to stdout and nothing else; exits 0 on a run, 2 on a
#              map that fails to load, 1 on missing configuration.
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


import argparse
import json
import sys
from pathlib import Path

from .model import MapError, load_map
from .runner import run
from .sources import ConfigurationError, sources_from_env


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m shadow_utils.capmap",
        description="Derive capability status from one or more map files and print JSON.",
    )
    parser.add_argument("maps", nargs="+", type=Path, metavar="MAP.toml")
    args = parser.parse_args(argv)
    try:
        for path in args.maps:
            load_map(path)
    except MapError as exc:
        print(f"capmap: {exc}", file=sys.stderr)
        return 2
    try:
        sources = sources_from_env()
    except ConfigurationError as exc:
        print(f"capmap: {exc}", file=sys.stderr)
        return 1
    documents = run(args.maps, sources)
    sys.stdout.write(json.dumps(documents, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
