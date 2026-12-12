def test_the_image_creates_its_user(instructions):
    assert any(line.startswith("RUN") and "useradd --uid 1000" in line for line in instructions)
