"""Tool error classes whose messages carry structure only, never cell values."""

import traceback
from pathlib import Path


class ToolError(Exception):
    """A user-facing error: what was expected, what was found, and what to change."""

    def __init__(self, expected: str, found: str, fix: str) -> None:
        self.expected = expected
        self.found = found
        self.fix = fix
        super().__init__(f"Expected: {expected}\nFound: {found}\nFix: {fix}")


def _where(frame: traceback.FrameSummary) -> str:
    return f"{'/'.join(Path(frame.filename).parts[-2:])}:{frame.lineno} in {frame.name}"


def describe_error(error: BaseException) -> str:
    """Privacy-safe description: the tool's own message, or type and location with details withheld."""
    if isinstance(error, ToolError):
        return f"{type(error).__name__}:\n{error}"
    frames = traceback.extract_tb(error.__traceback__)
    if not frames:
        return f"{type(error).__name__} (details withheld)"
    own = [f for f in frames if Path(f.filename).parent.name == "alert_analysis"]
    text = f"{type(error).__name__} raised at {_where(frames[-1])} (details withheld)"
    if own and own[-1] is not frames[-1]:
        text += f"; last tool frame {_where(own[-1])}"
    return text
