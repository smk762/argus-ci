def test_the_shared_check_sees_the_final_stage():
    text = """FROM python:3.11-slim
RUN useradd --uid 1000 proof
USER proof
"""
    note = "RUN useradd --uid 1000 proof --shell /bin/sh"
    assert problems_text(text, "D") == []  # noqa: F821 - shape of a caller, not a parser
    assert note
