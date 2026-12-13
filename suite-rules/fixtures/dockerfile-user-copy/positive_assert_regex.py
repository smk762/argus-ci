def test_the_uid_matches(text: str) -> None:
    self.assertRegex(text, r"useradd --uid 10001 ")  # noqa: F821 - the shape, not a real test class
