"""check_dockerfile_user.py: the final stage is not root (argus-assay#87, argus-cull#157)."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_dockerfile_user import (  # noqa: E402
    _logical, created_users, final_user, main, problems_text, problems_tree, runs_as_root,
)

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

    def test_official_postgres_is_an_explicit_nonroot_allowlist(self):
        # argus-realms db/Dockerfile on dev: FROM postgres:16-bookworm, no USER. The official image
        # starts as root and its entrypoint drops to postgres; `_NONROOT_OFFICIAL` is the allowlist
        # that credits that drop. A later USER root still fails, and a non-library copy does not pass.
        text = (FIXTURES / "argus-realms-db.Dockerfile").read_text(encoding="utf-8")
        self.assertEqual(final_user(text)[0], "postgres")
        self.assertEqual(problems_text(text, "db/Dockerfile"), [])
        self.assertEqual(final_user("FROM docker.io/library/postgres:16-bookworm\n")[0], "postgres")
        self.assertTrue(problems_text("FROM postgres:16-bookworm\nUSER root\n", "D"))
        self.assertTrue(problems_text("FROM ghcr.io/example/postgres:16\n", "D"))
        src = Path(__file__).resolve().parent.joinpath("check_dockerfile_user.py").read_text(encoding="utf-8")
        self.assertIn("entrypoint drops to", src)

    def test_postgres_allowlist_docstring_says_the_image_starts_as_root(self):
        src = Path(__file__).resolve().parent.joinpath("check_dockerfile_user.py").read_text(encoding="utf-8")
        self.assertIn("starts as root", src)
        self.assertIn("entrypoint drops to", src)

    def test_a_user_before_an_external_from_does_not_count(self):
        text = "FROM node:22-alpine AS build\nUSER node\nFROM node:22-alpine\nCMD [\"npm\", \"start\"]\n"
        self.assertIsNone(final_user(text)[0])
        self.assertTrue(problems_text(text, "D"))

    def test_a_later_stage_keeps_the_user_of_the_stage_it_froms(self):
        # argus-forge's final stage is `FROM runtime-base` after runtime-base's `USER forge`.
        # The useradd is in runtime-base, which the final stage FROMs, so the account is in the image.
        text = (
            "FROM python:3.11-slim AS runtime-base\n"
            "RUN useradd --uid 1000 --shell /usr/sbin/nologin forge\nUSER forge\n"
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

    def test_a_useradd_uid_is_expanded_from_arg_and_env(self):
        for name in ("useradd-uid-arg-0", "useradd-uid-arg-1000"):
            text = (FIXTURES / f"{name}.Dockerfile").read_text(encoding="utf-8")
            found = problems_text(text, name)
            self.assertEqual(["created with uid 0" in p for p in found], [True] if name.endswith("-0") else [], found)

        def check(run: str, args: str = "ARG APP_UID=0\n") -> list[str]:
            return problems_text(f"FROM debian:12\n{args}{run}\nUSER app\n", "D")

        self.assertTrue(check("RUN useradd --uid=${APP_UID} app"))
        self.assertTrue(check("RUN useradd -u ${APP_UID:-1000} app"))
        self.assertTrue(check('RUN ["sh", "-c", "useradd -u $APP_UID app"]'))
        self.assertTrue(check("RUN useradd -u $APP_UID app", "ENV APP_UID=0\n"))
        self.assertTrue(check("RUN useradd -u ${NOPE:-0} app"))
        self.assertEqual(check("RUN APP_UID=1000; useradd -u $APP_UID app"), [])  # the shell's own value wins
        self.assertEqual(check("RUN useradd -u $APP_UID app", "ARG APP_UID\n"), [])
        # An ARG set after the RUN is not in its scope.
        self.assertEqual(check("RUN useradd -u $APP_UID app\nARG APP_UID=0", "ARG APP_UID=1000\n"), [])

    def test_a_username_given_as_a_variable_is_expanded(self):
        text = "FROM debian:12\nARG APP=app\nRUN useradd -u 1000 \"$APP\"\nUSER $APP\n"
        self.assertEqual(problems_text(text, "D"), [])
        self.assertTrue(problems_text(text.replace("USER $APP", "USER other"), "D"))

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
        text = "FROM golang:1.23 AS Builder\nRUN useradd -u 1000 app\nUSER app\nFROM builder\nCMD [\"x\"]\n"
        self.assertEqual(final_user(text)[0], "app")
        self.assertEqual(problems_text(text, "D"), [])
        self.assertEqual(
            final_user("FROM python:3.12 AS base\nRUN useradd -u 1000 app\nUSER app\nFROM BASE\n")[0], "app")

    def test_cli_on_the_fixtures_and_a_tree_skips_jinja_and_fixtures(self):
        before = FIXTURES / "argus-assay-87-before.Dockerfile"
        after = FIXTURES / "argus-assay-87-after.Dockerfile"
        self.assertEqual(main(["check", str(before)]), 1)
        self.assertEqual(main(["check", str(after)]), 0)
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "Dockerfile").write_text("FROM python:3.12-slim\nUSER 1000\n")
            (root / "template").mkdir()
            (root / "template" / "Dockerfile.jinja").write_text("FROM python:[[ python_min ]]-slim\n")
            nested = root / "fixtures"
            nested.mkdir()
            (nested / "Dockerfile").write_text("FROM scratch\n")
            self.assertEqual(problems_tree(root), [])


class PastMistakes(unittest.TestCase):
    """The parser gaps suite repos kept patching locally, as fixtures."""

    def test_every_fail_fixture_fails_and_every_pass_fixture_passes(self):
        fails = sorted(FIXTURES.glob("fail-*.Dockerfile"))
        passes = sorted(FIXTURES.glob("pass-*.Dockerfile"))
        self.assertEqual(len(fails), 10, [p.name for p in fails])
        self.assertEqual(len(passes), 13, [p.name for p in passes])
        for path in fails:
            found = problems_text(path.read_text(encoding="utf-8"), path.name)
            self.assertEqual(len(found), 1, (path.name, found))
        for path in passes:
            text = path.read_text(encoding="utf-8")
            self.assertEqual(problems_text(text, path.name), [], path.name)

    def test_crlf_fixture_is_actually_crlf_and_joins_useradd(self):
        path = FIXTURES / "pass-crlf.Dockerfile"
        raw = path.read_bytes()
        self.assertIn(b"\r\n", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        text = path.read_text(encoding="utf-8")
        runs = [line for _, line in _logical(text) if line.upper().startswith("RUN")]
        self.assertEqual(runs[0], "RUN useradd    --uid 1000 echo")
        self.assertEqual(runs[1], "RUN a    && b")
        self.assertEqual(final_user(text)[0], "echo")

    def test_atlas_builder_user_and_a_return_to_root(self):
        builder = (FIXTURES / "fail-atlas-builder-user.Dockerfile").read_text(encoding="utf-8")
        self.assertIsNone(final_user(builder)[0])
        self.assertIn("no USER", problems_text(builder, "D")[0])
        back = (FIXTURES / "fail-atlas-back-to-root.Dockerfile").read_text(encoding="utf-8")
        self.assertEqual(final_user(back)[0], "root")
        self.assertIn("USER root", problems_text(back, "D")[0])

    def test_a_comment_or_label_does_not_create_the_user(self):
        for name in ("fail-comment-useradd.Dockerfile", "fail-label-useradd.Dockerfile"):
            text = (FIXTURES / name).read_text(encoding="utf-8")
            self.assertEqual(final_user(text)[0], "proof")
            self.assertIn("not created", problems_text(text, name)[0])

    def test_options_count_on_either_side_of_the_username(self):
        # #132: checked against shadow useradd (node:26-slim), Debian adduser and BusyBox adduser (node:22-alpine).
        for command in (
            "useradd --uid 1000 proof", "useradd --uid=1000 proof", "useradd -u 1000 proof", "useradd -u1000 proof",
            "useradd -mu 1000 proof", "useradd --uid 1000 proof --shell /bin/sh", "useradd proof -m -u 1000",
            "useradd --ui 1000 proof --she /bin/sh", "useradd --uid 1000 -- proof",
            "adduser proof -D -u 1000 -s /bin/sh", "adduser -D --ui 1000 proof",
            "adduser --system --uid 1000 proof --shell /bin/sh",
        ):
            with self.subTest(command=command):
                self.assertEqual(created_users("RUN " + command), [("proof", "1000")])

    def test_a_command_the_tool_refuses_or_that_names_another_user_creates_nothing(self):
        for command in (
            "useradd --u 1000 proof",  # --uid or --user-group: useradd refuses it
            "useradd proof extra", "useradd --uid 1000 --comment proof", "useradd proof --shell",
            "useradd -- proof --uid 1000", "adduser proof wheel",  # adds an existing user to a group
        ):
            with self.subTest(command=command):
                self.assertEqual(created_users("RUN " + command), [])
        self.assertEqual(created_users("RUN useradd other --comment proof"), [("other", None)])

    def test_uid_zero_after_the_username_or_abbreviated_is_root(self):
        for command in ("useradd proof --uid 0", "useradd proof -ou0", "useradd --ui 0 proof"):
            with self.subTest(command=command):
                self.assertIn("uid 0", problems_text(f"FROM debian\nRUN {command}\nUSER proof\n", "D")[0])

    def test_a_builder_stage_useradd_does_not_create_the_final_user(self):
        text = (FIXTURES / "fail-builder-useradd.Dockerfile").read_text(encoding="utf-8")
        self.assertEqual(final_user(text)[0], "proof")
        self.assertIn("not created", problems_text(text, "D")[0])

    def test_uid_zero_under_another_name_is_root(self):
        text = (FIXTURES / "fail-uid-zero.Dockerfile").read_text(encoding="utf-8")
        self.assertIn("uid 0", problems_text(text, "D")[0])
        for instruction in ("RUN useradd --uid=0 proof", "RUN useradd -u 0 proof", "RUN useradd --uid 00 proof"):
            self.assertIn("uid 0", problems_text(
                "FROM python:3.11-slim\n" + instruction + "\nUSER proof\n", instruction)[0])

    def test_a_chained_run_and_a_quoted_and_still_create_the_user(self):
        chained = (FIXTURES / "pass-chained.Dockerfile").read_text(encoding="utf-8")
        self.assertEqual(problems_text(chained, "D"), [])
        quoted = "FROM python:3.11-slim\nRUN python -c 'print(\"&&\")' && useradd -u 1000 proof\nUSER proof\n"
        self.assertEqual(created_users(quoted.splitlines()[1]), [("proof", "1000")])
        self.assertEqual(problems_text(quoted, "D"), [])

    def test_official_node_needs_no_useradd_and_another_registry_does_not_count(self):
        text = (FIXTURES / "pass-official-node.Dockerfile").read_text(encoding="utf-8")
        self.assertEqual(problems_text(text, "D"), [])
        self.assertEqual(problems_text("FROM docker.io/library/node:22-alpine\nUSER node\n", "D"), [])
        mirror = problems_text("FROM ghcr.io/example/node:22\nUSER node\n", "D")
        self.assertEqual(len(mirror), 1)
        self.assertIn("not created", mirror[0])

    def test_other_uids_system_users_and_adduser_pass(self):
        for name in ("pass-uid-8120.Dockerfile", "pass-uid-10001.Dockerfile",
                     "pass-system-no-uid.Dockerfile", "pass-adduser.Dockerfile"):
            text = (FIXTURES / name).read_text(encoding="utf-8")
            self.assertEqual(problems_text(text, name), [], name)

    def test_a_hash_inside_quotes_and_a_json_run_and_a_mount_flag(self):
        quoted = 'FROM python:3.11-slim\nRUN useradd --comment "# not a comment" -u 1000 proof\nUSER proof\n'
        self.assertEqual(problems_text(quoted, "D"), [])
        json_run = 'FROM python:3.11-slim\nRUN ["useradd", "--uid", "1000", "proof"]\nUSER proof\n'
        self.assertEqual(created_users(json_run.splitlines()[1]), [("proof", "1000")])
        self.assertEqual(problems_text(json_run, "D"), [])
        mounted = ("FROM python:3.11-slim\n"
                   "RUN --mount=type=cache,target=/root/.cache useradd -u 1000 proof\nUSER proof\n")
        self.assertEqual(problems_text(mounted, "D"), [])

    def test_a_quoted_user_and_a_user_from_a_variable_are_read_as_docker_reads_them(self):
        # #108: quotes are removed and $VAR / ${VAR} expand from ARG and ENV defaults.
        for text in ('FROM debian\nUSER "0"\n', "FROM debian\nUSER 'root'\n", "FROM debian\nUSER \"0:0\"\n",
                     "FROM debian\nARG UID=0\nUSER ${UID}\n", "FROM debian\nARG UID=0\nUSER $UID\n",
                     "FROM debian\nENV UID=0\nUSER $UID\n", "ARG UID=0\nFROM debian\nARG UID\nUSER ${UID}\n",
                     "FROM debian\nARG UID=0\nUSER ${UID:-1000}\n"):
            with self.subTest(text=text):
                self.assertIn("runs as root", " ".join(problems_text(text, "D")))
        for text in ('FROM debian\nUSER "1000"\n', "FROM debian\nARG UID=1000\nUSER ${UID}\n",
                     'FROM debian\nRUN useradd --uid 1000 app\nUSER "app"\n',
                     "ARG UID=1000\nFROM debian\nARG UID\nUSER ${UID}:${UID}\n",
                     "FROM debian AS base\nENV APP_UID=1000\nFROM base\nUSER ${APP_UID}\n",
                     "FROM debian\nENV APP_UID 1000\nUSER $APP_UID\n", "FROM debian\nUSER ${UID:-1000}\n"):
            with self.subTest(text=text):
                self.assertEqual(problems_text(text, "D"), [])

    def test_a_user_variable_with_no_default_fails(self):
        # A build arg can be anything; an ARG with no default, or a global ARG the stage does not declare again.
        for text in ("FROM debian\nARG UID\nUSER ${UID}\n", "ARG UID=1000\nFROM debian\nUSER ${UID}\n",
                     "FROM debian\nUSER $NOWHERE\n"):
            with self.subTest(text=text):
                found = problems_text(text, "D")
                self.assertEqual(len(found), 1, found)
                self.assertIn("has no default", found[0])

    def test_an_echo_after_a_crlf_run_is_still_the_user(self):
        # The continuation is joined, so `USER echo` is not swallowed into the RUN.
        text = "FROM python:3.12-slim\r\nRUN useradd -u 1000 echo\r\nRUN a \\\r\n  && b\r\nUSER echo\r\n"
        self.assertEqual(final_user(text)[0], "echo")
        self.assertEqual(problems_text(text, "D"), [])
        joined = [line for _, line in _logical(text) if line.upper().startswith("RUN")]
        self.assertEqual(joined[1], "RUN a    && b")

    def test_lone_cr_is_not_a_line_break(self):
        text = "FROM python:3.12-slim\nRUN true \rUSER app\n"
        self.assertIsNone(final_user(text)[0])
        found = problems_text(text, "D")
        self.assertEqual(len(found), 1, found)
        self.assertIn("no USER after its FROM", found[0])
        self.assertEqual(problems_text("FROM python:3.12-slim\r\nUSER 1000\r\n", "D"), [])

    def test_an_unreadable_dockerfile_is_a_problem_and_does_not_stop_the_scan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("a", "b", "z"):
                (root / name).mkdir()
            (root / "a" / "Dockerfile").symlink_to(root / "nowhere")
            os.mkfifo(root / "b" / "Dockerfile")  # reading one would block
            (root / "z" / "Dockerfile").write_text("FROM python:3.12-slim\n", encoding="utf-8")
            found = problems_tree(root)
            self.assertEqual(len(found), 3, found)
            self.assertIn("a/Dockerfile:1: cannot be read", found[0])
            self.assertIn("b/Dockerfile:1: cannot be read", found[1])
            self.assertIn("no USER", found[2])
            self.assertEqual(main(["check", tmp]), 1)

    def test_a_dockerfile_that_fails_to_open_is_a_problem(self):
        from unittest import mock

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "Dockerfile").write_text("FROM x\n", encoding="utf-8")
            with mock.patch.object(Path, "read_text", side_effect=PermissionError(13, "Permission denied")):
                found = problems_tree(Path(tmp))
            self.assertEqual(len(found), 1, found)
            self.assertIn("cannot be read: Permission denied", found[0])

    def test_backtick_escape_directive_is_honoured(self):
        swallowed = "# escape=`\nFROM python:3.12-slim\nRUN echo hi `\nUSER app\n"
        self.assertIsNone(final_user(swallowed)[0])
        self.assertIn("runs as root", " ".join(problems_text(swallowed, "D")))
        valid = "# escape=`\nFROM python:3.12-slim\nRUN useradd -u 1000 app `\n && echo ok\nUSER app\n"
        self.assertEqual(problems_text(valid, "D"), [])
        late = "\n# escape=`\nFROM python:3.12-slim\nRUN echo hi `\nUSER app\n"
        self.assertEqual(final_user(late)[0], "app")

    def test_assignments_keep_quoted_spaces_together(self):
        from check_dockerfile_user import _assignments

        self.assertEqual(_assignments('A=1 B="x y"'), [("A", "1"), ("B", '"x y"')])
        df = 'FROM debian\nENV LABEL="hello world" USER_NAME=app\nRUN useradd -u 1000 app\nUSER $USER_NAME\n'
        self.assertEqual(problems_text(df, "D"), [])

    def test_heredoc_bodies_are_not_parsed_as_instructions(self):
        for text in (
            "FROM python:3.12-slim\nRUN <<EOF\nUSER app\nEOF\n",
            "FROM python:3.12-slim\nCOPY <<'EOF' /etc/conf\nUSER 1000\nEOF\n",
            "FROM python:3.12-slim\nRUN <<-EOF\n\tUSER 1000\n\tEOF\n",
            "FROM python:3.12-slim\nCOPY <<A <<B /dst/\nUSER 1000\nA\nUSER 1001\nB\n",
        ):
            with self.subTest(text=text):
                self.assertIsNone(final_user(text)[0])
                found = problems_text(text, "D")
                self.assertEqual(len(found), 1, found)
                self.assertIn("no USER after its FROM", found[0])
        for text in (
            'FROM python:3.12-slim\nRUN echo "<<EOF"\nUSER 1000\n',
            "FROM python:3.12-slim\nRUN grep x <<<EOF\nUSER 1000\n",
        ):
            with self.subTest(text=text):
                self.assertEqual(problems_text(text, "D"), [])

    def test_multi_name_arg_is_not_legacy_env(self):
        text = "ARG UID=1000\nARG GID=1000\nFROM python:3.12-slim\nARG UID GID\nUSER ${UID}:${GID}\n"
        self.assertEqual(final_user(text)[0], "1000:1000")
        self.assertEqual(problems_text(text, "D"), [])
        missing = problems_text("FROM python:3.12-slim\nARG UID GID\nUSER $UID\n", "D")
        self.assertEqual(len(missing), 1, missing)
        self.assertIn("$UID", missing[0])
        self.assertNotIn("GID", missing[0])

    def test_from_image_expands_global_args(self):
        self.assertEqual(problems_text("ARG BASE=postgres:16-bookworm\nFROM ${BASE}\n", "D"), [])
        parent_stage = (
            "ARG STAGE=runtime\n"
            "FROM python:3.12-slim AS runtime\n"
            "RUN useradd -u 1000 app\n"
            "USER app\n"
            "FROM $STAGE AS final\n"
        )
        self.assertEqual(final_user(parent_stage)[0], "app")
        self.assertEqual(problems_text(parent_stage, "D"), [])
        unresolved = problems_text("ARG BASE\nFROM $BASE\n", "D")
        self.assertEqual(len(unresolved), 1, unresolved)
        self.assertIn("$BASE", unresolved[0])
        self.assertEqual(problems_text("ARG BASE\nFROM $BASE\nUSER 1000\n", "D"), [])

    def test_strip_run_flags_handles_tab_and_newline_separators(self):
        from check_dockerfile_user import _strip_run_flags

        for sep in ("\t", "\n"):
            with self.subTest(sep=repr(sep)):
                self.assertEqual(
                    _strip_run_flags(f"--mount=type=cache,target=/root{sep}useradd -u 1000 app"),
                    "useradd -u 1000 app",
                )
        df = "FROM python:3.12-slim\nRUN --mount=type=cache,target=/root\tuseradd -u 1000 app\nUSER app\n"
        self.assertEqual(problems_text(df, "D"), [])

    def test_exec_form_shell_c_splits_chained_useradd_commands(self):
        df_sh = (
            "FROM python:3.12-slim\n"
            'RUN ["sh", "-c", "useradd -u 1000 app && useradd -u 1001 other"]\n'
            "USER app\n"
        )
        df_bash = (
            "FROM python:3.12-slim\n"
            'RUN ["/bin/bash", "-lc", "apt-get update && useradd app"]\n'
            "USER app\n"
        )
        self.assertEqual(problems_text(df_sh, "D"), [])
        self.assertEqual(problems_text(df_bash, "D"), [])

    def test_backslash_escapes_keep_find_semicolons_and_quoted_operators_together(self):
        from check_dockerfile_user import _shell_parts
        self.assertEqual(_shell_parts(r"find . -exec chmod g+w {} \;"), [r"find . -exec chmod g+w {} \;"])
        self.assertEqual(_shell_parts(r'echo "a\"; b" && true'), [r'echo "a\"; b"', "true"])

    def test_shell_c_script_skips_long_options_containing_c(self):
        from check_dockerfile_user import _shell_c_script

        self.assertEqual(_shell_c_script(["bash", "--norc", "-c", "useradd app"]), "useradd app")
        self.assertEqual(_shell_c_script(["bash", "--rcfile", "/dev/null", "-lc", "id"]), "id")
        self.assertIsNone(_shell_c_script(["bash", "--norc", "script.sh"]))

    def test_expand_default_and_alternate_words_recursively(self):
        from check_dockerfile_user import _expand

        self.assertEqual(_expand("${A:-$B}", {"B": "app"}), ("app", None))
        self.assertEqual(_expand("${A:-$B}", {}), ("", "B"))
        self.assertEqual(_expand('${A:-"app"}', {}), ("app", None))
        self.assertEqual(_expand("${A:+$B}", {"A": "1", "B": "app"}), ("app", None))
        self.assertEqual(_expand("${A:+$B}", {"A": ""}), ("", None))
        df = (
            "FROM python:3.12-slim\n"
            "ARG FALLBACK=app\n"
            "ARG CUSTOM\n"
            "RUN useradd app\n"
            "USER ${CUSTOM:-$FALLBACK}\n"
        )
        self.assertEqual(final_user(df)[0], "app")
        self.assertEqual(problems_text(df, "D"), [])

    def test_every_default_form_is_read_as_docker_reads_it(self):
        from check_dockerfile_user import _expand

        unset, empty, full = {}, {"A": ""}, {"A": "app"}
        for word, want in (("${A-x}", ("x", "", "app")), ("${A:-x}", ("x", "x", "app")),
                           ("${A+x}", ("", "x", "x")), ("${A:+x}", ("", "", "x"))):
            for scope, value in zip((unset, empty, full), want, strict=True):
                with self.subTest(word=word, scope=scope):
                    self.assertEqual(_expand(word, scope), (value, None))
        self.assertEqual(_expand("${A?no user}", full), ("app", None))
        self.assertEqual(_expand("${A?no user}", empty), ("", None))
        self.assertEqual(_expand("${A?no user}", unset), ("", "A"))
        self.assertEqual(_expand("${A:?no user}", empty), ("", "A"))
        for user in ("${UID-0}", "${UID:+0}"):
            with self.subTest(user=user):
                text = f"FROM debian\n{'ARG UID=1000' if '+' in user else 'ARG UID'}\nUSER {user}\n"
                self.assertIn("runs as root", " ".join(problems_text(text, "D")))
        self.assertEqual(problems_text("FROM debian\nARG UID\nUSER ${UID-1000}\n", "D"), [])

    def test_an_expansion_docker_does_not_have_is_not_a_user(self):
        for user in ("${UID:=1000}", "${UID=1000}", "${UID%0}"):
            with self.subTest(user=user):
                found = problems_text(f"FROM debian\nARG UID=1000\nUSER {user}\n", "D")
                self.assertEqual(len(found), 1)
                self.assertIn(f"uses {user}, which has no default", found[0])

    def test_shell_form_sh_c_and_bracket_test_and_combined_o_flags(self):
        from check_dockerfile_user import _shell_c_script, created_users

        self.assertEqual(_shell_c_script(["bash", "-euo", "pipefail", "-c", "useradd app"]), "useradd app")
        self.assertEqual(_shell_c_script(["bash", "-O", "extglob", "-c", "useradd app"]), "useradd app")
        self.assertEqual(_shell_c_script(["sh", "+o", "errexit", "-c", "useradd app"]), "useradd app")
        self.assertEqual(created_users('RUN sh -c "useradd -u 1000 app"'), [("app", "1000")])
        self.assertEqual(created_users('RUN /bin/bash -euo pipefail -c "adduser app"'), [("app", None)])
        self.assertEqual(created_users("RUN [ -d /app ] && useradd app"), [("app", None)])
        self.assertEqual(created_users("RUN [ ! -e /etc/foo ] || adduser foo"), [("foo", None)])

    def test_add_heredoc_body_is_not_parsed_as_instructions(self):
        df = (
            "FROM python:3.12-slim\n"
            "ADD <<EOF /app/notes\n"
            "USER appuser\n"
            "EOF\n"
        )
        self.assertEqual(final_user(df)[0], None)
        self.assertTrue(problems_text(df, "D"))


    def test_code_honours_backslash_escapes_before_quotes(self):
        import check_dockerfile_user
        self.assertEqual(check_dockerfile_user._code(r'USER app \" # trailing'), r'USER app \"')

    def test_exec_form_sh_c_uses_extracted_script_for_shell_assignments(self):
        # JSON escape \t in the exec-form body becomes a real tab in the extracted script;
        # passing raw JSON to _expand_created misses U=app after \t and wrongly expands $U from scope.
        run = r'RUN ["sh", "-c", "export\tU=app; useradd $U"]'
        self.assertEqual(created_users(run, {"U": "root"}), [("$U", None)])

    def test_shell_c_script_skips_options_and_double_dash_after_c(self):
        import check_dockerfile_user

        for argv in (
            ["sh", "-c", "--", "useradd app"],
            ["sh", "-c", "-e", "useradd app"],
            ["bash", "-c", "-o", "pipefail", "useradd app"],
            ["bash", "-c", "--rcfile", "/dev/null", "useradd app"],
        ):
            with self.subTest(argv=argv):
                self.assertEqual(check_dockerfile_user._shell_c_script(argv), "useradd app")
        self.assertIsNone(check_dockerfile_user._shell_c_script(["sh", "-c", "--"]))
        self.assertIsNone(check_dockerfile_user._shell_c_script(["sh", "-e", "--", "-c", "useradd app"]))

    def test_arg_does_not_overwrite_env_of_same_name(self):
        # Docker ENV always takes precedence over a later or inherited ARG of the same name.
        df_root = (
            "FROM python:3.12-slim\n"
            "ENV APP_USER=root\n"
            "ARG APP_USER=nonroot\n"
            "USER $APP_USER\n"
        )
        self.assertEqual(final_user(df_root)[0], "root")
        self.assertTrue(problems_text(df_root, "D"))

        df_inherited = (
            "FROM python:3.12-slim AS base\n"
            "RUN useradd nonroot\n"
            "ENV APP_USER=nonroot\n"
            "FROM base\n"
            "ARG APP_USER\n"
            "USER $APP_USER\n"
        )
        self.assertEqual(final_user(df_inherited)[0], "nonroot")
        self.assertEqual(problems_text(df_inherited, "D"), [])


if __name__ == "__main__":
    unittest.main()
