"""check_image_latest.py: latest moves only for a final vX.Y.Z (argus-pkg-template#38)."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_image_latest import _dash_only, main, problems, tag_triggered  # noqa: E402

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "image-latest"
ROOT = Path(__file__).resolve().parent.parent
FIX = "needs.release-tag.outputs.final == 'true'"


def _tags(body: str, on: str = 'on:\n  push:\n    tags: ["v*"]\n') -> str:
    return on + "jobs:\n  image:\n    steps:\n      - with:\n          tags: |\n" + body


class ImageLatest(unittest.TestCase):
    def test_retina_and_puppet_dash_guards_fail(self):
        # argus-retina and argus-puppet .github/workflows/release.yml on dev.
        # retina gates on github.ref_name; puppet gates on needs.release-tag.outputs.tag.
        for name, subject in (
            ("argus-retina-release.yml", "github.ref_name"),
            ("argus-puppet-release.yml", "needs.release-tag.outputs.tag"),
        ):
            path = FIXTURES / name
            found = problems(path.read_text(encoding="utf-8"), path.name)
            self.assertEqual(len(found), 1, found)
            self.assertIn(subject, path.read_text(encoding="utf-8"))
            self.assertIn("dash check", found[0])
            self.assertIn("v0.2.0rc1", found[0])
            self.assertIn(FIX, found[0])
            self.assertNotIn("not sure", found[0])
            self.assertEqual(main(["check", str(path)]), 1)

    def test_darkroom_has_no_enable(self):
        # argus-darkroom .github/workflows/release.yml on dev: type=raw,value=latest, no enable.
        path = FIXTURES / "argus-darkroom-release.yml"
        found = problems(path.read_text(encoding="utf-8"), path.name)
        self.assertEqual(len(found), 1, found)
        self.assertIn("no enable", found[0])
        self.assertIn("argus-pkg-template#38", found[0])
        self.assertIn(FIX, found[0])
        self.assertNotIn("not sure", found[0])

    def test_the_template_echo_and_herald_pass(self):
        # The accepted line, copied from current dev: the copier template, plus the two
        # workflows the template's PR names (argus-echo#114, argus-herald#83).
        for name in (
            "argus-pkg-template-release.yml.jinja",
            "argus-echo-release.yml",
            "argus-herald-release.yml",
        ):
            path = FIXTURES / name
            text = path.read_text(encoding="utf-8")
            self.assertIn(
                "type=raw,value=latest,enable=${{ needs.release-tag.outputs.final == 'true' }}",
                text,
            )
            self.assertTrue(tag_triggered(text), name)
            self.assertEqual(problems(text, path.name), [], name)
            self.assertEqual(main(["check", str(path)]), 0, name)

    def test_an_unrecognised_enable_says_it_is_not_sure(self):
        # argus-lens compares prerelease != 'true'; argus-quarry has a step of its own.
        # Neither is the template expression, so the message says so and names the fix.
        for enable in (
            "${{ needs.release-tag.outputs.prerelease != 'true' }}",
            "${{ steps.kind.outputs.final }}",
            '${{ needs.release-tag.outputs.final == "true" }}',
        ):
            text = _tags(f"            type=raw,value=latest,enable={enable}\n")
            found = problems(text, "w.yml")
            self.assertEqual(len(found), 1, enable)
            self.assertIn("not sure", found[0])
            self.assertIn(FIX, found[0])
            self.assertIn("argus-pkg-template#38", found[0])

    def test_the_newest_final_release_output_passes(self):
        # argus-darkroom, argus-mask and argus-proof: `latest` is true only for the newest final tag.
        for enable, ok in (("${{ needs.release-tag.outputs.latest == 'true' }}", True),
                           ("${{ needs.release-tag.outputs.latest != 'false' }}", False),
                           ("${{ steps.newest.outputs.latest == 'true' }}", False)):
            text = _tags(f"            type=raw,value=latest,enable={enable}\n")
            self.assertEqual(problems(text, "w.yml") == [], ok, enable)

    def test_a_constantly_true_enable_is_the_same_as_none(self):
        open_tag = _tags("            type=raw,value=latest,enable=${{ true }}\n")
        found = problems(open_tag, "w.yml")
        self.assertEqual(len(found), 1)
        self.assertIn("unconditionally", found[0])
        self.assertNotIn("not sure", found[0])
        closed = _tags("            type=raw,value=latest,enable=${{ false }}\n")
        self.assertEqual(problems(closed, "w.yml"), [])

    def test_a_suffixed_latest_is_still_judged(self):
        # argus-proof publishes latest-score with no enable; argus-forge gates latest-train
        # on the dash check. Both would move on v0.2.0rc1.
        bare = _tags("            type=raw,value=latest,suffix=-score\n")
        self.assertIn("latest-score", problems(bare, "w.yml")[0])
        self.assertIn("no enable", problems(bare, "w.yml")[0])
        dashed = _tags(
            "            type=raw,value=latest,suffix=-train,"
            "enable=${{ !contains(needs.release-tag.outputs.tag, '-') }}\n"
        )
        found = problems(dashed, "w.yml")
        self.assertIn("latest-train", found[0])
        self.assertIn("dash check", found[0])

    def test_other_dash_spellings_fail_and_a_comment_does_not(self):
        for enable in (
            "${{ contains(github.ref_name, '-') == false }}",
            '${{ !contains(github.ref_name, "-") }}',
        ):
            text = _tags(f"            type=raw,value=latest,enable={enable}\n")
            found = problems(text, "w.yml")
            self.assertIn("dash check", found[0], enable)
            self.assertNotIn("not sure", found[0])
        commented = _tags(
            "            # type=raw,value=latest\n"
            "            type=semver,pattern={{version}}\n"
        )
        self.assertEqual(problems(commented, "w.yml"), [])

    def test_latest_off_a_tag_trigger_is_not_flagged(self):
        on_branch = 'on:\n  push:\n    branches: [dev]\n'
        text = _tags("            type=raw,value=latest\n", on=on_branch)
        self.assertFalse(tag_triggered(text))
        self.assertEqual(problems(text, "w.yml"), [])
        # The dash guard is the known hole wherever it is written.
        dashed = _tags(
            "            type=raw,value=latest,enable=${{ !contains(github.ref_name, '-') }}\n",
            on=on_branch,
        )
        self.assertIn("dash check", problems(dashed, "w.yml")[0])

    def test_whitespace_around_the_accepted_expression_passes(self):
        text = _tags(
            "            type=raw,value=latest,enable=${{  needs.release-tag.outputs.final  ==  'true'  }}\n"
        )
        self.assertEqual(problems(text, "w.yml"), [])

    def test_this_repo_has_nothing_to_flag(self):
        self.assertEqual(main(["check", str(ROOT)]), 0)

    def test_inline_on_requires_real_tags_key(self):
        for non_tag in (
            "on: {push: {tags-ignore: ['v*']}}\n",
            "on: {push: {branches: [release-tags]}}\n",
        ):
            self.assertFalse(tag_triggered(non_tag), non_tag)
            text = _tags("            type=raw,value=latest\n", on=non_tag)
            self.assertEqual(problems(text, "w.yml"), [], non_tag)
        for is_tag in (
            "on: {push: {tags: ['v*']}}\n",
            "on: {push: {branches: [main], tags: ['v*']}}\n",
            "on: {push: {'tags': ['v*']}}\n",
            'on: {push: {"tags": ["v*"]}}\n',
        ):
            self.assertTrue(tag_triggered(is_tag), is_tag)

    def test_inline_on_reads_only_its_own_push_key(self):
        nested = "workflow_dispatch: {inputs: {push: {type: boolean}, tags: {type: string}}}"
        for is_tag in (
            f"on: {{{nested}, push: {{tags: ['v*']}}}}\n",
            "on: {workflow_dispatch: {inputs: {a: {description: 'on, push: {x: 1}'}}}, push: {tags: ['v*']}}\n",
            f"on: {{schedule: [{{cron: '0 0 * * *'}}], {nested}, 'push': {{tags: ['v*']}}}}\n",
        ):
            self.assertTrue(tag_triggered(is_tag), is_tag)
            self.assertEqual(len(problems(_tags("            type=raw,value=latest\n", on=is_tag), "w.yml")), 1, is_tag)
        for non_tag in (
            "on: {workflow_dispatch: {inputs: {push: {tags: x}}}}\n",
            "on: {workflow_dispatch: {inputs: {a: {description: 'on, push: {tags: 1}'}}}, push: {branches: [dev]}}\n",
            f"on: {{{nested}}}\n",
        ):
            self.assertFalse(tag_triggered(non_tag), non_tag)

    def test_inline_on_counts_a_bracket_with_no_space_before_it(self):
        for is_tag in (
            'on: {"push":{"branches":["dev"],"tags":["v*"]}}\n',
            'on: {"workflow_dispatch":{"inputs":{"a":{"type":"string"}}},"push":{"tags":["v*"]}}\n',
            "on: {workflow_dispatch: {}, push: {branches:[dev], tags: ['v*']}}\n",
            "on: {pull_request:{branches: [dev]}, push: {tags: ['v*']}}\n",
            "on: {workflow_dispatch: &w {inputs: {}}, push: {tags: ['v*']}}\n",
        ):
            self.assertTrue(tag_triggered(is_tag), is_tag)
        for non_tag in (
            'on: {"workflow_dispatch":{"inputs":{"push":{"tags":"x"}}},"push":{"branches":["dev"]}}\n',
            "on: {pull_request:{branches: [dev]}, push: {branches:[dev]}}\n",
        ):
            self.assertFalse(tag_triggered(non_tag), non_tag)

    def test_string_false_comparison_is_not_dash_only_guard(self):
        for enable in (
            "${{ contains(github.ref_name, '-') == 'false' }}",
            '${{ contains(github.ref_name, "-") == "false" }}',
        ):
            self.assertFalse(_dash_only(enable), enable)
            text = _tags(f"            type=raw,value=latest,enable={enable}\n")
            found = problems(text, "w.yml")
            self.assertEqual(len(found), 1, enable)
            self.assertIn("not sure", found[0], enable)
            self.assertNotIn("dash check", found[0], enable)

    def test_two_interpolations_are_not_one_expression(self):
        from check_image_latest import _inner

        two = "${{ a }} && ${{ b }}"
        self.assertEqual(_inner(two), two)
        self.assertEqual(_inner(" ${{ contains(a, '}') }} "), "contains(a, '}')")

    def test_strip_comment_handles_apostrophes_and_escaped_quotes(self):
        from check_image_latest import _strip_comment

        self.assertEqual(_strip_comment("note: Don't break # comment"), "note: Don't break")
        self.assertEqual(_strip_comment('title: "say \\"hi\\" # keep" # drop'), 'title: "say \\"hi\\" # keep"')
        self.assertEqual(_strip_comment("title: 'it''s # keep' # drop"), "title: 'it''s # keep'")

    def test_tag_triggered_only_matches_tags_under_push(self):
        dispatch = (
            "on:\n"
            "  workflow_dispatch:\n"
            "    inputs:\n"
            "      tags:\n"
            "        description: 'tags to build'\n"
        )
        self.assertFalse(tag_triggered(dispatch))
        block = (
            "on:\n"
            "  push:\n"
            "    branches:\n"
            "      - main\n"
            "    description: |\n"
            "      tags:\n"
            "        - 'v*'\n"
        )
        self.assertFalse(tag_triggered(block))
        inline_dispatch = "on: {workflow_dispatch: {inputs: {tags: {type: string}}}}\n"
        self.assertFalse(tag_triggered(inline_dispatch))
        self.assertTrue(tag_triggered("on:\n  push:\n    tags:\n      - 'v*'\n"))

    def test_a_missing_path_fails(self):
        self.assertEqual(main(["check", str(FIXTURES / "no-such.yml")]), 2)

    def test_flow_end_skips_comments_inside_flow_collections(self):
        from check_image_latest import _flow_end

        text = "on:\n  push:\n    branches: [dev, # note ] 'quote\n      main]\n"
        start = text.index("[")
        end = _flow_end(text, start)
        self.assertEqual(text[end - 1], "]")
        self.assertIn("main]", text[start:end])

    def test_opens_scalar_block_sequence_after_key_and_doc_start(self):
        from check_image_latest import _opens_scalar

        for s in (
            'key:\n- "ghcr.io/org/img:tag"',
            'key:\n  - "ghcr.io/org/img:tag"',
            '---\n- "ghcr.io/org/img:tag"',
            'key:\n- - "ghcr.io/org/img:tag"',
        ):
            self.assertTrue(_opens_scalar(s, s.index('"'), in_flow=False), msg=s)
        self.assertFalse(_opens_scalar("word- 'quote'", 6, in_flow=False))

    def test_opens_scalar_flow_mapping_colon_without_space(self):
        from check_image_latest import _opens_scalar

        for s in ('{"image":"ghcr.io/org/img:tag"}', '{a:["b"]}'):
            idx = s.index('"ghcr') if '"ghcr' in s else s.index('"b"')
            self.assertTrue(_opens_scalar(s, idx, in_flow=True), msg=s)
        self.assertFalse(_opens_scalar('key:"value"', 4, in_flow=False))
        for s in ("{a:'b'}", "[it:'s, b]"):  # the apostrophe is part of a plain scalar
            self.assertFalse(_opens_scalar(s, s.index("'"), in_flow=True), msg=s)

    def test_block_scalar_regex_accepts_indent_before_chomping(self):
        from check_image_latest import _BLOCK_SCALAR

        for hdr in ("|2-", "|2+", ">1-", ">2+", "|-2", "|+2", "|2- # comment"):
            with self.subTest(hdr=hdr):
                self.assertIsNotNone(_BLOCK_SCALAR.search(hdr))


class DocumentMarker(unittest.TestCase):
    def test_a_quote_after_the_document_marker_opens_a_value(self):
        import check_dependabot
        import check_image_latest

        for module in (check_image_latest, check_dependabot):
            for line in ("--- 'ubuntu:latest'", '---  "a # b"'):
                with self.subTest(module.__name__, line=line):
                    self.assertTrue(module._opens_scalar(line, line.index(line.strip("- ")[0])))
            self.assertFalse(module._opens_scalar("a --- 'x'", 6))

    def test_a_flow_collection_after_the_document_marker_opens_a_value(self):
        import check_dependabot
        import check_image_latest

        for module in (check_image_latest, check_dependabot):
            for line in ("--- ['x']", "--- {'a': 1}"):
                with self.subTest(module.__name__, line=line):
                    self.assertTrue(module._opens_scalar(line, line.index(line.strip("- ")[0])))

if __name__ == "__main__":
    unittest.main()
