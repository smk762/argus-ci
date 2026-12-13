import re


def test_base_images_are_pinned(text: str) -> None:
    for image in re.findall(r"^FROM\s+(\S+)", text, re.M | re.I):
        assert ":" in image or "@" in image
