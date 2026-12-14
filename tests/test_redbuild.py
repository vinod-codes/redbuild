"""Tests for redbuild — run with: python3 -m unittest discover -s tests -v"""

import os
import subprocess
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import redbuild

SAMPLES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "samples"
)

# sample file -> expected pattern id
EXPECTED = {
    "npm-dependency-failure.log": "npm-dependency-conflict",
    "pip-install-failure.log": "pip-install-failure",
    "docker-build-failure.log": "docker-build-failure",
    "terraform-init-failure.log": "terraform-init-failure",
    "terraform-plan-error.log": "terraform-plan-error",
    "pytest-failure.log": "pytest-failure",
    "missing-env-var.log": "missing-env-var",
    "permission-denied.log": "permission-denied",
    "disk-full.log": "disk-full",
    "port-in-use.log": "port-in-use",
    "module-not-found.log": "module-not-found",
    "command-not-found.log": "command-not-found",
}


class TestParser(unittest.TestCase):
    def test_every_sample_is_diagnosed_correctly(self):
        for filename, pattern_id in EXPECTED.items():
            with self.subTest(sample=filename):
                with open(os.path.join(SAMPLES_DIR, filename)) as f:
                    result = redbuild.explain(f.read())
                self.assertTrue(result["recognised"], filename)
                self.assertEqual(result["pattern_id"], pattern_id, filename)
                self.assertTrue(result["fix_command"], filename)

    def test_pytest_extracts_file_and_line(self):
        with open(os.path.join(SAMPLES_DIR, "pytest-failure.log")) as f:
            result = redbuild.explain(f.read())
        self.assertIn("tests/test_auth.py:42", result["detail"])

    def test_missing_env_var_names_the_variable(self):
        with open(os.path.join(SAMPLES_DIR, "missing-env-var.log")) as f:
            result = redbuild.explain(f.read())
        self.assertIn("DATABASE_URL", result["detail"])

    def test_port_in_use_names_the_port(self):
        with open(os.path.join(SAMPLES_DIR, "port-in-use.log")) as f:
            result = redbuild.explain(f.read())
        self.assertIn("8000", result["detail"])

    def test_unknown_log_is_not_guessed(self):
        result = redbuild.explain(
            "some random output\nfrobnicate the wobble\n"
            "everything looks fine here, honestly\n"
        )
        self.assertFalse(result["recognised"])
        self.assertIsNone(result["pattern_id"])
        self.assertIn("Not recognised", result["title"])
        self.assertIn("will not guess", result["diagnosis"])

    def test_empty_log_is_not_guessed(self):
        result = redbuild.explain("   \n")
        self.assertFalse(result["recognised"])

    def test_disk_full_beats_docker_wrapper(self):
        # A disk-full failure wrapped inside a docker build must be
        # diagnosed as disk-full (the root cause), not as a docker error.
        with open(os.path.join(SAMPLES_DIR, "disk-full.log")) as f:
            result = redbuild.explain(f.read())
        self.assertEqual(result["pattern_id"], "disk-full")

    def test_pattern_count_matches_library(self):
        self.assertEqual(len(redbuild.PATTERNS), len(EXPECTED))

    def test_every_pattern_has_fix_command(self):
        for p in redbuild.PATTERNS:
            self.assertTrue(p["fix_command"], p["id"])
            self.assertTrue(p["diagnosis"], p["id"])


class TestCLI(unittest.TestCase):
    def _run_cli(self, *args, **kwargs):
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        return subprocess.run(
            [sys.executable, os.path.join(root, "redbuild.py"), *args],
            capture_output=True, text=True, **kwargs,
        )

    def test_cli_diagnoses_a_sample(self):
        proc = self._run_cli(os.path.join(SAMPLES_DIR, "pytest-failure.log"))
        self.assertEqual(proc.returncode, 0)
        self.assertIn("A test failed (pytest)", proc.stdout)
        self.assertIn("tests/test_auth.py:42", proc.stdout)

    def test_cli_unknown_log_exits_2(self):
        proc = self._run_cli(input="nothing recognisable here\n")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("Not recognised", proc.stdout)

    def test_cli_list_patterns(self):
        proc = self._run_cli("--list-patterns")
        self.assertEqual(proc.returncode, 0)
        self.assertIn("12 patterns.", proc.stdout)


if __name__ == "__main__":
    unittest.main()
