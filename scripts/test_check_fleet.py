"""check_fleet.py: the map's rows, what a repo calls, and how far behind its pin is. No network."""
import io
import sys
import unittest
import urllib.error
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_fleet  # noqa: E402

SHA = {n: str(n) * 40 for n in range(4)}
RELEASES = [("v1.3.0", SHA[0]), ("v1.4.0", SHA[1]), ("v1.5.0", SHA[2])]
MAP = "# Map\n\n## Repos\n\n| Repo | Kind |\n|---|---|\n| **argus-a** | service |\n| **b** | UI |\n\n## Need it?\n\n| **not-a-repo** | x |\n"


def flow(*uses: str) -> dict[str, str]:
    return {"ci.yml": "jobs:\n" + "".join(f"  j{i}:\n    uses: {u}\n" for i, u in enumerate(uses))}


def call(name: str, sha: str) -> str:
    return f"smk762/argus-ci/.github/workflows/{name}@{sha} # v1"


class Fleet(unittest.TestCase):
    def test_only_the_repos_table_is_read(self):
        self.assertEqual(check_fleet.repos(MAP), ["argus-a", "b"])

    def test_repos_heading_edge_cases(self):
        # Heading on line 1 with no preceding newline.
        first_line = "## Repos\n\n| Repo |\n|---|\n| **argus-a** | svc |\n\n## Other\n| **nope** | x |\n"
        self.assertEqual(check_fleet.repos(first_line), ["argus-a"])
        # Missing "## Repos" section raises instead of falling back to the whole document.
        no_section = "# Map\n\n## Overview\n\n| **not-a-repo** | x |\n"
        with self.assertRaises(ValueError):
            check_fleet.repos(no_section)
        # Similar prefix headings must not match "## Repos".
        similar = (
            "# Map\n\n## Repository Notes\n\n| **wrong** | x |\n\n"
            "## Repos-archived\n\n| **old** | x |\n\n"
            "## Repos\n\n| **real** | svc |\n"
        )
        self.assertEqual(check_fleet.repos(similar), ["real"])

    def test_missing_callers(self):
        both = flow(call("suite-check.yml", SHA[2]), call("suite-rules.yml", SHA[2]))
        self.assertEqual(check_fleet.problems(["pyproject.toml"], both, RELEASES), [])
        self.assertEqual(check_fleet.problems(["compose.gpu.yaml"], flow(), RELEASES),
                         ["doesn't call suite-check.yml", "doesn't call suite-rules.yml"])
        # A docs repo needs only suite-check; a compose file in a fixture or a template is not the repo's own.
        only = flow(call("suite-check.yml", SHA[2]))
        self.assertEqual(check_fleet.problems(["README.md", "tests/compose.yaml", "template/pyproject.toml"], only, RELEASES), [])
        # A comment that shows a caller is not one.
        commented = {"ci.yml": "# uses: " + call("suite-check.yml", SHA[2]) + "\njobs: {}\n"}
        self.assertEqual(check_fleet.problems([], commented, RELEASES), ["doesn't call suite-check.yml"])

    def test_a_pin_may_be_one_release_behind(self):
        def found(sha: str) -> list[str]:
            return check_fleet.problems([], flow(call("suite-check.yml", sha)), RELEASES)

        self.assertEqual(found(SHA[1]), [])
        self.assertIn("2 releases behind v1.5.0", found(SHA[0])[0])
        self.assertIn("no argus-ci release", found(SHA[3])[0])
        self.assertIn("no argus-ci release", found("v1")[0])

    def test_argus_ci_calls_its_own_working_copy(self):
        self.assertEqual(check_fleet.problems([], flow("./.github/workflows/suite-check.yml"), RELEASES), [])

    def run_main(self, reads: dict) -> tuple[int, str]:
        def read(name):
            if isinstance(reads[name], Exception):
                raise reads[name]
            return reads[name]

        out = io.StringIO()
        with mock.patch.object(check_fleet, "read_repo", read), mock.patch.object(check_fleet, "release_tags", lambda: RELEASES), \
                mock.patch.object(check_fleet, "_fetch", lambda url: MAP.encode()), redirect_stdout(out):
            return check_fleet.main([]), out.getvalue()

    def test_an_unreadable_repo_is_named_and_an_api_error_is_not_a_pass(self):
        good = ([], flow(call("suite-check.yml", SHA[2])))
        code, out = self.run_main({"argus-a": good, "b": None})
        self.assertEqual(code, 0)
        self.assertIn("can't read: b", out)
        self.assertEqual(self.run_main({"argus-a": good, "b": ([], flow())})[0], 1)
        self.assertEqual(self.run_main({"argus-a": good, "b": urllib.error.URLError("down")})[0], 2)

    def test_all_unreadable_repos_fails_with_error(self):
        code, out = self.run_main({"argus-a": None, "b": None})
        self.assertEqual(code, 2)
        self.assertIn("::error::Not checked, this token can't read: argus-a, b", out)


if __name__ == "__main__":
    unittest.main()
