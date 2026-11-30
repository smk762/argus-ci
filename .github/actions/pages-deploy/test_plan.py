"""python3 .github/actions/pages-deploy/test_plan.py (run by self-check.yml)"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from plan import plan  # noqa: E402


def where(event, ref, prod_from="tag", token=True):
    p = plan(event, ref, prod_from, token)
    return (p["environment"], p["branch"], p["head"]) if p["go"] == "true" else None


class ProdFromTag(unittest.TestCase):
    def test_a_release_tag_is_production(self):
        self.assertEqual(where("push", "refs/tags/v1.2.0"), ("production", "main", "tag"))
        self.assertEqual(where("workflow_dispatch", "refs/tags/v1.2.0"), ("production", "main", "tag"))

    def test_a_dev_commit_is_staging(self):
        self.assertEqual(where("workflow_run", "refs/heads/dev"), ("staging", "dev", "branch:dev"))
        self.assertEqual(where("workflow_dispatch", "refs/heads/dev"), ("staging", "dev", "branch:dev"))

    def test_other_tags_deploy_nothing(self):
        self.assertIsNone(where("push", "refs/tags/tiles-92459a0f"))


class ProdFromDev(unittest.TestCase):
    def test_a_dev_commit_is_production(self):
        self.assertEqual(where("workflow_run", "refs/heads/dev", "dev"), ("production", "main", "branch:dev"))

    def test_a_tag_deploys_nothing(self):
        self.assertIsNone(where("push", "refs/tags/v1.2.0", "dev"))


class Always(unittest.TestCase):
    def test_main_never_deploys(self):
        for prod_from in ("tag", "dev"):
            self.assertIsNone(where("workflow_dispatch", "refs/heads/main", prod_from))
            self.assertIsNone(where("push", "refs/heads/main", prod_from))

    def test_a_dispatch_on_a_feature_branch_is_a_preview(self):
        self.assertEqual(where("workflow_dispatch", "refs/heads/feat/x"), ("preview", "feat/x", "branch:feat/x"))

    def test_a_push_to_a_feature_branch_deploys_nothing(self):
        self.assertIsNone(where("push", "refs/heads/feat/x"))

    def test_no_token_deploys_nothing(self):
        self.assertIsNone(where("push", "refs/tags/v1.0.0", token=False))

    def test_a_bad_prod_from_deploys_nothing(self):
        self.assertIsNone(where("push", "refs/tags/v1.0.0", "main"))


if __name__ == "__main__":
    unittest.main()
