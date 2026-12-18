#!/usr/bin/env python3
################################################################################
# File: probes.py
# Path: {PROJECT_ROOT}/python/shadow_utils/capmap/probes.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-18
# Description: Probe evaluation and the derivation rule of the capability-map
#              engine. evaluate turns one probe and what the runner read into an
#              outcome and one evidence item; derive and roll turn outcomes into
#              statuses, never counting an unknown as a pass.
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
from dataclasses import dataclass, field
from typing import Iterable

from .sources import CertError, RepoSnapshot, SourceError, Target, Ticket, UnplacedTicket

DEADLINE_TEXT = "deadline reached"
_STACK_CONF = re.compile(r"^stacks/([^/]+)/stack\.conf$")


@dataclass(frozen=True)
class Evidence:
    outcome: str
    text: str
    ref: str | None = None
    goal: str | None = None
    milestone: str | None = None


@dataclass(frozen=True)
class Reads:
    """What the runner gathered, keyed as the probes ask for it."""

    tickets: dict[str, "Ticket | SourceError"] = field(default_factory=dict)
    repos: dict[str, "RepoSnapshot | SourceError"] = field(default_factory=dict)
    targets: "list[Target] | SourceError" = field(default_factory=list)
    http: dict[str, "int | SourceError"] = field(default_factory=dict)
    pending: frozenset[str] = frozenset()
    # Product key to its open tickets marked for it; absent when the feature is off.
    unplaced: dict[str, "list[UnplacedTicket] | SourceError"] = field(default_factory=dict)


def stack_confs(snapshot: RepoSnapshot) -> dict[str, str]:
    """Folder name to stack.conf path, for every stacks/<name>/stack.conf blob."""
    found = {}
    for path in snapshot.paths:
        match = _STACK_CONF.match(path)
        if match:
            found[match.group(1)] = path
    return found


def blob_paths(probe: dict, snapshot: RepoSnapshot) -> list[str]:
    """The blobs evaluate will read from a snapshot for this probe."""
    kind = probe["kind"]
    if kind == "grep":
        return [probe["path"]] if probe["path"] in snapshot.paths else []
    if kind == "stacks":
        return sorted(stack_confs(snapshot).values())
    return []


def _parse_conf(text: str) -> dict[str, str]:
    values = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key, value = key.strip(), value.strip()
        if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
            value = value[1:-1]
        values[key] = value
    return values


def _unknown(text: str, ref: str | None = None) -> Evidence:
    return Evidence("unknown", text, ref)


def _repo_read(probe: dict, reads: Reads) -> "RepoSnapshot | Evidence":
    repo = probe["repo"]
    if repo in reads.pending:
        return _unknown(f"{repo}: {DEADLINE_TEXT}")
    snapshot = reads.repos.get(repo)
    if snapshot is None:
        return _unknown(f"{repo}: not read")
    if isinstance(snapshot, SourceError):
        return _unknown(str(snapshot))
    return snapshot


def _ticket(probe: dict, reads: Reads) -> Evidence:
    ref = probe["ref"]
    if ref in reads.pending:
        return _unknown(f"{ref}: {DEADLINE_TEXT}", ref)
    ticket = reads.tickets.get(ref)
    if ticket is None:
        return _unknown(f"{ref}: not read", ref)
    if isinstance(ticket, SourceError):
        return _unknown(str(ticket), ref)

    def made(outcome: str, text: str) -> Evidence:
        return Evidence(outcome, text, ref, ticket.goal, ticket.milestone)

    if ticket.state == "CLOSED":
        if ticket.state_reason == "COMPLETED":
            return made("pass", f"{ref} closed as completed")
        if ticket.state_reason == "NOT_PLANNED":
            return made("fail", f"{ref} dropped: closed as not planned")
        return made("unknown", f"{ref} closed with reason {ticket.state_reason or 'none'}")
    if not ticket.on_board:
        return made("fail", f"{ref} open, not on the board")
    if ticket.status == "In Progress":
        return made("part", f"{ref} open, Status In Progress")
    return made("fail", f"{ref} open, Status {ticket.status or 'not set'}")


def _file(probe: dict, reads: Reads) -> Evidence:
    snapshot = _repo_read(probe, reads)
    if isinstance(snapshot, Evidence):
        return snapshot
    where = f"{probe['repo']}:{probe['path']}"
    if probe["path"] in snapshot.paths:
        return Evidence("pass", f"{where} present")
    return Evidence("fail", f"{where} absent")


def _grep(probe: dict, reads: Reads) -> Evidence:
    snapshot = _repo_read(probe, reads)
    if isinstance(snapshot, Evidence):
        return snapshot
    path = probe["path"]
    if path not in snapshot.paths:
        return Evidence("fail", f"{probe['repo']}:{path} missing")
    try:
        data = snapshot.read(path)
    except SourceError as exc:
        return _unknown(str(exc))
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return Evidence("fail", f"{path} is not UTF-8 text")
    pattern = re.compile(probe["pattern"])
    for number, line in enumerate(text.splitlines(), 1):
        if pattern.search(line):
            return Evidence("pass", f"{path}:{number}")
    return Evidence("fail", f"no line of {path} matches {probe['pattern']!r}")


def _holds(table: dict[str, str], stack: dict[str, str]) -> bool:
    return all(key in stack and stack[key] == value for key, value in table.items())


def _stacks(probe: dict, reads: Reads) -> Evidence:
    snapshot = _repo_read(probe, reads)
    if isinstance(snapshot, Evidence):
        return snapshot
    repo = probe["repo"]
    confs = stack_confs(snapshot)
    if not confs:
        return Evidence("fail", f"{repo} has no stacks/*/stack.conf")
    stacks: dict[str, dict[str, str]] = {}
    for name in sorted(confs):
        try:
            text = snapshot.read(confs[name]).decode("utf-8")
        except SourceError as exc:
            return _unknown(f"{confs[name]}: cannot be read ({exc})")
        except UnicodeDecodeError:
            return _unknown(f"{confs[name]}: cannot be read (not UTF-8 text)")
        stacks[name] = {**_parse_conf(text), "NAME": name}
    selector = probe.get("of")
    selected = {n: s for n, s in stacks.items() if selector is None or _holds(selector, s)}
    if not selected:
        return Evidence("fail", f"`of` selects no stack in {repo}")
    failing = sorted(n for n, s in selected.items() if not _holds(probe["where"], s))
    if not failing:
        return Evidence("pass", f"all {len(selected)} selected stacks hold")
    names = ", ".join(failing)
    if len(failing) == len(selected):
        return Evidence("fail", f"none of {len(selected)} selected stacks hold: {names}")
    held = len(selected) - len(failing)
    return Evidence("part", f"{held} of {len(selected)} selected stacks hold; not holding: {names}")


def _prom(probe: dict, reads: Reads) -> Evidence:
    job = probe["job"]
    if "prom" in reads.pending:
        return _unknown(f"prometheus: {DEADLINE_TEXT}")
    if isinstance(reads.targets, SourceError):
        return _unknown(str(reads.targets))
    mine = [t for t in reads.targets if t.job == job]
    if not mine:
        return Evidence("fail", f"no target with job {job}")
    listing = ", ".join(f"{t.instance} {t.health}" for t in mine)
    up = sum(1 for t in mine if t.health == "up")
    if up == len(mine):
        return Evidence("pass", f"job {job}: {listing}")
    if up:
        return Evidence("part", f"job {job}: {listing}")
    return Evidence("fail", f"job {job}: {listing}")


def _http(probe: dict, reads: Reads) -> Evidence:
    url = probe["url"]
    if url in reads.pending:
        return _unknown(f"{url}: {DEADLINE_TEXT}")
    answer = reads.http.get(url)
    if answer is None:
        return _unknown(f"{url}: not read")
    if isinstance(answer, CertError):
        return Evidence("fail", f"{url}: certificate not trusted")
    if isinstance(answer, SourceError):
        return _unknown(str(answer))
    if answer < 500:
        return Evidence("pass", f"{url} answered {answer}")
    return Evidence("fail", f"{url} answered {answer}")


_KINDS = {
    "ticket": _ticket,
    "file": _file,
    "grep": _grep,
    "stacks": _stacks,
    "prom": _prom,
    "http": _http,
}


def evaluate(probe: dict, reads: Reads) -> Evidence:
    """One probe's outcome and evidence, from what was read."""
    kind = probe.get("kind")
    if kind not in _KINDS:
        raise ValueError(f"unknown probe kind {kind!r}")
    return _KINDS[kind](probe, reads)


_STATUS_OUTCOME = {"done": "pass", "missing": "fail", "partial": "part", "unknown": "unknown"}


def derive(outcomes: Iterable[str]) -> str:
    """A capability's status from its probes' outcomes.

    The status every way of resolving the unknowns agrees on, else unknown."""
    seen = set(outcomes)
    if not seen:
        return "unknown"
    if "unknown" not in seen:
        if seen == {"pass"}:
            return "done"
        if seen == {"fail"}:
            return "missing"
        return "partial"
    if "part" in seen or {"pass", "fail"} <= seen:
        return "partial"
    return "unknown"


def roll(statuses: Iterable[str]) -> str:
    """A component's or product's status from its capabilities' statuses."""
    return derive(_STATUS_OUTCOME[s] for s in statuses)
