"""Properties of .github/actions/pages-deploy/plan.py: where a Pages deploy may go, over every input."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

from hypothesis import example, given
from hypothesis import strategies as st

sys.path.insert(0, str(Path(__file__).resolve().parent))
from support import load  # noqa: E402

plan = load(".github/actions/pages-deploy/plan.py", "pages_plan").plan

names = st.one_of(st.sampled_from(["dev", "main", "v1.2.0", "v0.2.0rc1", "feature/x", "", "vx", "release"]),
                  st.text(max_size=20))
refs = st.one_of(names.map("refs/heads/{}".format), names.map("refs/tags/{}".format), names,
                 st.sampled_from(["refs/pull/1/merge", "refs/heads/main", "refs/heads/dev"]))
events = st.one_of(st.sampled_from(["push", "workflow_run", "workflow_dispatch", "pull_request", "schedule"]),
                   st.text(max_size=20))
prod_froms = st.one_of(st.sampled_from(["tag", "dev"]), st.text(max_size=10))


class Plan(unittest.TestCase):
    @given(events, refs, prod_froms, st.booleans())
    @example("push", "refs/heads/x\ngo=true", "tag", True)  # a ref's newline would add a GITHUB_OUTPUT line
    @example("push", "refs/heads/dev", "tag\nhead=tag", True)
    def test_where_it_deploys(self, event: str, ref: str, prod_from: str, has_token: bool) -> None:
        p = plan(event, ref, prod_from, has_token)
        self.assertEqual(set(p), {"go", "environment", "branch", "head", "reason"})
        self.assertIn(p["go"], ("true", "false"))
        for value in p.values():
            self.assertNotIn("\n", value)
            self.assertNotIn("\r", value)
        if p["go"] == "false":
            self.assertEqual(p["environment"], "")
            return
        self.assertTrue(has_token, "nothing deploys without a token")
        self.assertNotIn(ref, ("refs/heads/main", "main"), "main never deploys")
        if p["environment"] == "production":
            tag = ref.startswith("refs/tags/v") and prod_from == "tag"
            dev = ref in ("refs/heads/dev", "dev") and prod_from == "dev"
            self.assertTrue(tag or dev, (event, ref, prod_from))
            self.assertEqual(p["branch"], "main")
        else:
            self.assertNotEqual(p["branch"], "main", "Pages branch main is production")


if __name__ == "__main__":
    unittest.main()
