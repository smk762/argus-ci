def test_alpine_creates_its_user(instructions):
    assert any("adduser --system" in line for line in instructions)
