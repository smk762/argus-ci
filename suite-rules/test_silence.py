"""The waiver comment the stdlib rules share."""
import unittest

from silence import silenced


class Silenced(unittest.TestCase):
    def test_the_rule_id_may_follow_others_in_a_list(self):
        for comment in ("# noqa: E501, my-rule", "# nosemgrep: rule-a, my-rule", "# nosemgrep: a.b,c,my-rule reason"):
            with self.subTest(comment):
                self.assertTrue(silenced([comment], "my-rule", 1))

    def test_another_id_or_prose_after_one_is_not_it(self):
        for comment in ("# noqa: E501, my-rule-extra", "# nosemgrep: rule-a see my-rule", "# noqa: E501"):
            with self.subTest(comment):
                self.assertFalse(silenced([comment], "my-rule", 1))


if __name__ == "__main__":
    unittest.main()
