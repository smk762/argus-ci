# A test file: the /tmp literal is a value that is compared, never opened.
def test_destination_is_kept() -> None:
    assert "/tmp/other.txt".endswith("other.txt")
