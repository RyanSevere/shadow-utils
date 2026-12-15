#!/usr/bin/env python3
################################################################################
# File: test_capmap_runner.py
# Path: {PROJECT_ROOT}/python/tests/test_capmap_runner.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-14
# Description: Tests for the capability-map runner against fake sources. Covers
#              the output document, the read-once rule, the batch size, the
#              thread cap and the run deadline.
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
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shadow_utils.capmap import SourceError, run  # noqa: E402
from shadow_utils.capmap import runner  # noqa: E402
from shadow_utils.capmap.sources import RepoSnapshot, Sources, Target, Ticket  # noqa: E402

HEADER = """\
[product]
key = "{key}"
name = "{key} product"
question = "Is {key} ready?"
stages = ["Build", "Run"]

[[component]]
id = "core"
name = "Core"
needs = []

[[component]]
id = "edge"
name = "Edge"
needs = ["core"]
"""


def cap(stage, component, name, probes, extra=""):
    return (
        "\n[[capability]]\n"
        f'stage = "{stage}"\ncomponent = "{component}"\nname = "{name}"\n{extra}'
        f"probes = [{probes}]\n"
    )


def ticket_probe(n, repo="o/r"):
    return f'{{ kind = "ticket", ref = "{repo}#{n}" }}'


class FakeTickets:
    def __init__(self, tickets=None, gate=None, raises=None):
        self.tickets = tickets or {}
        self.calls = []
        self.gate = gate
        self.raises = raises
        self._lock = threading.Lock()

    def fetch(self, refs):
        with self._lock:
            self.calls.append(list(refs))
        if self.raises:
            raise self.raises
        if self.gate:
            self.gate.wait(30)
        return {r: self.tickets.get(r, SourceError(f"{r}: not in fake")) for r in refs}


class FakeRepo:
    def __init__(self, files=None, gate=None, delay=0.0):
        self.files = files or {}
        self.snapshots = []
        self.reads = []
        self.gate = gate
        self.delay = delay
        self.active = 0
        self.peak = 0
        self._lock = threading.Lock()

    def snapshot(self, repo):
        with self._lock:
            self.snapshots.append(repo)
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            if self.delay:
                time.sleep(self.delay)
            files = self.files.get(repo)
            if files is None:
                raise SourceError(f"{repo}: no such repository")

            def reader(path):
                with self._lock:
                    self.reads.append((repo, path))
                if self.gate:
                    self.gate.wait(30)
                return files[path].encode()

            return RepoSnapshot(frozenset(files), reader)
        finally:
            with self._lock:
                self.active -= 1


class FakeProm:
    def __init__(self, targets):
        self.targets_ = targets
        self.calls = 0

    def targets(self):
        self.calls += 1
        if isinstance(self.targets_, Exception):
            raise self.targets_
        return self.targets_


class FakeHttp:
    def __init__(self, codes=None):
        self.codes = codes or {}
        self.calls = []

    def get(self, url):
        self.calls.append(url)
        value = self.codes.get(url, SourceError(f"{url}: no answer"))
        if isinstance(value, Exception):
            raise value
        return value


def sources(tickets=None, repo=None, prom=None, http=None):
    return Sources(
        tickets=tickets or FakeTickets(),
        repo=repo or FakeRepo(),
        prom=prom or FakeProm([]),
        http=http or FakeHttp(),
    )


class RunnerCase(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.dir = Path(self._dir.name)
        self.gates = []
        self.addCleanup(lambda: [g.set() for g in self.gates])

    def gate(self):
        g = threading.Event()
        self.gates.append(g)
        return g

    def write(self, text, name="map.toml"):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path


class Document(RunnerCase):
    def build(self):
        text = HEADER.format(key="demo")
        text += cap("Run", "edge", "Edge answers", '{ kind = "http", url = "https://e.example/" }')
        text += cap("Build", "core", "Core merged", ticket_probe(1))
        text += cap("Build", "core", "Core built", '{ kind = "file", repo = "o/r", path = "a.txt" }')
        text += cap(
            "Run", "edge", "Optional tweak", ticket_probe(2), 'optional = true\nticket_only = "no other signal"\n'
        )
        text += '\n[[link]]\nto = "other"\nlabel = "needs other"\n'
        text += '\n[[link]]\nto = "second"\nlabel = "needs second"\n'
        return self.write(text)

    def fakes(self):
        return sources(
            tickets=FakeTickets(
                {
                    "o/r#1": Ticket("CLOSED", "COMPLETED", True, "Done", "Goal A", "M1"),
                    "o/r#2": Ticket("OPEN", None, True, "Backlog", None, None),
                }
            ),
            repo=FakeRepo({"o/r": {"a.txt": "x"}}),
            http=FakeHttp({"https://e.example/": 200}),
        )

    def test_document_shape(self):
        path = self.build()
        other = self.write(HEADER.format(key="second") + cap("Build", "core", "c", ticket_probe(1)) + cap("Run", "edge", "e", ticket_probe(1)), "b.toml")
        docs = run([path, other], self.fakes())
        self.assertEqual([d["product"]["key"] for d in docs], ["demo", "second"])
        json.dumps(docs)
        doc = docs[0]
        self.assertEqual(
            doc["product"],
            {
                "key": "demo",
                "name": "demo product",
                "question": "Is demo ready?",
                "stages": ["Build", "Run"],
                "status": "done",
            },
        )
        self.assertRegex(doc["generated"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(Z|\+00:00)$")
        self.assertEqual(
            [(c["id"], c["name"], c["needs"]) for c in doc["components"]],
            [("core", "Core", []), ("edge", "Edge", ["core"])],
        )

    def test_capabilities_follow_stage_order_then_map_order(self):
        doc = run([self.build()], self.fakes())[0]
        self.assertEqual(
            [(c["stage"], c["name"]) for c in doc["capabilities"]],
            [
                ("Build", "Core merged"),
                ("Build", "Core built"),
                ("Run", "Edge answers"),
                ("Run", "Optional tweak"),
            ],
        )

    def test_capability_fields_and_ticket_evidence(self):
        caps = {c["name"]: c for c in run([self.build()], self.fakes())[0]["capabilities"]}
        merged = caps["Core merged"]
        self.assertEqual(
            set(merged), {"stage", "component", "name", "optional", "ticket_only", "status", "evidence"}
        )
        self.assertEqual((merged["optional"], merged["ticket_only"], merged["status"]), (False, None, "done"))
        self.assertEqual(merged["component"], "core")
        (ev,) = merged["evidence"]
        self.assertEqual(
            (ev["outcome"], ev["ref"], ev["goal"], ev["milestone"]), ("pass", "o/r#1", "Goal A", "M1")
        )
        self.assertIsInstance(ev["text"], str)
        built = caps["Core built"]["evidence"][0]
        self.assertEqual(set(built), {"outcome", "text"})
        tweak = caps["Optional tweak"]
        self.assertTrue(tweak["optional"])
        self.assertEqual(tweak["ticket_only"], "no other signal")
        self.assertEqual(tweak["status"], "missing")
        self.assertEqual(tweak["evidence"][0]["goal"], None)
        self.assertEqual(tweak["evidence"][0]["milestone"], None)

    def test_optional_capabilities_do_not_move_component_or_product_status(self):
        doc = run([self.build()], self.fakes())[0]
        status = {c["id"]: c["status"] for c in doc["components"]}
        self.assertEqual(status, {"core": "done", "edge": "done"})
        self.assertEqual(doc["product"]["status"], "done")

    def test_only_optional_capabilities_roll_all_of_them(self):
        text = HEADER.format(key="o") + cap("Build", "core", "a", ticket_probe(2), "optional = true\n")
        text += cap("Run", "edge", "b", ticket_probe(1), "optional = true\n")
        doc = run([self.write(text)], self.fakes())[0]
        status = {c["id"]: c["status"] for c in doc["components"]}
        self.assertEqual(status, {"core": "missing", "edge": "done"})
        self.assertEqual(doc["product"]["status"], "partial")

    def test_unknown_capability_makes_component_and_product_unknown_not_done(self):
        fakes = self.fakes()
        fakes.tickets.tickets["o/r#1"] = SourceError("o/r#1: HTTP 502")
        doc = run([self.build()], fakes)[0]
        self.assertEqual(doc["product"]["status"], "unknown")
        self.assertEqual(doc["components"][0]["status"], "unknown")
        merged = doc["capabilities"][0]
        self.assertEqual(merged["status"], "unknown")
        self.assertIn("HTTP 502", merged["evidence"][0]["text"])

    def test_links_are_kept_and_unresolved_when_not_in_the_run(self):
        path = self.build()
        other = self.write(HEADER.format(key="second") + cap("Build", "core", "c", ticket_probe(1)) + cap("Run", "edge", "e", ticket_probe(1)), "b.toml")
        docs = run([path, other], self.fakes())
        self.assertEqual(
            docs[0]["links"],
            [
                {"to": "other", "label": "needs other", "unresolved": True},
                {"to": "second", "label": "needs second", "unresolved": False},
            ],
        )
        alone = run([path], self.fakes())[0]
        self.assertEqual([x["unresolved"] for x in alone["links"]], [True, True])

    def test_documents_keep_the_order_of_the_paths(self):
        a = self.write(HEADER.format(key="a") + cap("Build", "core", "c", ticket_probe(1)) + cap("Run", "edge", "e", ticket_probe(1)), "a.toml")
        b = self.write(HEADER.format(key="b") + cap("Build", "core", "c", ticket_probe(1)) + cap("Run", "edge", "e", ticket_probe(1)), "b.toml")
        self.assertEqual([d["product"]["key"] for d in run([b, a], self.fakes())], ["b", "a"])
        self.assertEqual([d["product"]["key"] for d in run([a, b], self.fakes())], ["a", "b"])

    def test_a_bad_map_raises_map_error(self):
        from shadow_utils.capmap import MapError

        with self.assertRaises(MapError):
            run([self.write("[product]\n")], self.fakes())

    def test_a_source_that_raises_makes_its_probes_unknown_and_the_run_returns(self):
        fakes = self.fakes()
        fakes.tickets.raises = RuntimeError("boom")
        doc = run([self.build()], fakes)[0]
        self.assertEqual(doc["capabilities"][0]["status"], "unknown")
        self.assertEqual(doc["capabilities"][1]["status"], "done")

    def test_failed_repository_read_makes_its_probes_unknown(self):
        fakes = self.fakes()
        fakes.repo.files = {}
        doc = run([self.build()], fakes)[0]
        built = next(c for c in doc["capabilities"] if c["name"] == "Core built")
        self.assertEqual(built["status"], "unknown")
        self.assertIn("no such repository", built["evidence"][0]["text"])


class ReadOnce(RunnerCase):
    def test_each_ref_repo_prom_and_url_is_read_once_across_probes_and_maps(self):
        def many(key):
            text = HEADER.format(key=key)
            text += cap("Build", "core", "t1", ticket_probe(1))
            text += cap("Build", "core", "t1 again", ticket_probe(1))
            text += cap("Build", "core", "f", '{ kind = "file", repo = "o/r", path = "a.txt" }')
            text += cap("Build", "core", "g", '{ kind = "grep", repo = "o/r", path = "a.txt", pattern = "x" }')
            text += cap("Run", "edge", "g2", '{ kind = "grep", repo = "o/r", path = "a.txt", pattern = "y" }')
            text += cap("Run", "edge", "p1", '{ kind = "prom", job = "j" }')
            text += cap("Run", "edge", "p2", '{ kind = "prom", job = "k" }')
            text += cap("Run", "edge", "h1", '{ kind = "http", url = "https://e.example/" }')
            text += cap("Run", "edge", "h2", '{ kind = "http", url = "https://e.example/" }')
            return text

        fakes = sources(
            tickets=FakeTickets({"o/r#1": Ticket("CLOSED", "COMPLETED", True, None, None, None)}),
            repo=FakeRepo({"o/r": {"a.txt": "xy"}}),
            prom=FakeProm([Target("j", "a", "up")]),
            http=FakeHttp({"https://e.example/": 200}),
        )
        run([self.write(many("a"), "a.toml"), self.write(many("b"), "b.toml")], fakes)
        self.assertEqual(fakes.tickets.calls, [["o/r#1"]])
        self.assertEqual(fakes.repo.snapshots, ["o/r"])
        self.assertEqual(fakes.repo.reads, [("o/r", "a.txt")])
        self.assertEqual(fakes.prom.calls, 1)
        self.assertEqual(fakes.http.calls, ["https://e.example/"])

    def test_nothing_is_read_that_no_probe_needs(self):
        text = HEADER.format(key="a") + cap("Build", "core", "p", '{ kind = "prom", job = "j" }')
        text += cap("Run", "edge", "p2", '{ kind = "prom", job = "j" }')
        fakes = sources(prom=FakeProm([Target("j", "a", "up")]))
        run([self.write(text)], fakes)
        self.assertEqual(fakes.tickets.calls, [])
        self.assertEqual(fakes.repo.snapshots, [])
        self.assertEqual(fakes.http.calls, [])

    def test_fifteen_refs_are_one_batch_and_sixteen_are_two(self):
        def refs_map(count):
            text = HEADER.format(key="a")
            for n in range(1, count + 1):
                text += cap("Build" if n % 2 else "Run", "core" if n % 2 else "edge", f"c{n}", ticket_probe(n))
            return text

        for count, batches in ((15, 1), (16, 2), (30, 2), (31, 3)):
            with self.subTest(count):
                fakes = sources()
                run([self.write(refs_map(count), f"m{count}.toml")], fakes)
                sizes = sorted(len(c) for c in fakes.tickets.calls)
                self.assertEqual(len(fakes.tickets.calls), batches)
                self.assertTrue(all(s <= 15 for s in sizes))
                self.assertEqual(sum(sizes), count)

    def test_stacks_probes_read_each_stack_conf_once(self):
        files = {f"stacks/s{i}/stack.conf": "T=1\n" for i in range(3)}
        text = HEADER.format(key="a")
        text += cap("Build", "core", "s1", '{ kind = "stacks", repo = "o/r", where = { T = "1" } }')
        text += cap("Run", "edge", "s2", '{ kind = "stacks", repo = "o/r", where = { T = "2" } }')
        fakes = sources(repo=FakeRepo({"o/r": files}))
        doc = run([self.write(text)], fakes)[0]
        self.assertEqual(sorted(fakes.repo.reads), sorted(("o/r", p) for p in files))
        self.assertEqual([c["status"] for c in doc["capabilities"]], ["done", "missing"])


class Concurrency(RunnerCase):
    def test_reads_run_on_at_most_eight_threads(self):
        self.assertEqual(runner.MAX_CONCURRENCY, 8)
        repos = {f"o/r{i}": {"a.txt": "x"} for i in range(24)}
        text = HEADER.format(key="a")
        for i, name in enumerate(repos):
            stage, comp = ("Build", "core") if i % 2 else ("Run", "edge")
            text += cap(stage, comp, f"f{i}", f'{{ kind = "file", repo = "{name}", path = "a.txt" }}')
        fakes = sources(repo=FakeRepo(repos, delay=0.05))
        doc = run([self.write(text)], fakes)[0]
        self.assertEqual(len(fakes.repo.snapshots), 24)
        self.assertLessEqual(fakes.repo.peak, 8)
        self.assertGreater(fakes.repo.peak, 1)
        self.assertEqual(doc["product"]["status"], "done")


class Deadline(RunnerCase):
    def test_default_deadline_is_sixty_seconds(self):
        self.assertEqual(runner.RUN_DEADLINE_S, 60)

    def test_unfinished_ticket_read_is_unknown_and_finished_reads_keep_their_outcome(self):
        gate = self.gate()
        text = HEADER.format(key="a")
        text += cap("Build", "core", "slow", ticket_probe(1))
        text += cap("Build", "core", "fast", '{ kind = "file", repo = "o/r", path = "a.txt" }')
        text += cap("Run", "edge", "prom", '{ kind = "prom", job = "j" }')
        fakes = sources(
            tickets=FakeTickets(gate=gate),
            repo=FakeRepo({"o/r": {"a.txt": "x"}}),
            prom=FakeProm([Target("j", "a", "up")]),
        )
        started = time.monotonic()
        doc = run([self.write(text)], fakes, deadline_s=0.5)[0]
        elapsed = time.monotonic() - started
        self.assertLess(elapsed, 10)
        caps = {c["name"]: c for c in doc["capabilities"]}
        self.assertEqual(caps["slow"]["status"], "unknown")
        self.assertIn("deadline reached", caps["slow"]["evidence"][0]["text"])
        self.assertEqual(caps["slow"]["evidence"][0]["ref"], "o/r#1")
        self.assertEqual(caps["fast"]["status"], "done")
        self.assertEqual(caps["prom"]["status"], "done")
        self.assertEqual(doc["product"]["status"], "unknown")

    def test_unfinished_repository_and_blob_reads_are_unknown(self):
        gate = self.gate()
        text = HEADER.format(key="a")
        text += cap("Build", "core", "blob", '{ kind = "grep", repo = "o/r", path = "a.txt", pattern = "x" }')
        text += cap("Run", "edge", "tree", '{ kind = "file", repo = "o/r", path = "a.txt" }')
        fakes = sources(repo=FakeRepo({"o/r": {"a.txt": "x"}}, gate=gate))
        doc = run([self.write(text)], fakes, deadline_s=0.5)[0]
        caps = {c["name"]: c for c in doc["capabilities"]}
        self.assertEqual(caps["tree"]["status"], "done")
        self.assertEqual(caps["blob"]["status"], "unknown")
        self.assertIn("deadline reached", caps["blob"]["evidence"][0]["text"])

    def test_a_run_inside_its_deadline_is_not_cut_short(self):
        text = HEADER.format(key="a") + cap("Build", "core", "c", ticket_probe(1)) + cap("Run", "edge", "e", ticket_probe(1))
        fakes = sources(tickets=FakeTickets({"o/r#1": Ticket("CLOSED", "COMPLETED", True, None, None, None)}))
        doc = run([self.write(text)], fakes, deadline_s=30)[0]
        self.assertEqual(doc["product"]["status"], "done")

    def test_run_does_not_wait_for_a_stuck_source(self):
        gate = self.gate()
        text = HEADER.format(key="a") + cap("Build", "core", "c", ticket_probe(1)) + cap("Run", "edge", "e", ticket_probe(1))
        started = time.monotonic()
        run([self.write(text)], sources(tickets=FakeTickets(gate=gate)), deadline_s=0.3)
        self.assertLess(time.monotonic() - started, 5)


class Evidence(RunnerCase):
    def test_generated_is_utc_iso(self):
        text = HEADER.format(key="a") + cap("Build", "core", "c", ticket_probe(1)) + cap("Run", "edge", "e", ticket_probe(1))
        doc = run([self.write(text)], sources())[0]
        self.assertTrue(re.match(r"\d{4}-\d\d-\d\dT", doc["generated"]))
        self.assertTrue(doc["generated"].endswith(("Z", "+00:00")))


if __name__ == "__main__":
    unittest.main()
