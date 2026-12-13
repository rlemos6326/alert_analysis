"""Small wording helpers shared by charts, checks and reports."""


def plural(n: int, word: str) -> str:
    """'1 alert', '3 alerts'."""
    return f"{n} {word}" if n == 1 else f"{n} {word}s"
