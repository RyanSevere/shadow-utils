#!/usr/bin/env python3
################################################################################
# File: test_capmap_sources.py
# Path: {PROJECT_ROOT}/python/tests/test_capmap_sources.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-18
# Description: Tests for the capability-map sources against a loopback http.server
#              stand-in. Covers the GraphQL query text and batching, the board
#              filter, the errors rule, the unredirected token header, the repo
#              and Prometheus reads, the unplaced-ticket search (query, pages,
#              the 1,000 limit, malformed answers), UrllibHttp's error mapping
#              (the one patch of urllib) and sources_from_env.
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


import base64
import json
import ssl
import sys
import threading
import time
import unittest
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shadow_utils import secrets as secrets_module  # noqa: E402
from shadow_utils.capmap import CertError, ConfigurationError, SourceError  # noqa: E402
from shadow_utils.capmap.sources import (  # noqa: E402
    GitHubRepo,
    GitHubTickets,
    GitHubUnplaced,
    PrometheusSource,
    Sources,
    Target,
    Ticket,
    UnplacedTicket,
    UrllibHttp,
    sources_from_env,
)

TOKEN = "tok-SECRET-123"


class Stub:
    """A loopback HTTP server. responder(request) -> (status, body, headers)."""

    def __init__(self, responder):
        outer = self
        self.requests = []
        self.release = threading.Event()

        class Handler(BaseHTTPRequestHandler):
            def handle_any(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                request = {
                    "method": self.command,
                    "path": self.path,
                    "headers": {k.lower(): v for k, v in self.headers.items()},
                    "body": body,
                }
                outer.requests.append(request)
                status, payload, headers = responder(request, outer)
                if isinstance(payload, (dict, list)):
                    payload = json.dumps(payload).encode()
                elif isinstance(payload, str):
                    payload = payload.encode()
                try:
                    self.send_response(status)
                    for k, v in (headers or {}).items():
                        self.send_header(k, v)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                except OSError:
                    pass

            do_GET = do_POST = handle_any

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def close(self):
        self.release.set()
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(5)


def serve(testcase, responder):
    stub = Stub(responder)
    testcase.addCleanup(stub.close)
    return stub


def issue(state="OPEN", reason=None, nodes=(), milestone=None):
    return {
        "issue": {
            "state": state,
            "stateReason": reason,
            "milestone": {"title": milestone} if milestone else None,
            "projectItems": {"nodes": list(nodes)},
        }
    }


def node(number=1, owner="boardowner", status=None, goal=None):
    return {
        "project": {"number": number, "owner": {"login": owner}},
        "status": {"name": status} if status else None,
        "goal": {"text": goal} if goal else None,
    }


def graphql(data=None, errors=None):
    body = {"data": data}
    if errors is not None:
        body["errors"] = errors
    return (200, body, {"Content-Type": "application/json"})


def tickets_for(stub, **kw):
    return GitHubTickets(TOKEN, "boardowner", 1, base_url=stub.url, **kw)


EXPECTED_ONE = (
    'query { r0: repository(owner: "o", name: "r") { issue(number: 7) { state stateReason '
    "milestone { title } projectItems(first: 20) { nodes { project { number owner { ... on User "
    "{ login } ... on Organization { login } } } status: fieldValueByName(name: \"Status\") "
    "{ ... on ProjectV2ItemFieldSingleSelectValue { name } } goal: fieldValueByName(name: "
    '"Goal") { ... on ProjectV2ItemFieldTextValue { text } } } } } } }'
)


class GitHubTicketsQuery(unittest.TestCase):
    def test_query_is_exactly_the_decided_text(self):
        stub = serve(self, lambda r, s: graphql({"r0": issue()}))
        tickets_for(stub).fetch(["o/r#7"])
        self.assertEqual(len(stub.requests), 1)
        req = stub.requests[0]
        self.assertEqual((req["method"], req["path"]), ("POST", "/graphql"))
        sent = json.loads(req["body"])["query"]
        self.assertEqual(" ".join(sent.split()), EXPECTED_ONE)

    def test_refs_are_aliased_by_position_with_literal_values(self):
        stub = serve(self, lambda r, s: graphql({"r0": issue(), "r1": issue()}))
        tickets_for(stub).fetch(["a/b#1", "c/d#22"])
        sent = json.loads(stub.requests[0]["body"])["query"]
        self.assertIn('r0: repository(owner: "a", name: "b")', sent)
        self.assertIn("issue(number: 1)", sent)
        self.assertIn('r1: repository(owner: "c", name: "d")', sent)
        self.assertIn("issue(number: 22)", sent)

    def test_fifteen_refs_are_one_request_and_sixteen_are_two(self):
        def responder(r, s):
            query = json.loads(r["body"])["query"]
            n = query.count("repository(")
            return graphql({f"r{i}": issue("CLOSED", "COMPLETED") for i in range(n)})

        stub = serve(self, responder)
        refs = [f"o/r#{i}" for i in range(1, 16)]
        out = tickets_for(stub).fetch(refs)
        self.assertEqual(len(stub.requests), 1)
        self.assertEqual(set(out), set(refs))
        stub.requests.clear()
        refs.append("o/r#16")
        out = tickets_for(stub).fetch(refs)
        self.assertEqual(len(stub.requests), 2)
        self.assertEqual(set(out), set(refs))
        self.assertTrue(all(isinstance(v, Ticket) for v in out.values()))

    def test_ref_not_of_the_decided_form_is_refused_before_any_request(self):
        stub = serve(self, lambda r, s: graphql({}))
        out = tickets_for(stub).fetch(['o/r#1"){x}'])
        self.assertEqual(stub.requests, [])
        self.assertIsInstance(out['o/r#1"){x}'], SourceError)

    def test_no_refs_makes_no_request(self):
        stub = serve(self, lambda r, s: graphql({}))
        self.assertEqual(tickets_for(stub).fetch([]), {})
        self.assertEqual(stub.requests, [])


class GitHubTicketsParse(unittest.TestCase):
    def fetch(self, data, errors=None, ref="o/r#7"):
        stub = serve(self, lambda r, s: graphql(data, errors))
        return tickets_for(stub).fetch([ref])[ref]

    def test_open_in_progress_with_goal_and_milestone(self):
        t = self.fetch({"r0": issue(nodes=[node(status="In Progress", goal="G", )], milestone="M1")})
        self.assertEqual(t, Ticket("OPEN", None, True, "In Progress", "G", "M1"))

    def test_closed_reason_is_carried(self):
        t = self.fetch({"r0": issue("CLOSED", "NOT_PLANNED")})
        self.assertEqual((t.state, t.state_reason, t.on_board), ("CLOSED", "NOT_PLANNED", False))

    def test_only_the_configured_board_is_read(self):
        nodes = [
            node(number=2, owner="boardowner", status="Done", goal="wrong number"),
            node(number=1, owner="someoneelse", status="Done", goal="wrong owner"),
            node(number=1, owner="boardowner", status="Backlog", goal="right"),
        ]
        t = self.fetch({"r0": issue(nodes=nodes)})
        self.assertEqual((t.on_board, t.status, t.goal), (True, "Backlog", "right"))

    def test_item_on_other_boards_only_is_not_on_the_board(self):
        t = self.fetch({"r0": issue(nodes=[node(number=9, status="In Progress")])})
        self.assertFalse(t.on_board)
        self.assertIsNone(t.status)
        self.assertIsNone(t.goal)

    def test_on_board_without_status_or_goal(self):
        t = self.fetch({"r0": issue(nodes=[node()])})
        self.assertEqual((t.on_board, t.status, t.goal), (True, None, None))

    def test_unset_milestone_is_none(self):
        self.assertIsNone(self.fetch({"r0": issue()}).milestone)

    def test_errors_on_a_refs_path_make_only_that_ref_unknown(self):
        stub = serve(
            self,
            lambda r, s: graphql(
                {"r0": issue("CLOSED", "COMPLETED"), "r1": None},
                [{"message": "Resource not accessible", "path": ["r1", "issue", "projectItems"]}],
            ),
        )
        out = tickets_for(stub).fetch(["a/b#1", "c/d#2"])
        self.assertIsInstance(out["a/b#1"], Ticket)
        self.assertIsInstance(out["c/d#2"], SourceError)
        self.assertIn("Resource not accessible", str(out["c/d#2"]))

    def test_an_error_on_a_ref_is_never_read_as_not_on_the_board(self):
        data = {"r0": issue(nodes=[])}
        errors = [{"message": "scope", "path": ["r0", "issue", "projectItems", "nodes"]}]
        self.assertIsInstance(self.fetch(data, errors), SourceError)

    def test_error_without_path_makes_every_ref_unknown(self):
        stub = serve(self, lambda r, s: graphql({"r0": issue(), "r1": issue()}, [{"message": "rate limited"}]))
        out = tickets_for(stub).fetch(["a/b#1", "c/d#2"])
        self.assertTrue(all(isinstance(v, SourceError) for v in out.values()))
        self.assertIn("rate limited", str(out["a/b#1"]))

    def test_data_null_makes_every_ref_unknown(self):
        stub = serve(self, lambda r, s: graphql(None, [{"message": "boom", "path": ["r0"]}]))
        out = tickets_for(stub).fetch(["a/b#1", "c/d#2"])
        self.assertTrue(all(isinstance(v, SourceError) for v in out.values()))

    def test_ref_missing_from_data_is_unknown(self):
        stub = serve(self, lambda r, s: graphql({"r0": issue()}))
        out = tickets_for(stub).fetch(["a/b#1", "c/d#2"])
        self.assertIsInstance(out["a/b#1"], Ticket)
        self.assertIsInstance(out["c/d#2"], SourceError)

    def test_repository_or_issue_null_is_unknown(self):
        self.assertIsInstance(self.fetch({"r0": None}), SourceError)
        self.assertIsInstance(self.fetch({"r0": {"issue": None}}), SourceError)

    def test_malformed_issue_is_unknown_not_a_crash(self):
        self.assertIsInstance(self.fetch({"r0": {"issue": {"state": 3}}}), SourceError)
        self.assertIsInstance(self.fetch({"r0": {"issue": "x"}}), SourceError)

    def test_non_2xx_makes_every_ref_unknown_without_the_token(self):
        for status in (401, 403, 500, 502):
            with self.subTest(status):
                stub = serve(self, lambda r, s, st=status: (st, "denied " + TOKEN, {}))
                out = tickets_for(stub).fetch(["a/b#1"])["a/b#1"]
                self.assertIsInstance(out, SourceError)
                self.assertIn(str(status), str(out))
                self.assertNotIn(TOKEN, str(out))

    def test_unparseable_body_is_unknown(self):
        stub = serve(self, lambda r, s: (200, "not json", {}))
        self.assertIsInstance(tickets_for(stub).fetch(["a/b#1"])["a/b#1"], SourceError)
        stub = serve(self, lambda r, s: (200, "[1]", {}))
        self.assertIsInstance(tickets_for(stub).fetch(["a/b#1"])["a/b#1"], SourceError)

    def test_slow_server_is_unknown_within_the_timeout(self):
        stub = serve(self, lambda r, s: (s.release.wait(10), {}, {})[:0] or graphql({}))
        started = time.monotonic()
        out = tickets_for(stub, timeout_s=0.4).fetch(["a/b#1"])["a/b#1"]
        self.assertLess(time.monotonic() - started, 5)
        self.assertIsInstance(out, SourceError)

    def test_refused_connection_is_unknown(self):
        stub = serve(self, lambda r, s: graphql({}))
        url = stub.url
        stub.close()
        out = GitHubTickets(TOKEN, "boardowner", 1, base_url=url, timeout_s=1).fetch(["a/b#1"])["a/b#1"]
        self.assertIsInstance(out, SourceError)
        self.assertNotIn(TOKEN, str(out))


class TokenHeader(unittest.TestCase):
    def test_ticket_requests_carry_the_token(self):
        stub = serve(self, lambda r, s: graphql({"r0": issue()}))
        tickets_for(stub).fetch(["a/b#1"])
        self.assertEqual(stub.requests[0]["headers"]["authorization"], f"Bearer {TOKEN}")

    def test_a_redirect_never_carries_the_token_on(self):
        landed = serve(self, lambda r, s: (200, {"default_branch": "main"}, {}))

        def first(r, s):
            if r["path"] == "/repos/o/n":
                return (302, "", {"Location": landed.url + "/repos/o/n"})
            return (200, {"truncated": False, "tree": []}, {})

        origin = serve(self, first)
        GitHubRepo(TOKEN, base_url=origin.url).snapshot("o/n")
        self.assertEqual(origin.requests[0]["headers"]["authorization"], f"Bearer {TOKEN}")
        self.assertEqual(len(landed.requests), 1)
        self.assertNotIn("authorization", landed.requests[0]["headers"])


def tree_responder(files, truncated=False, branch="main"):
    blobs = {f"sha{i}": (path, data) for i, (path, data) in enumerate(files.items())}
    entries = [{"path": path, "type": "blob", "sha": sha} for sha, (path, _) in blobs.items()]
    entries.append({"path": "stacks", "type": "tree", "sha": "treesha"})
    entries.append({"path": "sub", "type": "commit", "sha": "modsha"})

    def responder(r, s):
        path = r["path"]
        if path == "/repos/o/n":
            return (200, {"default_branch": branch}, {})
        if path == f"/repos/o/n/git/trees/{branch}?recursive=1":
            return (200, {"truncated": truncated, "tree": entries}, {})
        if path.startswith("/repos/o/n/git/blobs/"):
            sha = path.rsplit("/", 1)[1]
            if sha in blobs:
                content = base64.b64encode(blobs[sha][1]).decode()
                return (200, {"encoding": "base64", "content": content}, {})
        return (404, {"message": "Not Found"}, {})

    return responder


class GitHubRepoTests(unittest.TestCase):
    def test_default_branch_then_one_recursive_tree_read(self):
        stub = serve(self, tree_responder({"a.txt": b"x", "stacks/s/stack.conf": b"K=1"}))
        snap = GitHubRepo(TOKEN, base_url=stub.url).snapshot("o/n")
        self.assertEqual(snap.paths, frozenset({"a.txt", "stacks/s/stack.conf"}))
        self.assertEqual(
            [r["path"] for r in stub.requests],
            ["/repos/o/n", "/repos/o/n/git/trees/main?recursive=1"],
        )

    def test_folders_and_submodules_are_not_paths(self):
        stub = serve(self, tree_responder({"a.txt": b"x"}))
        snap = GitHubRepo(TOKEN, base_url=stub.url).snapshot("o/n")
        self.assertNotIn("stacks", snap.paths)
        self.assertNotIn("sub", snap.paths)

    def test_blobs_are_read_by_the_sha_the_tree_gave(self):
        stub = serve(self, tree_responder({"a.txt": b"hello\n", "b.bin": b"\xff\x00"}))
        snap = GitHubRepo(TOKEN, base_url=stub.url).snapshot("o/n")
        self.assertEqual(snap.read("a.txt"), b"hello\n")
        self.assertEqual(snap.read("b.bin"), b"\xff\x00")
        reads = [r["path"] for r in stub.requests if "/blobs/" in r["path"]]
        self.assertEqual(sorted(reads), ["/repos/o/n/git/blobs/sha0", "/repos/o/n/git/blobs/sha1"])

    def test_default_branch_name_with_a_slash_is_the_tree_reference(self):
        stub = serve(self, tree_responder({"a.txt": b"x"}, branch="release/1"))
        GitHubRepo(TOKEN, base_url=stub.url).snapshot("o/n")
        self.assertEqual(stub.requests[1]["path"], "/repos/o/n/git/trees/release/1?recursive=1")

    def test_reading_a_path_not_in_the_tree_raises(self):
        stub = serve(self, tree_responder({"a.txt": b"x"}))
        snap = GitHubRepo(TOKEN, base_url=stub.url).snapshot("o/n")
        with self.assertRaises(SourceError):
            snap.read("nope.txt")

    def test_blob_that_cannot_be_read_raises(self):
        def responder(r, s):
            if "/blobs/" in r["path"]:
                return (500, "oops " + TOKEN, {})
            return tree_responder({"a.txt": b"x"})(r, s)

        stub = serve(self, responder)
        snap = GitHubRepo(TOKEN, base_url=stub.url).snapshot("o/n")
        with self.assertRaises(SourceError) as cm:
            snap.read("a.txt")
        self.assertNotIn(TOKEN, str(cm.exception))

    def test_truncated_tree_raises(self):
        stub = serve(self, tree_responder({"a.txt": b"x"}, truncated=True))
        with self.assertRaises(SourceError) as cm:
            GitHubRepo(TOKEN, base_url=stub.url).snapshot("o/n")
        self.assertIn("truncated", str(cm.exception))

    def test_unknown_repository_raises_without_the_token(self):
        stub = serve(self, lambda r, s: (404, {"message": "Not Found"}, {}))
        with self.assertRaises(SourceError) as cm:
            GitHubRepo(TOKEN, base_url=stub.url).snapshot("o/n")
        self.assertIn("404", str(cm.exception))
        self.assertNotIn(TOKEN, str(cm.exception))

    def test_unparseable_answers_raise(self):
        stub = serve(self, lambda r, s: (200, "<html>", {}))
        with self.assertRaises(SourceError):
            GitHubRepo(TOKEN, base_url=stub.url).snapshot("o/n")
        stub = serve(self, lambda r, s: (200, {"no_branch": 1}, {}))
        with self.assertRaises(SourceError):
            GitHubRepo(TOKEN, base_url=stub.url).snapshot("o/n")

    def test_slow_server_raises_within_the_timeout(self):
        stub = serve(self, lambda r, s: (s.release.wait(10) and 200, {}, {}))
        started = time.monotonic()
        with self.assertRaises(SourceError):
            GitHubRepo(TOKEN, base_url=stub.url, timeout_s=0.4).snapshot("o/n")
        self.assertLess(time.monotonic() - started, 5)


class PrometheusTests(unittest.TestCase):
    ok = {
        "status": "success",
        "data": {
            "activeTargets": [
                {"labels": {"job": "a", "instance": "h:1"}, "health": "up"},
                {"labels": {"job": "b", "instance": "h:2"}, "health": "down"},
            ]
        },
    }

    def test_one_get_of_active_targets(self):
        stub = serve(self, lambda r, s: (200, self.ok, {}))
        out = PrometheusSource(stub.url).targets()
        self.assertEqual(out, [Target("a", "h:1", "up"), Target("b", "h:2", "down")])
        self.assertEqual([(r["method"], r["path"]) for r in stub.requests], [("GET", "/api/v1/targets?state=active")])

    def test_trailing_slash_on_the_base_url_is_fine(self):
        stub = serve(self, lambda r, s: (200, self.ok, {}))
        PrometheusSource(stub.url + "/").targets()
        self.assertEqual(stub.requests[0]["path"], "/api/v1/targets?state=active")

    def test_non_2xx_raises(self):
        stub = serve(self, lambda r, s: (503, "down", {}))
        with self.assertRaises(SourceError) as cm:
            PrometheusSource(stub.url).targets()
        self.assertIn("503", str(cm.exception))

    def test_error_status_in_body_raises(self):
        stub = serve(self, lambda r, s: (200, {"status": "error", "error": "bad"}, {}))
        with self.assertRaises(SourceError):
            PrometheusSource(stub.url).targets()

    def test_unparseable_body_raises(self):
        for body in ("<html>", "[]", json.dumps({"status": "success", "data": {}})):
            with self.subTest(body):
                stub = serve(self, lambda r, s, b=body: (200, b, {}))
                with self.assertRaises(SourceError):
                    PrometheusSource(stub.url).targets()

    def test_slow_server_raises_within_the_timeout(self):
        stub = serve(self, lambda r, s: (s.release.wait(10) and 200, {}, {}))
        started = time.monotonic()
        with self.assertRaises(SourceError):
            PrometheusSource(stub.url, timeout_s=0.4).targets()
        self.assertLess(time.monotonic() - started, 5)

    def test_refused_connection_raises(self):
        stub = serve(self, lambda r, s: (200, self.ok, {}))
        url = stub.url
        stub.close()
        with self.assertRaises(SourceError):
            PrometheusSource(url, timeout_s=1).targets()


class UrllibHttpTests(unittest.TestCase):
    url = "https://svc.example/x"

    def get(self, **patch_kw):
        with mock.patch("urllib.request.urlopen", **patch_kw) as urlopen:
            result = UrllibHttp(timeout_s=3).get(self.url)
        return result, urlopen

    def test_returns_the_final_status_and_passes_timeout_and_context(self):
        response = mock.MagicMock()
        response.status = 204
        response.getcode.return_value = 204
        result, urlopen = self.get(return_value=response)
        self.assertEqual(result, 204)
        args, kwargs = urlopen.call_args
        self.assertEqual(kwargs["timeout"], 3)
        self.assertIsInstance(kwargs["context"], ssl.SSLContext)
        self.assertEqual(kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(args[0].full_url, self.url)
        self.assertEqual(args[0].get_method(), "GET")

    def test_http_error_is_an_answer(self):
        err = urllib.error.HTTPError(self.url, 404, "Not Found", {}, None)
        result, _ = self.get(side_effect=err)
        self.assertEqual(result, 404)
        err = urllib.error.HTTPError(self.url, 503, "Unavailable", {}, None)
        result, _ = self.get(side_effect=err)
        self.assertEqual(result, 503)

    def test_url_error_with_a_cert_failure_is_a_cert_error(self):
        err = urllib.error.URLError(ssl.SSLCertVerificationError("self-signed"))
        with self.assertRaises(CertError):
            self.get(side_effect=err)

    def test_raw_cert_failure_is_a_cert_error(self):
        with self.assertRaises(CertError):
            self.get(side_effect=ssl.SSLCertVerificationError("expired"))

    def test_other_errors_are_source_errors_and_not_cert_errors(self):
        errors = [
            urllib.error.URLError(ConnectionRefusedError("refused")),
            urllib.error.URLError("Name or service not known"),
            urllib.error.URLError(TimeoutError("timed out")),
            TimeoutError("timed out"),
            ConnectionResetError("reset"),
            OSError("network unreachable"),
            ssl.SSLError("handshake failure"),
        ]
        for err in errors:
            with self.subTest(err=repr(err)):
                with self.assertRaises(SourceError) as cm:
                    self.get(side_effect=err)
                self.assertNotIsInstance(cm.exception, CertError)
                self.assertIn(self.url, str(cm.exception))


class FromEnv(unittest.TestCase):
    good = {
        "CAPMAP_GITHUB_TOKEN": TOKEN,
        "CAPMAP_BOARD_OWNER": "boardowner",
        "CAPMAP_BOARD_NUMBER": "4",
        "CAPMAP_PROM_URL": "http://prom.internal:9090",
    }

    def env(self, **over):
        merged = {**self.good, **over}
        return mock.patch.dict("os.environ", {k: v for k, v in merged.items() if v is not None}, clear=True)

    def test_builds_the_shipped_sources(self):
        with self.env():
            s = sources_from_env()
        self.assertIsInstance(s, Sources)
        self.assertIsInstance(s.tickets, GitHubTickets)
        self.assertIsInstance(s.repo, GitHubRepo)
        self.assertIsInstance(s.prom, PrometheusSource)
        self.assertIsInstance(s.http, UrllibHttp)

    def test_sources_is_frozen(self):
        with self.env():
            s = sources_from_env()
        with self.assertRaises(Exception):
            s.http = None

    def test_each_variable_missing_or_empty_raises_naming_it(self):
        for name in self.good:
            for value in (None, "", "   "):
                with self.subTest(name=name, value=value):
                    with self.env(**{name: value}):
                        with self.assertRaises(ConfigurationError) as cm:
                            sources_from_env()
                    self.assertIn(name, str(cm.exception))
                    self.assertNotIn(TOKEN, str(cm.exception))

    def test_board_number_must_be_a_positive_integer(self):
        for value in ("0", "-1", "abc", "1.5", "4 5"):
            with self.subTest(value):
                with self.env(CAPMAP_BOARD_NUMBER=value):
                    with self.assertRaises(ConfigurationError) as cm:
                        sources_from_env()
                self.assertIn("CAPMAP_BOARD_NUMBER", str(cm.exception))

    def test_prom_url_must_be_http_or_https(self):
        for value in ("prom:9090", "ftp://prom", "http://", "https://"):
            with self.subTest(value):
                with self.env(CAPMAP_PROM_URL=value):
                    with self.assertRaises(ConfigurationError) as cm:
                        sources_from_env()
                self.assertIn("CAPMAP_PROM_URL", str(cm.exception))
        with self.env(CAPMAP_PROM_URL="https://prom.example"):
            sources_from_env()

    def test_configuration_error_is_its_own_class(self):
        self.assertIsNot(ConfigurationError, secrets_module.ConfigurationError)
        self.assertFalse(issubclass(ConfigurationError, secrets_module.SecretsError))

    def test_unplaced_is_off_when_the_prefix_is_unset_empty_or_blank(self):
        for value in (None, "", "   "):
            with self.subTest(value):
                with self.env(CAPMAP_TICKET_LABEL_PREFIX=value):
                    self.assertIsNone(sources_from_env().unplaced)

    def test_unplaced_is_built_when_the_prefix_is_set(self):
        with self.env(CAPMAP_TICKET_LABEL_PREFIX="map:"):
            s = sources_from_env()
        self.assertIsInstance(s.unplaced, GitHubUnplaced)


SEARCH_QUERY = (
    "query($q: String!, $after: String) { search(query: $q, type: ISSUE, first: 100, after: $after) "
    "{ issueCount pageInfo { hasNextPage endCursor } nodes { ... on Issue "
    "{ number title url repository { nameWithOwner } } } } }"
)


def found(number, repo="acme/widgets", title=None):
    return {
        "number": number,
        "title": title if title is not None else f"Ticket {number}",
        "url": f"https://example.invalid/{repo}/issues/{number}",
        "repository": {"nameWithOwner": repo},
    }


def search_page(nodes, count=None, next_cursor=None, has_next=None):
    more = bool(next_cursor) if has_next is None else has_next
    return graphql(
        {
            "search": {
                "issueCount": len(nodes) if count is None else count,
                "pageInfo": {"hasNextPage": more, "endCursor": next_cursor},
                "nodes": nodes,
            }
        }
    )


def unplaced_for(stub, prefix="map:", **kw):
    return GitHubUnplaced(TOKEN, "BoardOwner", prefix, base_url=stub.url, **kw)


class GitHubUnplacedQuery(unittest.TestCase):
    def test_query_text_and_variables_are_exactly_the_decided_ones(self):
        stub = serve(self, lambda r, s: search_page([]))
        unplaced_for(stub).open_labelled("map:billing")
        self.assertEqual(len(stub.requests), 1)
        req = stub.requests[0]
        self.assertEqual((req["method"], req["path"]), ("POST", "/graphql"))
        sent = json.loads(req["body"])
        self.assertEqual(" ".join(sent["query"].split()), SEARCH_QUERY)
        self.assertEqual(
            sent["variables"],
            {"q": 'user:BoardOwner is:issue is:open label:"map:billing"', "after": None},
        )

    def test_open_for_builds_the_label_from_the_prefix_and_the_product_key(self):
        stub = serve(self, lambda r, s: search_page([found(1)]))
        out = unplaced_for(stub, prefix="map:").open_for("billing")
        sent = json.loads(stub.requests[0]["body"])
        self.assertIn('label:"map:billing"', sent["variables"]["q"])
        self.assertEqual(out, [UnplacedTicket("acme/widgets#1", "Ticket 1", "https://example.invalid/acme/widgets/issues/1")])

    def test_requests_carry_the_token(self):
        stub = serve(self, lambda r, s: search_page([]))
        unplaced_for(stub).open_labelled("map:a")
        self.assertEqual(stub.requests[0]["headers"]["authorization"], f"Bearer {TOKEN}")

    def test_a_label_that_could_break_the_query_is_refused_before_any_request(self):
        stub = serve(self, lambda r, s: search_page([]))
        for label in ('map:"x', "map:\\x", "map:a\nb"):
            with self.subTest(label):
                with self.assertRaises(SourceError):
                    unplaced_for(stub).open_labelled(label)
        self.assertEqual(stub.requests, [])

    def test_no_match_is_an_empty_list(self):
        stub = serve(self, lambda r, s: search_page([]))
        self.assertEqual(unplaced_for(stub).open_labelled("map:a"), [])


class GitHubUnplacedPages(unittest.TestCase):
    def pages(self, total, per_page=100):
        """A responder serving `total` tickets, per_page at a time, by cursor."""

        def responder(r, s):
            after = json.loads(r["body"])["variables"]["after"]
            start = 0 if after is None else int(after)
            end = min(start + per_page, total)
            nodes = [found(n) for n in range(start + 1, end + 1)]
            return search_page(nodes, count=total, next_cursor=str(end) if end < total else None)

        return responder

    def test_one_hundred_matches_is_one_page(self):
        stub = serve(self, self.pages(100))
        out = unplaced_for(stub).open_labelled("map:a")
        self.assertEqual(len(out), 100)
        self.assertEqual(len(stub.requests), 1)

    def test_one_hundred_and_one_matches_is_two_pages_and_the_cursor_is_sent(self):
        stub = serve(self, self.pages(101))
        out = unplaced_for(stub).open_labelled("map:a")
        self.assertEqual(len(out), 101)
        self.assertEqual(len(stub.requests), 2)
        self.assertEqual(json.loads(stub.requests[1]["body"])["variables"]["after"], "100")

    def test_exactly_one_thousand_is_read_in_full(self):
        stub = serve(self, self.pages(1000))
        self.assertEqual(len(unplaced_for(stub).open_labelled("map:a")), 1000)
        self.assertEqual(len(stub.requests), 10)

    def test_more_than_a_thousand_is_an_error_decided_on_the_first_page(self):
        stub = serve(self, self.pages(1001))
        with self.assertRaises(SourceError) as cm:
            unplaced_for(stub).open_labelled("map:a")
        self.assertIn("1000", str(cm.exception))
        self.assertEqual(len(stub.requests), 1)

    def test_a_ticket_on_two_pages_is_listed_once(self):
        answers = [
            search_page([found(1), found(2)], count=3, next_cursor="c1"),
            search_page([found(2), found(3)], count=3),
        ]
        stub = serve(self, lambda r, s: answers[len(stub.requests) - 1])
        out = unplaced_for(stub).open_labelled("map:a")
        self.assertEqual([t.ref for t in out], ["acme/widgets#1", "acme/widgets#2", "acme/widgets#3"])

    def test_a_cursor_that_does_not_advance_is_an_error_not_a_loop(self):
        stub = serve(self, lambda r, s: search_page([found(len(stub.requests))], count=500, next_cursor="same"))
        with self.assertRaises(SourceError):
            unplaced_for(stub).open_labelled("map:a")
        self.assertLessEqual(len(stub.requests), 3)

    def test_a_next_page_with_no_cursor_is_an_error(self):
        stub = serve(self, lambda r, s: search_page([found(1)], count=500, has_next=True))
        with self.assertRaises(SourceError):
            unplaced_for(stub).open_labelled("map:a")
        self.assertEqual(len(stub.requests), 1)


class GitHubUnplacedFailures(unittest.TestCase):
    def read(self, body):
        stub = serve(self, lambda r, s: body)
        with self.assertRaises(SourceError) as cm:
            unplaced_for(stub).open_labelled("map:a")
        self.assertNotIn(TOKEN, str(cm.exception))
        return str(cm.exception)

    def page_with(self, nodes):
        return search_page(nodes)

    def test_nodes_missing_is_an_error(self):
        self.read(graphql({"search": {"issueCount": 0, "pageInfo": {"hasNextPage": False, "endCursor": None}}}))
        self.read(graphql({"search": {"issueCount": 1, "pageInfo": {"hasNextPage": False}, "nodes": "x"}}))

    def test_search_or_data_missing_is_an_error(self):
        self.read(graphql({}))
        self.read(graphql(None))
        self.read((200, [1], {}))
        self.read((200, "not json", {}))

    def test_issue_count_missing_or_wrong_type_is_an_error(self):
        self.read(graphql({"search": {"pageInfo": {"hasNextPage": False}, "nodes": []}}))
        self.read(graphql({"search": {"issueCount": "3", "pageInfo": {"hasNextPage": False}, "nodes": []}}))

    def test_a_node_with_no_number_title_url_or_repository_is_an_error_not_a_skipped_row(self):
        good = found(2)
        for key in ("number", "title", "url", "repository"):
            with self.subTest(key):
                bad = found(1)
                del bad[key]
                self.read(self.page_with([bad, good]))
        for bad in ({}, None, "x", {**found(1), "number": "1"}, {**found(1), "number": True},
                    {**found(1), "number": 0}, {**found(1), "title": 5},
                    {**found(1), "repository": {"nameWithOwner": "no-slash"}},
                    {**found(1), "repository": {}}):
            with self.subTest(bad):
                self.read(self.page_with([bad]))

    def test_graphql_errors_are_an_error_even_with_data_and_never_carry_the_token(self):
        body = graphql({"search": {"issueCount": 0, "pageInfo": {"hasNextPage": False}, "nodes": []}},
                       errors=[{"message": f"bad credentials {TOKEN}"}])
        text = self.read(body)
        self.assertIn("GraphQL", text)

    def test_http_errors_are_errors_without_the_token(self):
        for status in (401, 403, 500, 502):
            with self.subTest(status):
                self.assertIn(str(status), self.read((status, "denied " + TOKEN, {})))

    def test_an_error_on_a_later_page_fails_the_whole_read(self):
        answers = [search_page([found(1)], count=150, next_cursor="c1"), (502, "bad", {})]
        stub = serve(self, lambda r, s: answers[len(stub.requests) - 1])
        with self.assertRaises(SourceError):
            unplaced_for(stub).open_labelled("map:a")

    def test_slow_server_is_an_error_within_the_timeout(self):
        stub = serve(self, lambda r, s: (s.release.wait(10), {}, {})[:0] or search_page([]))
        started = time.monotonic()
        with self.assertRaises(SourceError):
            unplaced_for(stub, timeout_s=0.4).open_labelled("map:a")
        self.assertLess(time.monotonic() - started, 5)

    def test_refused_connection_is_an_error_without_the_token(self):
        stub = serve(self, lambda r, s: search_page([]))
        url = stub.url
        stub.close()
        with self.assertRaises(SourceError) as cm:
            GitHubUnplaced(TOKEN, "boardowner", "map:", base_url=url, timeout_s=1).open_labelled("map:a")
        self.assertNotIn(TOKEN, str(cm.exception))


if __name__ == "__main__":
    unittest.main()
