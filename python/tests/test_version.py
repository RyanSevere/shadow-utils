"""The two package manifests carry one version, and the three LICENSE files agree.

Reads the manifests from disk. It does not check shadow_utils.__version__, which
may come from a different installed copy.
"""

import json
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


class VersionAgreement(unittest.TestCase):
    def test_manifest_versions_agree(self) -> None:
        with (ROOT / "python" / "pyproject.toml").open("rb") as handle:
            python_version = tomllib.load(handle)["project"]["version"]
        with (ROOT / "typescript" / "package.json").open("rb") as handle:
            typescript_version = json.load(handle)["version"]
        self.assertEqual(python_version, typescript_version)

    def test_license_copies_are_identical(self) -> None:
        root_text = (ROOT / "LICENSE").read_bytes()
        self.assertEqual(root_text, (ROOT / "python" / "LICENSE").read_bytes())
        self.assertEqual(root_text, (ROOT / "typescript" / "LICENSE").read_bytes())


if __name__ == "__main__":
    unittest.main()
