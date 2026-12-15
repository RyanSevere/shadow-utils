#!/usr/bin/env python3
################################################################################
# File: test_capmap_probes.py
# Path: {PROJECT_ROOT}/python/tests/test_capmap_probes.py
# Created by: Ryan Severe
# Created: 2026-12-14
# Last Updated: 2026-12-14
# Description: Tests for the capability-map probes and the derivation rule. Each
#              of the six probe kinds returns pass, part, fail and unknown as the
#              spec says, against reads built from fakes; derive and roll are
#              checked on the named cases and exhaustively against the rule.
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


import itertools
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shadow_utils.capmap import CertError, SourceError, derive, roll  # noqa: E402
from shadow_utils.capmap.probes import Evidence, Reads, evaluate  # noqa: E402
from shadow_utils.capmap.sources import RepoSnapshot, Target, Ticket  # noqa: E402


def snap(files):
    """A RepoSnapshot over a dict of path to bytes, str or SourceError."""

    def reader(path):
        value = files[path]
        if isinstance(value, SourceError):
            raise value
        return value.encode() if isinstance(value, str) else value

    return RepoSnapshot(frozenset(files), reader)


def ticket(state="OPEN", reason=None, on_board=True, status=None, goal=None, milestone=None):
    return Ticket(state, reason, on_board, status, goal, milestone)


REF = "o/r#5"


def ticket_outcome(t, **reads):
    return evaluate({"kind": "ticket", "ref": REF}, Reads(tickets={REF: t}, **reads))


class TicketProbe(unittest.TestCase):
    def test_closed_completed_passes(self):
        e = ticket_outcome(ticket("CLOSED", "COMPLETED"))
        self.assertEqual(e.outcome, "pass")

    def test_closed_not_planned_fails_as_dropped(self):
        e = ticket_outcome(ticket("CLOSED", "NOT_PLANNED"))
        self.assertEqual(e.outcome, "fail")
        self.assertIn("dropped", e.text)

    def test_closed_duplicate_is_unknown_and_names_the_reason(self):
        e = ticket_outcome(ticket("CLOSED", "DUPLICATE"))
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("DUPLICATE", e.text)

    def test_closed_with_no_reason_is_unknown(self):
        e = ticket_outcome(ticket("CLOSED", None))
        self.assertEqual(e.outcome, "unknown")

    def test_closed_reopened_reason_is_unknown(self):
        self.assertEqual(ticket_outcome(ticket("CLOSED", "REOPENED")).outcome, "unknown")

    def test_open_in_progress_is_part(self):
        self.assertEqual(ticket_outcome(ticket(status="In Progress")).outcome, "part")

    def test_open_other_status_fails_and_names_it(self):
        e = ticket_outcome(ticket(status="Backlog"))
        self.assertEqual(e.outcome, "fail")
        self.assertIn("Backlog", e.text)

    def test_open_without_a_status_fails(self):
        self.assertEqual(ticket_outcome(ticket(status=None)).outcome, "fail")

    def test_open_off_the_board_fails_and_says_so(self):
        e = ticket_outcome(ticket(on_board=False))
        self.assertEqual(e.outcome, "fail")
        self.assertIn("not on the board", e.text)

    def test_evidence_carries_ref_goal_and_milestone(self):
        e = ticket_outcome(ticket("CLOSED", "COMPLETED", goal="G1", milestone="M1"))
        self.assertEqual((e.ref, e.goal, e.milestone), (REF, "G1", "M1"))

    def test_unset_goal_and_milestone_are_none(self):
        e = ticket_outcome(ticket(status="In Progress"))
        self.assertEqual((e.ref, e.goal, e.milestone), (REF, None, None))

    def test_source_error_is_unknown_with_its_message(self):
        e = ticket_outcome(SourceError("api.example: HTTP 502"))
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("HTTP 502", e.text)
        self.assertEqual(e.ref, REF)

    def test_pending_is_unknown_deadline_reached(self):
        e = evaluate({"kind": "ticket", "ref": REF}, Reads(pending=frozenset({REF})))
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("deadline reached", e.text)

    def test_ref_never_read_is_unknown(self):
        e = evaluate({"kind": "ticket", "ref": REF}, Reads())
        self.assertEqual(e.outcome, "unknown")


class FileProbe(unittest.TestCase):
    probe = {"kind": "file", "repo": "o/r", "path": "a/b.txt"}

    def test_blob_present_passes(self):
        e = evaluate(self.probe, Reads(repos={"o/r": snap({"a/b.txt": "x"})}))
        self.assertEqual(e.outcome, "pass")

    def test_blob_absent_fails(self):
        e = evaluate(self.probe, Reads(repos={"o/r": snap({"a/c.txt": "x"})}))
        self.assertEqual(e.outcome, "fail")

    def test_a_folder_is_not_a_file(self):
        e = evaluate({"kind": "file", "repo": "o/r", "path": "a"}, Reads(repos={"o/r": snap({"a/b.txt": "x"})}))
        self.assertEqual(e.outcome, "fail")

    def test_source_error_is_unknown(self):
        e = evaluate(self.probe, Reads(repos={"o/r": SourceError("tree truncated")}))
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("tree truncated", e.text)

    def test_pending_repo_is_unknown(self):
        e = evaluate(self.probe, Reads(pending=frozenset({"o/r"})))
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("deadline reached", e.text)


class GrepProbe(unittest.TestCase):
    def grep(self, files, pattern="foo+", path="f.txt"):
        probe = {"kind": "grep", "repo": "o/r", "path": path, "pattern": pattern}
        return evaluate(probe, Reads(repos={"o/r": snap(files)}))

    def test_first_matching_line_is_named(self):
        e = self.grep({"f.txt": "nope\nxx fooo\nfoo again\n"})
        self.assertEqual(e.outcome, "pass")
        self.assertIn("f.txt:2", e.text)
        self.assertNotIn("f.txt:3", e.text)

    def test_matching_is_search_per_line(self):
        self.assertEqual(self.grep({"f.txt": "a\nb"}, pattern="a.b").outcome, "fail")
        self.assertEqual(self.grep({"f.txt": "xxfoox"}).outcome, "pass")

    def test_no_matching_line_fails(self):
        self.assertEqual(self.grep({"f.txt": "bar\nbaz"}).outcome, "fail")

    def test_missing_file_fails_and_says_so(self):
        e = self.grep({"other.txt": "foo"})
        self.assertEqual(e.outcome, "fail")
        self.assertIn("missing", e.text)

    def test_not_utf8_fails(self):
        e = self.grep({"f.txt": b"\xff\xfe foo"})
        self.assertEqual(e.outcome, "fail")
        self.assertIn("not UTF-8 text", e.text)

    def test_unreadable_blob_is_unknown(self):
        e = self.grep({"f.txt": SourceError("blob 502")})
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("blob 502", e.text)

    def test_unreadable_repo_is_unknown(self):
        probe = {"kind": "grep", "repo": "o/r", "path": "f", "pattern": "x"}
        e = evaluate(probe, Reads(repos={"o/r": SourceError("gone")}))
        self.assertEqual(e.outcome, "unknown")

    def test_pending_repo_is_unknown(self):
        probe = {"kind": "grep", "repo": "o/r", "path": "f", "pattern": "x"}
        e = evaluate(probe, Reads(pending=frozenset({"o/r"})))
        self.assertEqual(e.outcome, "unknown")


def stack_files(**stacks):
    return {f"stacks/{name}/stack.conf": text for name, text in stacks.items()}


class StacksProbe(unittest.TestCase):
    def stacks(self, files, where, of=None):
        probe = {"kind": "stacks", "repo": "o/r", "where": where}
        if of is not None:
            probe["of"] = of
        return evaluate(probe, Reads(repos={"o/r": snap(files)}))

    def test_all_selected_hold_passes(self):
        files = stack_files(a="TIER=1\n", b="TIER=1\n")
        self.assertEqual(self.stacks(files, {"TIER": "1"}).outcome, "pass")

    def test_some_hold_is_part_and_names_the_ones_that_do_not(self):
        files = stack_files(a="TIER=1\n", b="TIER=2\n")
        e = self.stacks(files, {"TIER": "1"})
        self.assertEqual(e.outcome, "part")
        self.assertIn("b", e.text)

    def test_none_hold_fails(self):
        files = stack_files(a="TIER=2\n", b="TIER=3\n")
        self.assertEqual(self.stacks(files, {"TIER": "1"}).outcome, "fail")

    def test_of_selects_the_stacks(self):
        files = stack_files(a="KIND=web\nTIER=1\n", b="KIND=db\nTIER=2\n")
        e = self.stacks(files, {"TIER": "1"}, of={"KIND": "web"})
        self.assertEqual(e.outcome, "pass")

    def test_of_selecting_nothing_fails_and_says_so(self):
        files = stack_files(a="KIND=web\n")
        e = self.stacks(files, {"TIER": "1"}, of={"KIND": "cache"})
        self.assertEqual(e.outcome, "fail")
        self.assertIn("selects no stack", e.text)

    def test_name_pseudo_key_is_the_folder_name(self):
        files = stack_files(alpha="X=1\n", beta="X=1\n")
        self.assertEqual(self.stacks(files, {"X": "1"}, of={"NAME": "alpha"}).outcome, "pass")
        self.assertEqual(self.stacks(files, {"NAME": "alpha"}).outcome, "part")

    def test_a_key_the_file_does_not_set_never_matches(self):
        files = stack_files(a="X=1\n")
        self.assertEqual(self.stacks(files, {"Y": ""}).outcome, "fail")

    def test_match_is_an_exact_string(self):
        files = stack_files(a="N=01\n")
        self.assertEqual(self.stacks(files, {"N": "1"}).outcome, "fail")
        self.assertEqual(self.stacks(files, {"N": "01"}).outcome, "pass")

    def test_double_quotes_are_stripped_and_comments_and_blanks_skipped(self):
        files = stack_files(a='# note\n\nQ="yes"\nP = "has space"\n  # more\n')
        self.assertEqual(self.stacks(files, {"Q": "yes"}).outcome, "pass")
        self.assertEqual(self.stacks(files, {"P": "has space"}).outcome, "pass")

    def test_single_quotes_are_kept(self):
        files = stack_files(a="Q='yes'\n")
        self.assertEqual(self.stacks(files, {"Q": "yes"}).outcome, "fail")

    def test_value_may_contain_equals(self):
        files = stack_files(a="URL=a=b\n")
        self.assertEqual(self.stacks(files, {"URL": "a=b"}).outcome, "pass")

    def test_unreadable_stack_conf_is_unknown_and_named(self):
        files = stack_files(a="X=1\n", b=SourceError("blob 500"))
        e = self.stacks(files, {"X": "1"})
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("stacks/b/stack.conf", e.text)

    def test_repo_with_no_stack_conf_fails_and_says_so(self):
        e = self.stacks({"README.md": "x", "stacks/a/compose.yml": "x"}, {"X": "1"})
        self.assertEqual(e.outcome, "fail")
        self.assertIn("no stacks/*/stack.conf", e.text)

    def test_nested_stack_conf_is_not_a_stack(self):
        files = {"stacks/a/b/stack.conf": "X=1\n"}
        self.assertEqual(self.stacks(files, {"X": "1"}).outcome, "fail")

    def test_unreadable_repo_is_unknown(self):
        probe = {"kind": "stacks", "repo": "o/r", "where": {"X": "1"}}
        self.assertEqual(evaluate(probe, Reads(repos={"o/r": SourceError("x")})).outcome, "unknown")
        self.assertEqual(evaluate(probe, Reads(pending=frozenset({"o/r"}))).outcome, "unknown")


class PromProbe(unittest.TestCase):
    probe = {"kind": "prom", "job": "svc"}

    def prom(self, targets):
        return evaluate(self.probe, Reads(targets=targets))

    def test_every_target_up_passes(self):
        e = self.prom([Target("svc", "a:1", "up"), Target("svc", "b:1", "up")])
        self.assertEqual(e.outcome, "pass")

    def test_some_up_is_part_and_lists_each_instance(self):
        e = self.prom([Target("svc", "a:1", "up"), Target("svc", "b:1", "down")])
        self.assertEqual(e.outcome, "part")
        self.assertIn("a:1", e.text)
        self.assertIn("b:1", e.text)
        self.assertIn("down", e.text)

    def test_none_up_fails(self):
        self.assertEqual(self.prom([Target("svc", "a:1", "down")]).outcome, "fail")
        self.assertEqual(self.prom([Target("svc", "a:1", "unknown")]).outcome, "fail")

    def test_no_target_for_the_job_fails_and_says_so(self):
        e = self.prom([Target("other", "a:1", "up")])
        self.assertEqual(e.outcome, "fail")
        self.assertIn("no target", e.text)

    def test_zero_targets_fails(self):
        self.assertEqual(self.prom([]).outcome, "fail")

    def test_job_label_is_matched_exactly(self):
        self.assertEqual(self.prom([Target("svc2", "a", "up"), Target("SVC", "b", "up")]).outcome, "fail")

    def test_other_jobs_do_not_count(self):
        e = self.prom([Target("svc", "a:1", "up"), Target("other", "b:1", "down")])
        self.assertEqual(e.outcome, "pass")

    def test_source_error_is_unknown(self):
        e = self.prom(SourceError("prom: HTTP 503"))
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("HTTP 503", e.text)

    def test_pending_prom_is_unknown(self):
        e = evaluate(self.probe, Reads(pending=frozenset({"prom"})))
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("deadline reached", e.text)


class HttpProbe(unittest.TestCase):
    url = "https://svc.example/health"

    def http(self, value):
        return evaluate({"kind": "http", "url": self.url}, Reads(http={self.url: value}))

    def test_below_500_passes_including_auth_and_not_found(self):
        for code in (200, 204, 301, 401, 403, 404, 499):
            with self.subTest(code):
                self.assertEqual(self.http(code).outcome, "pass")

    def test_500_and_above_fail(self):
        for code in (500, 502, 503, 599):
            with self.subTest(code):
                self.assertEqual(self.http(code).outcome, "fail")

    def test_untrusted_certificate_fails_and_says_so(self):
        e = self.http(CertError("x: bad cert"))
        self.assertEqual(e.outcome, "fail")
        self.assertIn("certificate not trusted", e.text)

    def test_other_source_errors_are_unknown(self):
        e = self.http(SourceError("timed out"))
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("timed out", e.text)

    def test_pending_url_is_unknown(self):
        e = evaluate({"kind": "http", "url": self.url}, Reads(pending=frozenset({self.url})))
        self.assertEqual(e.outcome, "unknown")
        self.assertIn("deadline reached", e.text)


class EvidenceShape(unittest.TestCase):
    def test_defaults(self):
        e = Evidence("pass", "t")
        self.assertEqual((e.ref, e.goal, e.milestone), (None, None, None))

    def test_unknown_kind_is_refused(self):
        with self.assertRaises(ValueError):
            evaluate({"kind": "bogus"}, Reads())


class Derive(unittest.TestCase):
    def test_no_unknown(self):
        self.assertEqual(derive(["pass"]), "done")
        self.assertEqual(derive(["pass", "pass"]), "done")
        self.assertEqual(derive(["fail"]), "missing")
        self.assertEqual(derive(["fail", "fail"]), "missing")
        self.assertEqual(derive(["part"]), "partial")
        self.assertEqual(derive(["pass", "fail"]), "partial")
        self.assertEqual(derive(["pass", "part"]), "partial")
        self.assertEqual(derive(["fail", "part"]), "partial")

    def test_named_unknown_cases(self):
        self.assertEqual(derive(["fail", "unknown"]), "unknown")
        self.assertEqual(derive(["pass", "unknown"]), "unknown")
        self.assertEqual(derive(["pass", "fail", "unknown"]), "partial")
        self.assertEqual(derive(["unknown"]), "unknown")
        self.assertEqual(derive(["part", "unknown"]), "partial")

    def test_empty_is_unknown(self):
        self.assertEqual(derive([]), "unknown")

    def test_matches_the_rule_every_way_of_resolving_the_unknowns(self):
        for size in range(1, 6):
            for combo in itertools.product(["pass", "part", "fail", "unknown"], repeat=size):
                with self.subTest(combo=combo):
                    got = derive(list(combo))
                    slots = [i for i, o in enumerate(combo) if o == "unknown"]
                    resolved = set()
                    for fill in itertools.product(["pass", "part", "fail"], repeat=len(slots)):
                        trial = list(combo)
                        for i, o in zip(slots, fill):
                            trial[i] = o
                        resolved.add(derive(trial))
                    if "unknown" in combo:
                        self.assertNotEqual(got, "done")
                    expected = resolved.pop() if len(resolved) == 1 else "unknown"
                    self.assertEqual(got, expected)


class Roll(unittest.TestCase):
    def test_statuses_map_to_outcomes(self):
        self.assertEqual(roll(["done", "done"]), "done")
        self.assertEqual(roll(["missing", "missing"]), "missing")
        self.assertEqual(roll(["done", "missing"]), "partial")
        self.assertEqual(roll(["partial"]), "partial")
        self.assertEqual(roll(["done", "partial"]), "partial")

    def test_unknown_never_counts_as_done(self):
        self.assertEqual(roll(["done", "unknown"]), "unknown")
        self.assertEqual(roll(["missing", "unknown"]), "unknown")
        self.assertEqual(roll(["done", "missing", "unknown"]), "partial")
        self.assertEqual(roll(["partial", "unknown"]), "partial")
        self.assertEqual(roll(["unknown"]), "unknown")

    def test_empty_is_unknown(self):
        self.assertEqual(roll([]), "unknown")


if __name__ == "__main__":
    unittest.main()
