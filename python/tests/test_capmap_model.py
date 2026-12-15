#!/usr/bin/env python3
################################################################################
# File: test_capmap_model.py
# Path: {PROJECT_ROOT}/python/tests/test_capmap_model.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-14
# Description: Tests for the capability-map file model and the capmap CLI. Covers
#              map validation (allowed keys, types, references, the component
#              graph, every malformed map in the spec) and the CLI's exit codes
#              and stdout, against a loopback Prometheus stand-in.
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
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

PYDIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PYDIR))

from shadow_utils.capmap import MapError  # noqa: E402
from shadow_utils.capmap.model import load_map  # noqa: E402

VALID = """\
[product]
key = "demo"
name = "Demo"
question = "Does it work?"
stages = ["Build", "Run"]

[[component]]
id = "core"
name = "Core"
needs = []

[[component]]
id = "edge"
name = "Edge"
needs = ["core"]

[[capability]]
stage = "Build"
component = "core"
name = "Core builds"
probes = [{ kind = "file", repo = "o/r", path = "a" }]

[[capability]]
stage = "Run"
component = "edge"
name = "Edge runs"
optional = true
ticket_only = "nothing else can see it"
probes = [{ kind = "ticket", ref = "o/r#1" }]

[[link]]
to = "other"
label = "relies on"
"""

PROM_ONLY = """\
[product]
key = "demo"
name = "Demo"
question = "Is it up?"
stages = ["Run"]

[[component]]
id = "svc"
name = "Service"
needs = []

[[capability]]
stage = "Run"
component = "svc"
name = "Service up"
probes = [{ kind = "prom", job = "svc" }]
"""


def cap(extra_probe, name="Extra cap"):
    return (
        "\n[[capability]]\n"
        'stage = "Build"\ncomponent = "core"\n'
        f'name = "{name}"\n'
        f"probes = [{extra_probe}]\n"
    )


class MapFiles(unittest.TestCase):
    def setUp(self):
        self._dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._dir.cleanup)
        self.dir = Path(self._dir.name)

    def write(self, text, name="map.toml"):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path


class LoadMapValid(MapFiles):
    def test_valid_map_loads_with_every_field(self):
        m = load_map(self.write(VALID))
        self.assertEqual(m.product.key, "demo")
        self.assertEqual(m.product.name, "Demo")
        self.assertEqual(m.product.question, "Does it work?")
        self.assertEqual(m.product.stages, ["Build", "Run"])
        self.assertEqual([c.id for c in m.components], ["core", "edge"])
        self.assertEqual(m.components[1].needs, ["core"])
        first, second = m.capabilities
        self.assertFalse(first.optional)
        self.assertIsNone(first.ticket_only)
        self.assertTrue(second.optional)
        self.assertEqual(second.ticket_only, "nothing else can see it")
        self.assertEqual(first.probes, [{"kind": "file", "repo": "o/r", "path": "a"}])
        self.assertEqual((m.links[0].to, m.links[0].label), ("other", "relies on"))

    def test_links_are_optional(self):
        text = VALID.split("[[link]]")[0]
        self.assertEqual(load_map(self.write(text)).links, [])

    def test_every_probe_kind_loads(self):
        text = VALID
        text += cap('{ kind = "grep", repo = "o/r", path = "p", pattern = "a.+b" }', "g")
        text += cap('{ kind = "stacks", repo = "o/r", where = { A = "1" }, of = { B = "2" } }', "s")
        text += cap('{ kind = "stacks", repo = "o/r", where = { A = "1" } }', "s2")
        text += cap('{ kind = "prom", job = "j" }', "p")
        text += cap('{ kind = "http", url = "https://x.example/" }', "h")
        self.assertEqual(len(load_map(self.write(text)).capabilities), 7)

    def test_missing_file_is_a_map_error(self):
        with self.assertRaises(MapError) as cm:
            load_map(self.dir / "absent.toml")
        self.assertIn("absent.toml", str(cm.exception))

    def test_invalid_toml_is_a_map_error(self):
        with self.assertRaises(MapError):
            load_map(self.write("[product\nkey = "))


class LoadMapMalformed(MapFiles):
    def check(self, text, *expected):
        with self.assertRaises(MapError) as cm:
            load_map(self.write(text))
        for piece in expected:
            self.assertIn(piece, str(cm.exception))

    def test_product_problems(self):
        q = 'question = "Does it work?"'
        cases = {
            "extra key": (VALID.replace(q, q + "\nextra = 1"), "product", "extra"),
            "missing key": (VALID.replace(q, ""), "product", "question"),
            "stages not list": (VALID.replace('["Build", "Run"]', '"Build"'), "product", "stages"),
            "stages empty": (VALID.replace('["Build", "Run"]', "[]"), "product", "stages"),
            "stage repeated": (VALID.replace('["Build", "Run"]', '["Build", "Build"]'), "stages", "Build"),
            "name not string": (VALID.replace('name = "Demo"', "name = 3"), "product", "name"),
        }
        for label, (text, *expected) in cases.items():
            with self.subTest(label):
                self.check(text, *expected)

    def test_missing_tables(self):
        self.check(VALID.split("[[component]]")[0], "component")
        no_caps = VALID.split("[[capability]]")[0]
        self.check(no_caps, "capabilit")
        self.check("[[component]]" + VALID.split("[[component]]", 1)[1], "product")

    def test_top_level_unknown_table(self):
        self.check(VALID + "\n[extra]\nx = 1\n", "extra")

    def test_component_problems(self):
        cases = {
            "undeclared need": (VALID.replace('needs = ["core"]', 'needs = ["ghost"]'), "edge", "ghost"),
            "self cycle": (VALID.replace("needs = []", 'needs = ["core"]'), "core", "cycle"),
            "two cycle": (VALID.replace("needs = []", 'needs = ["edge"]'), "cycle"),
            "duplicate id": (VALID + '\n[[component]]\nid = "core"\nname = "Again"\nneeds = []\n', "core", "duplicate"),
            "no capability": (VALID + '\n[[component]]\nid = "lonely"\nname = "Lonely"\nneeds = []\n', "lonely"),
            "extra key": (VALID.replace('name = "Core"', 'name = "Core"\nhost = "x"'), "core", "host"),
            "needs not list": (VALID.replace('needs = ["core"]', 'needs = "core"'), "edge", "needs"),
            "needs missing": (VALID.replace('needs = ["core"]\n', ""), "edge", "needs"),
        }
        for label, (text, *expected) in cases.items():
            with self.subTest(label):
                self.check(text, *expected)

    def test_capability_problems(self):
        cases = {
            "stage not in stages": (VALID.replace('stage = "Build"', 'stage = "Nope"'), "Core builds", "stage", "Nope"),
            "component undeclared": (VALID.replace('component = "core"', 'component = "ghost"'), "Core builds", "component", "ghost"),
            "empty probes": (VALID.replace('probes = [{ kind = "file", repo = "o/r", path = "a" }]', "probes = []"), "Core builds", "probes"),
            "probes missing": (VALID.replace('probes = [{ kind = "file", repo = "o/r", path = "a" }]\n', ""), "Core builds", "probes"),
            "extra key": (VALID.replace('name = "Core builds"', 'name = "Core builds"\nowner = "x"'), "Core builds", "owner"),
            "optional not bool": (VALID.replace("optional = true", 'optional = "yes"'), "Edge runs", "optional"),
            "ticket_only empty": (VALID.replace('ticket_only = "nothing else can see it"', 'ticket_only = ""'), "Edge runs", "ticket_only"),
            "ticket_only not string": (VALID.replace('ticket_only = "nothing else can see it"', "ticket_only = 3"), "Edge runs", "ticket_only"),
            "probe not table": (VALID.replace('probes = [{ kind = "file", repo = "o/r", path = "a" }]', 'probes = ["file"]'), "Core builds", "probes"),
        }
        for label, (text, *expected) in cases.items():
            with self.subTest(label):
                self.check(text, *expected)

    def test_capabilities_with_only_missing_stage_key(self):
        self.check(VALID.replace('stage = "Build"\n', ""), "Core builds", "stage")

    def test_probe_problems(self):
        cases = {
            "unknown kind": ('{ kind = "bogus" }', "Extra cap", "bogus"),
            "missing kind": ('{ repo = "o/r", path = "a" }', "Extra cap", "kind"),
            "kind not string": ("{ kind = 3 }", "Extra cap", "kind"),
            "file extra key": ('{ kind = "file", repo = "o/r", path = "a", ref = "x" }', "Extra cap", "ref"),
            "file missing path": ('{ kind = "file", repo = "o/r" }', "Extra cap", "path"),
            "repo shape": ('{ kind = "file", repo = "justname", path = "a" }', "Extra cap", "repo"),
            "repo three parts": ('{ kind = "file", repo = "a/b/c", path = "a" }', "Extra cap", "repo"),
            "ticket ref shape": ('{ kind = "ticket", ref = "o/r/1" }', "Extra cap", "ref"),
            "ticket ref no number": ('{ kind = "ticket", ref = "o/r#" }', "Extra cap", "ref"),
            "ticket ref zero": ('{ kind = "ticket", ref = "o/r#0" }', "Extra cap", "ref"),
            "ticket ref injection": ('{ kind = "ticket", ref = "o\\"/r#1" }', "Extra cap", "ref"),
            "ticket extra key": ('{ kind = "ticket", ref = "o/r#1", repo = "o/r" }', "Extra cap", "repo"),
            "grep dropped expect": ('{ kind = "grep", repo = "o/r", path = "p", pattern = "x", expect = "y" }', "Extra cap", "expect"),
            "grep bad regex": ('{ kind = "grep", repo = "o/r", path = "p", pattern = "(" }', "Extra cap", "pattern"),
            "grep missing pattern": ('{ kind = "grep", repo = "o/r", path = "p" }', "Extra cap", "pattern"),
            "prom dropped instance": ('{ kind = "prom", job = "j", instance = "i" }', "Extra cap", "instance"),
            "prom missing job": ('{ kind = "prom" }', "Extra cap", "job"),
            "http dropped verify_tls": ('{ kind = "http", url = "https://x/", verify_tls = false }', "Extra cap", "verify_tls"),
            "http plain url": ('{ kind = "http", url = "http://x/" }', "Extra cap", "url"),
            "stacks dropped root": ('{ kind = "stacks", repo = "o/r", where = { A = "1" }, root = "s" }', "Extra cap", "root"),
            "stacks missing where": ('{ kind = "stacks", repo = "o/r" }', "Extra cap", "where"),
            "stacks where not table": ('{ kind = "stacks", repo = "o/r", where = "A=1" }', "Extra cap", "where"),
            "stacks where value type": ('{ kind = "stacks", repo = "o/r", where = { A = 1 } }', "Extra cap", "where"),
            "stacks of value type": ('{ kind = "stacks", repo = "o/r", where = { A = "1" }, of = { B = true } }', "Extra cap", "of"),
        }
        for label, (probe, *expected) in cases.items():
            with self.subTest(label):
                self.check(VALID + cap(probe), *expected)

    def test_link_problems(self):
        cases = {
            "missing label": (VALID.replace('label = "relies on"\n', ""), "link", "label"),
            "extra key": (VALID.replace('label = "relies on"', 'label = "x"\nnote = "n"'), "link", "note"),
            "to not string": (VALID.replace('to = "other"', "to = 1"), "link", "to"),
        }
        for label, (text, *expected) in cases.items():
            with self.subTest(label):
                self.check(text, *expected)


class Standin:
    """A loopback Prometheus that answers /api/v1/targets with one up target."""

    def __init__(self):
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                outer.paths.append(self.path)
                body = json.dumps(
                    {
                        "status": "success",
                        "data": {
                            "activeTargets": [
                                {"labels": {"job": "svc", "instance": "a:1"}, "health": "up"}
                            ]
                        },
                    }
                ).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        self.paths = []
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)


class Cli(MapFiles):
    def setUp(self):
        super().setUp()
        self.prom = Standin()
        self.addCleanup(self.prom.close)

    def run_cli(self, *maps, env=None):
        base = {k: v for k, v in os.environ.items() if not k.startswith("CAPMAP_")}
        base["PYTHONPATH"] = str(PYDIR)
        base.update(env or {})
        return subprocess.run(
            [sys.executable, "-B", "-m", "shadow_utils.capmap", *map(str, maps)],
            capture_output=True,
            text=True,
            env=base,
            timeout=60,
        )

    def full_env(self, **over):
        env = {
            "CAPMAP_GITHUB_TOKEN": "dummy-never-sent",
            "CAPMAP_BOARD_OWNER": "someone",
            "CAPMAP_BOARD_NUMBER": "1",
            "CAPMAP_PROM_URL": self.prom.url,
        }
        env.update(over)
        return env

    def test_run_prints_only_a_json_array(self):
        result = self.run_cli(self.write(PROM_ONLY), env=self.full_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        docs = json.loads(result.stdout)
        self.assertIsInstance(docs, list)
        self.assertEqual(len(docs), 1)
        self.assertEqual(docs[0]["product"]["key"], "demo")
        self.assertEqual(docs[0]["product"]["status"], "done")
        self.assertTrue(result.stdout.lstrip().startswith("["))
        self.assertEqual(result.stderr, "")
        self.assertEqual(self.prom.paths, ["/api/v1/targets?state=active"])

    def test_two_maps_give_two_documents_in_order(self):
        first = self.write(PROM_ONLY, "a.toml")
        second = self.write(PROM_ONLY.replace('key = "demo"', 'key = "second"'), "b.toml")
        result = self.run_cli(second, first, env=self.full_env())
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual([d["product"]["key"] for d in json.loads(result.stdout)], ["second", "demo"])

    def test_bad_map_exits_2_with_empty_stdout(self):
        result = self.run_cli(self.write("[product]\n"), env=self.full_env())
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")
        self.assertIn("product", result.stderr)

    def test_missing_configuration_exits_1_with_empty_stdout(self):
        result = self.run_cli(self.write(PROM_ONLY), env={})
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")
        self.assertIn("CAPMAP_", result.stderr)

    def test_bad_map_with_bad_configuration_exits_2(self):
        result = self.run_cli(self.write("[product]\n"), env={})
        self.assertEqual(result.returncode, 2)
        self.assertEqual(result.stdout, "")

    def test_empty_variable_exits_1(self):
        result = self.run_cli(self.write(PROM_ONLY), env=self.full_env(CAPMAP_GITHUB_TOKEN=""))
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, "")


if __name__ == "__main__":
    unittest.main()
