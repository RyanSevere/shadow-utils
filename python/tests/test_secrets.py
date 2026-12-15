#!/usr/bin/env python3
################################################################################
# File: test_secrets.py
# Path: {PROJECT_ROOT}/python/tests/test_secrets.py
# Created by: Ryan Severe
# Created: 2026-09-19
# Last Updated: 2026-09-19
# Description: Tests for the secrets resolver. Covers the six exit criteria in
#              the secrets contract in README.md - cache hit and miss, TTL
#              expiry, require() raising, the backend selector refusing env in
#              production, collision detection, and concurrent first fetch.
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


import os
import sys
import threading
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from shadow_utils import secrets  # noqa: E402


class CountingBackend:
    """Records every fetch so a test can prove how many actually happened."""

    def __init__(self, data=None, delay=0.0):
        self.data = data or {}
        self.delay = delay
        self.calls = []
        self._lock = threading.Lock()

    def __call__(self, path):
        with self._lock:
            self.calls.append(path)
        if self.delay:
            time.sleep(self.delay)
        return dict(self.data.get(path, {}))


class SecretsTestCase(unittest.TestCase):
    def setUp(self):
        secrets.reset()
        for name in ("SECRETS_BACKEND", "APP_ENV", "ENVIRONMENT"):
            os.environ.pop(name, None)

    def tearDown(self):
        secrets.reset()


class TestCache(SecretsTestCase):
    def test_miss_then_hit_fetches_once(self):
        backend = CountingBackend({"arr": {"SONARR": "a"}})
        secrets.configure(host="h", project_id="p", environment="dev",
                          ttl_seconds=60, backend=backend)

        self.assertEqual(secrets.get("arr", "SONARR"), "a")
        self.assertEqual(len(backend.calls), 1, "first read should fetch")

        self.assertEqual(secrets.get("arr", "SONARR"), "a")
        self.assertEqual(len(backend.calls), 1, "second read should be cached")

    def test_absent_key_returns_none_without_refetching(self):
        backend = CountingBackend({"arr": {"SONARR": "a"}})
        secrets.configure(host="h", project_id="p", environment="dev",
                          ttl_seconds=60, backend=backend)

        self.assertIsNone(secrets.get("arr", "NOPE"))
        self.assertEqual(len(backend.calls), 1)


class TestTTL(SecretsTestCase):
    def test_expiry_triggers_refetch(self):
        backend = CountingBackend({"arr": {"SONARR": "old"}})
        secrets.configure(host="h", project_id="p", environment="dev",
                          ttl_seconds=0.05, backend=backend)

        self.assertEqual(secrets.get("arr", "SONARR"), "old")
        backend.data["arr"]["SONARR"] = "rotated"

        # Still inside the TTL, so the rotation must not be visible yet.
        self.assertEqual(secrets.get("arr", "SONARR"), "old")
        self.assertEqual(len(backend.calls), 1)

        time.sleep(0.08)
        self.assertEqual(secrets.get("arr", "SONARR"), "rotated")
        self.assertEqual(len(backend.calls), 2)


class TestRequire(SecretsTestCase):
    def test_raises_on_absent_key(self):
        backend = CountingBackend({"arr": {"SONARR": "a"}})
        secrets.configure(host="h", project_id="p", environment="dev",
                          ttl_seconds=60, backend=backend)

        with self.assertRaises(secrets.SecretNotFound):
            secrets.require("arr", "MISSING")

    def test_raises_on_empty_value(self):
        # An empty secret is as dangerous as a missing one.
        backend = CountingBackend({"arr": {"SONARR": ""}})
        secrets.configure(host="h", project_id="p", environment="dev",
                          ttl_seconds=60, backend=backend)

        with self.assertRaises(secrets.SecretNotFound):
            secrets.require("arr", "SONARR")

    def test_returns_value_when_present(self):
        backend = CountingBackend({"arr": {"SONARR": "a"}})
        secrets.configure(host="h", project_id="p", environment="dev",
                          ttl_seconds=60, backend=backend)

        self.assertEqual(secrets.require("arr", "SONARR"), "a")


class TestBackendSelector(SecretsTestCase):
    def test_env_backend_refused_in_production(self):
        with self.assertRaises(secrets.ConfigurationError):
            secrets.configure(host="h", project_id="p", environment="production",
                              ttl_seconds=60, backend="env")

    def test_env_backend_allowed_outside_production(self):
        os.environ["ARR__SONARR"] = "from-env"
        try:
            secrets.configure(host="h", project_id="p", environment="dev",
                              ttl_seconds=60, backend="env")
            self.assertEqual(secrets.get("arr", "SONARR"), "from-env")
        finally:
            os.environ.pop("ARR__SONARR", None)

    def test_backend_has_no_default(self):
        with self.assertRaises(TypeError):
            secrets.configure(host="h", project_id="p", environment="dev", ttl_seconds=60)

    def test_unknown_backend_name_refused(self):
        with self.assertRaises(secrets.ConfigurationError):
            secrets.configure(host="h", project_id="p", environment="dev",
                              ttl_seconds=60, backend="wishful")

    def test_use_before_configure_raises(self):
        with self.assertRaises(secrets.ConfigurationError):
            secrets.get("arr", "SONARR")


class TestCollision(SecretsTestCase):
    def test_same_key_from_two_paths_raises(self):
        backend = CountingBackend({
            "arr": {"API_KEY": "one"},
            "media": {"API_KEY": "two"},
        })
        secrets.configure(host="h", project_id="p", environment="dev",
                          ttl_seconds=60, backend=backend)

        self.assertEqual(secrets.get("arr", "API_KEY"), "one")
        with self.assertRaises(secrets.CollisionError) as ctx:
            secrets.get("media", "API_KEY")

        message = str(ctx.exception)
        self.assertIn("arr", message)
        self.assertIn("media", message)
        self.assertIn("API_KEY", message)

    def test_distinct_keys_across_paths_are_fine(self):
        backend = CountingBackend({
            "arr": {"SONARR": "a"},
            "media": {"PLEX": "b"},
        })
        secrets.configure(host="h", project_id="p", environment="dev",
                          ttl_seconds=60, backend=backend)

        self.assertEqual(secrets.get("arr", "SONARR"), "a")
        self.assertEqual(secrets.get("media", "PLEX"), "b")


class TestConcurrency(SecretsTestCase):
    def test_concurrent_first_fetch_does_not_double_fetch(self):
        backend = CountingBackend({"arr": {"SONARR": "a"}}, delay=0.05)
        secrets.configure(host="h", project_id="p", environment="dev",
                          ttl_seconds=60, backend=backend)

        results = []
        barrier = threading.Barrier(8)

        def worker():
            barrier.wait()
            results.append(secrets.get("arr", "SONARR"))

        threads = [threading.Thread(target=worker) for _ in range(8)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(results, ["a"] * 8)
        self.assertEqual(len(backend.calls), 1,
                         f"cold cache should fetch once, fetched {len(backend.calls)} times")


class TestGetAll(SecretsTestCase):
    def test_returns_a_copy(self):
        backend = CountingBackend({"arr": {"SONARR": "a"}})
        secrets.configure(host="h", project_id="p", environment="dev",
                          ttl_seconds=60, backend=backend)

        first = secrets.get_all("arr")
        first["SONARR"] = "mutated"
        self.assertEqual(secrets.get("arr", "SONARR"), "a",
                         "caller mutation must not reach the cache")


if __name__ == "__main__":
    unittest.main()
