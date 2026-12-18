#!/usr/bin/env python3
################################################################################
# File: runner.py
# Path: {PROJECT_ROOT}/python/shadow_utils/capmap/runner.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-18
# Description: Orders the capability-map run. Loads every map, gathers each
#              repository, ref batch, blob, URL and the Prometheus targets once
#              on capped threads under one deadline, evaluates every probe, and
#              builds one JSON-safe document per map.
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
from concurrent.futures import Future, ThreadPoolExecutor, wait
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from .model import MapFile, load_map
from .probes import DEADLINE_TEXT, Evidence, Reads, blob_paths, derive, evaluate, roll
from .sources import GRAPHQL_BATCH, RepoSnapshot, SourceError, Sources

RUN_DEADLINE_S = 60
MAX_CONCURRENCY = 8
UNPLACED_PENDING = "unplaced:"  # prefix of a Reads.pending name for an unfinished search


def _guard(call: Callable[[], object], what: str) -> object:
    """Run one read; anything it raises becomes a SourceError, so a source
    that breaks its contract still leaves the run an answer."""
    try:
        return call()
    except SourceError as exc:
        return exc
    except Exception as exc:  # noqa: BLE001 - a source must never take the run down
        return SourceError(f"{what}: {type(exc).__name__}")


def _wanted(maps: list[MapFile]) -> dict:
    refs: dict[str, None] = {}
    repos: dict[str, None] = {}
    urls: dict[str, None] = {}
    prom = False
    probes_by_repo: dict[str, list[dict]] = {}
    for m in maps:
        for capability in m.capabilities:
            for probe in capability.probes:
                kind = probe["kind"]
                if kind == "ticket":
                    refs[probe["ref"]] = None
                elif kind == "prom":
                    prom = True
                elif kind == "http":
                    urls[probe["url"]] = None
                else:
                    repos[probe["repo"]] = None
                    probes_by_repo.setdefault(probe["repo"], []).append(probe)
    return {"refs": list(refs), "repos": list(repos), "urls": list(urls), "prom": prom, "by_repo": probes_by_repo}


def _gather(maps: list[MapFile], sources: Sources, pool: ThreadPoolExecutor, deadline: float) -> Reads:
    want = _wanted(maps)

    def remaining() -> float:
        return max(0.0, deadline - time.monotonic())

    batches = [want["refs"][i : i + GRAPHQL_BATCH] for i in range(0, len(want["refs"]), GRAPHQL_BATCH)]
    ticket_jobs: list[tuple[list[str], Future]] = [
        (batch, pool.submit(_guard, lambda b=batch: sources.tickets.fetch(list(b)), "tickets")) for batch in batches
    ]
    repo_jobs = {repo: pool.submit(_guard, lambda r=repo: sources.repo.snapshot(r), repo) for repo in want["repos"]}
    url_jobs = {url: pool.submit(_guard, lambda u=url: sources.http.get(u), url) for url in want["urls"]}
    prom_job = pool.submit(_guard, sources.prom.targets, "prometheus") if want["prom"] else None

    unplaced_jobs: dict[str, Future] = {}
    if sources.unplaced is not None:
        source = sources.unplaced
        for key in dict.fromkeys(m.product.key for m in maps):
            unplaced_jobs[key] = pool.submit(_guard, lambda k=key: source.open_for(k), f"unplaced {key}")

    everything = [f for _, f in ticket_jobs] + list(repo_jobs.values()) + list(url_jobs.values())
    everything += list(unplaced_jobs.values())
    if prom_job:
        everything.append(prom_job)
    wait(everything, timeout=remaining())

    pending: set[str] = set()
    unplaced: dict[str, object] = {}
    for key, future in unplaced_jobs.items():
        if future.done():
            unplaced[key] = future.result()
        else:
            pending.add(UNPLACED_PENDING + key)
    tickets: dict[str, object] = {}
    for batch, future in ticket_jobs:
        if not future.done():
            pending.update(batch)
            continue
        answer = future.result()
        for ref in batch:
            if isinstance(answer, dict) and ref in answer:
                tickets[ref] = answer[ref]
            elif isinstance(answer, SourceError):
                tickets[ref] = answer
            else:
                tickets[ref] = SourceError(f"{ref}: not in the ticket source's answer")
    http: dict[str, object] = {}
    for url, future in url_jobs.items():
        if future.done():
            http[url] = future.result()
        else:
            pending.add(url)
    targets: object = []
    if prom_job:
        if prom_job.done():
            targets = prom_job.result()
        else:
            pending.add("prom")

    repos: dict[str, object] = {}
    blob_jobs: dict[tuple[str, str], Future] = {}
    for repo, future in repo_jobs.items():
        if not future.done():
            pending.add(repo)
            continue
        snapshot = future.result()
        repos[repo] = snapshot
        if isinstance(snapshot, RepoSnapshot):
            for path in sorted({p for probe in want["by_repo"][repo] for p in blob_paths(probe, snapshot)}):
                blob_jobs[(repo, path)] = pool.submit(_guard, lambda s=snapshot, p=path: s.read(p), f"{repo}:{path}")
    wait(list(blob_jobs.values()), timeout=remaining())

    for repo, snapshot in list(repos.items()):
        if isinstance(snapshot, RepoSnapshot):
            repos[repo] = _with_prefetched(snapshot, repo, blob_jobs)
    return Reads(tickets, repos, targets, http, frozenset(pending), unplaced)  # type: ignore[arg-type]


def _with_prefetched(snapshot: RepoSnapshot, repo: str, jobs: dict[tuple[str, str], Future]) -> RepoSnapshot:
    """A snapshot whose blobs are the ones already read, so evaluate does no I/O."""

    def reader(path: str) -> bytes:
        future = jobs.get((repo, path))
        if future is None:
            raise SourceError(f"{repo}:{path}: not read")
        if not future.done():
            raise SourceError(f"{repo}:{path}: {DEADLINE_TEXT}")
        answer = future.result()
        if isinstance(answer, SourceError):
            raise answer
        return answer  # type: ignore[return-value]

    return RepoSnapshot(snapshot.paths, reader)


def _evidence(e: Evidence) -> dict:
    item = {"outcome": e.outcome, "text": e.text}
    if e.ref is not None:
        item.update(ref=e.ref, goal=e.goal, milestone=e.milestone)
    return item


def _ref_order(ref: str) -> tuple[str, int]:
    repo, _, number = ref.rpartition("#")
    return repo.casefold(), int(number)


def _unplaced(m: MapFile, reads: Reads) -> dict | None:
    """The unplaced field: null when the feature is off, else the tickets or the error."""
    key = m.product.key
    if UNPLACED_PENDING + key in reads.pending:
        return {"tickets": None, "error": f"{key}: {DEADLINE_TEXT}"}
    if key not in reads.unplaced:
        return None
    answer = reads.unplaced[key]
    if isinstance(answer, SourceError):
        return {"tickets": None, "error": str(answer)}
    cited = {
        probe["ref"].casefold() for c in m.capabilities for probe in c.probes if probe["kind"] == "ticket"
    }
    left = [t for t in answer if t.ref.casefold() not in cited]
    left.sort(key=lambda t: _ref_order(t.ref))
    return {"tickets": [{"ref": t.ref, "title": t.title, "url": t.url} for t in left], "error": None}


def _document(m: MapFile, reads: Reads, keys: set[str], generated: str) -> dict:
    stage_order = {s: i for i, s in enumerate(m.product.stages)}
    ordered = sorted(m.capabilities, key=lambda c: stage_order[c.stage])
    entries = []
    for capability in ordered:
        evidence = [evaluate(probe, reads) for probe in capability.probes]
        entries.append((capability, derive(e.outcome for e in evidence), evidence))

    def rolled(items: Iterable[tuple]) -> str:
        items = list(items)
        required = [status for cap, status, _ in items if not cap.optional]
        return roll(required or [status for _, status, _ in items])

    components = [
        {
            "id": c.id,
            "name": c.name,
            "needs": list(c.needs),
            "status": rolled(item for item in entries if item[0].component == c.id),
        }
        for c in m.components
    ]
    return {
        "product": {
            "key": m.product.key,
            "name": m.product.name,
            "question": m.product.question,
            "stages": list(m.product.stages),
            "status": rolled(entries),
        },
        "generated": generated,
        "links": [{"to": link.to, "label": link.label, "unresolved": link.to not in keys} for link in m.links],
        "components": components,
        "capabilities": [
            {
                "stage": cap.stage,
                "component": cap.component,
                "name": cap.name,
                "optional": cap.optional,
                "ticket_only": cap.ticket_only,
                "status": status,
                "evidence": [_evidence(e) for e in evidence],
            }
            for cap, status, evidence in entries
        ],
        "unplaced": _unplaced(m, reads),
    }


def run(map_paths: Iterable[Path], sources: Sources, deadline_s: float = RUN_DEADLINE_S) -> list[dict]:
    """Run every map and return one JSON-safe document per map, in order."""
    deadline = time.monotonic() + deadline_s
    maps = [load_map(Path(p)) for p in map_paths]
    pool = ThreadPoolExecutor(max_workers=MAX_CONCURRENCY, thread_name_prefix="capmap")
    try:
        reads = _gather(maps, sources, pool, deadline)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    generated = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    keys = {m.product.key for m in maps}
    return [_document(m, reads, keys, generated) for m in maps]
