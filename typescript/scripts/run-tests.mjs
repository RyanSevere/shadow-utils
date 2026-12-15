#!/usr/bin/env node
////////////////////////////////////////////////////////////////////////////////
// File: run-tests.mjs
// Path: {PROJECT_ROOT}/typescript/scripts/run-tests.mjs
// Created by: Ryan Severe
// Created: 2026-09-19
// Last Updated: 2026-09-19
// Description: Discovers test files and runs them under the Node test runner.
//              Exists because Node 20 does not recognise .ts files when given a
//              directory, and naming them explicitly means a new test file
//              silently never runs.
////////////////////////////////////////////////////////////////////////////////
// ===========================================================================
//
//
//            "~,
//                *m,
//                   *9m;
//                       *%pg
//                          "YRWu
//                              *9$&w
//                                  *R$&w
//   ;j]@@W;                   *w,      79&&w;
//   :|*%MT"                     7&&w,      ?78BWw
// . ,|*       -p     ~            *R$$$gw,     '*MU@m,
//            =W/?*%NMWgw             *T&$F ,@w;     "*4[%m,
//              7R$$$$$$$$g          yg$$Gg$@@Hh!j ,w     "*w|j=,
//       ..     ]K@ww[T$Fff            >*MB&&@@Hh ]hk{!!~^     "*v'
//          '|;, *M@@&&$P                 $$&@HHH\  ` ;w,,   ,~""
//            "|jj]]%@F"                  ]$@@H, ;*M%P)a$$C  c
//           . :|j[M"                     ]@@HHr TfR4&$NE*,/~<'
//             `!||j]@@@A`                ]@@Hh~ *TT"" "* ^ r  '~
//                *ojKM"                  l@Hh~  "*|"'   /        `
//                                        @HHkC ,;!"
//                                       ]HHhr/|!"'
//                                       #Hhr!||"
//                             ,@r       hkr!||'
//                                      [k{|!"
//                                     (r!!"        r
//                                     !!"        r
//                                      ";      /
//                                             '
//                                            '
// ===========================================================================


import { spawnSync } from "node:child_process";
import { readdirSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";

// fileURLToPath rather than hand-trimming .pathname: the latter leaves %20 in
// any path containing a space, which this one does.
const testsDir = fileURLToPath(new URL("../tests/", import.meta.url));

const files = readdirSync(testsDir)
  .filter((name) => name.endsWith(".test.ts"))
  .map((name) => join(testsDir, name));

// A runner that finds nothing and reports success is how a suite stops testing
// without anyone noticing. Refuse instead.
if (files.length === 0) {
  console.error("[ERROR] No *.test.ts files found in tests/. Refusing to report success.");
  process.exit(1);
}

console.log(`Running ${files.length} test file(s)`);
const result = spawnSync(
  process.execPath,
  ["--import", "tsx", "--test", ...files],
  { stdio: "inherit" },
);
process.exit(result.status ?? 1);
