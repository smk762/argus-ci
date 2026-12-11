"""check_dockerfile_user.py: the final stage is not root (argus-assay#87, argus-cull#157)."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_dockerfile_user import _logical, final_user, main, problems_text, problems_tree, runs_as_root  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "dockerfile-user"


class FinalStage(unittest.TestCase):
    def test_assay_87_and_cull_157_before_fail_and_after_pass(self):
        for name in ("argus-assay-87", "argus-cull-157"):
            before = FIXTURES / f"{name}-before.Dockerfile"
            after = FIXTURES / f"{name}-after.Dockerfile"
            missed = problems_text(before.read_text(encoding="utf-8"), before.name)
            self.assertEqual(len(missed), 1, missed)
            self.assertIn("no USER", missed[0])
            self.assertEqual(problems_text(after.read_text(encoding="utf-8"), after.name), [])
            self.assertEqual(final_user(after.read_text(encoding="utf-8"))[0], "node")

    def test_user_root_and_uid_0_fail_and_a_uid_passes(self):
        self.assertTrue(runs_as_root(None))
        self.assertTrue(runs_as_root("root"))
        self.assertTrue(runs_as_root("0:0"))
        self.assertTrue(runs_as_root("root:root"))
        self.assertFalse(runs_as_root("1000:1000"))
        self.assertFalse(runs_as_root("node"))
        self.assertTrue(problems_text("FROM python:3.12-slim\nUSER root\n", "D"))
        self.assertEqual(problems_text("FROM python:3.12-slim\nUSER 1000:1000\n", "D"), [])

    def test_official_postgres_is_not_treated_as_root(self):
        # argus-realms db/Dockerfile on dev: FROM postgres:16-bookworm, no USER. The official
        # image runs as postgres. A later USER root still fails, and a non-library copy does not pass.
        text = (FIXTURES / "argus-realms-db.Dockerfile").read_text(encoding="utf-8")
        self.assertEqual(final_user(text)[0], "postgres")
        self.assertEqual(problems_text(text, "db/Dockerfile"), [])
        self.assertEqual(final_user("FROM docker.io/library/postgres:16-bookworm\n")[0], "postgres")
        self.assertTrue(problems_text("FROM postgres:16-bookworm\nUSER root\n", "D"))
        self.assertTrue(problems_text("FROM ghcr.io/example/postgres:16\n", "D"))

    def test_a_user_before_an_external_from_does_not_count(self):
        text = "FROM node:22-alpine AS build\nUSER node\nFROM node:22-alpine\nCMD [\"npm\", \"start\"]\n"
        self.assertIsNone(final_user(text)[0])
        self.assertTrue(problems_text(text, "D"))

    def test_a_later_stage_keeps_the_user_of_the_stage_it_froms(self):
        # argus-forge's final stage is `FROM runtime-base` after runtime-base's `USER forge`.
        text = (
            "FROM python:3.11-slim AS runtime-base\nUSER forge\n"
            "FROM runtime-base AS train\nUSER root\nUSER forge\n"
            "FROM runtime-base AS runtime\nCMD [\"forge\"]\n"
        )
        self.assertEqual(final_user(text)[0], "forge")
        self.assertEqual(problems_text(text, "D"), [])

    def test_a_shell_from_inside_run_is_not_a_stage(self):
        # argus-echo engines/qwen: USER echo, then a continued RUN whose shell line starts with `from`.
        text = (
            "FROM python:3.12-slim\nUSER echo\n"
            "RUN python -c 'import qwen_tts; \\\nfrom qwen_tts import Qwen3TTSModel'\n"
            "CMD [\"echo\"]\n"
        )
        self.assertEqual(final_user(text)[0], "echo")
        joined = [line for _, line in _logical(text) if line.upper().startswith("RUN")]
        self.assertEqual(len(joined), 1)
        self.assertIn("from qwen_tts", joined[0])

    def test_a_comment_or_blank_line_inside_a_continuation_does_not_end_it(self):
        # Docker drops the comment and the blank line, so `USER app` is an argument to RUN, not an instruction.
        text = "FROM python:3.12-slim\nRUN apt-get install -y foo \\\n    # pin\n\n    USER app\nCMD [\"x\"]\n"
        self.assertIsNone(final_user(text)[0])
        self.assertTrue(problems_text(text, "D"))

    def test_uid_0_in_any_numeric_form_is_root(self):
        for user in ("00", "000", "+0", "-0", "-00", "-0:0", "00:1000"):
            self.assertTrue(runs_as_root(user), user)
        self.assertFalse(runs_as_root("01000"))

    def test_a_registry_port_is_not_a_tag(self):
        # host `postgres` on port 5000 is not the official library image.
        self.assertIsNone(final_user("FROM postgres:5000/team/app:1.0\n")[0])
        self.assertIsNone(final_user("FROM postgres:5000/postgres\n")[0])
        self.assertEqual(final_user("FROM postgres:16@sha256:abc\n")[0], "postgres")

    def test_stage_names_are_case_insensitive(self):
        text = "FROM golang:1.23 AS Builder\nUSER app\nFROM builder\nCMD [\"x\"]\n"
        self.assertEqual(final_user(text)[0], "app")
        self.assertEqual(final_user("FROM python:3.12 AS base\nUSER app\nFROM BASE\n")[0], "app")

    def test_cli_on_the_fixtures_and_a_tree_skips_jinja_and_fixtures(self):
        before = FIXTURES / "argus-assay-87-before.Dockerfile"
        after = FIXTURES / "argus-assay-87-after.Dockerfile"
        self.assertEqual(main(["check", str(before)]), 1)
        self.assertEqual(main(["check", str(after)]), 0)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "Dockerfile").write_text("FROM python:3.12-slim\nUSER app\n")
            (root / "template").mkdir()
            (root / "template" / "Dockerfile.jinja").write_text("FROM python:[[ python_min ]]-slim\n")
            nested = root / "fixtures"
            nested.mkdir()
            (nested / "Dockerfile").write_text("FROM scratch\n")
            self.assertEqual(problems_tree(root), [])


if __name__ == "__main__":
    unittest.main()
