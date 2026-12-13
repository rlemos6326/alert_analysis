"""Refuse data or output paths inside the project folder (section 20.2)."""

from pathlib import Path

from alert_analysis.errors import ToolError

MARKER = "SYNTHETIC_DATA.txt"


def project_root() -> Path:
    """Return the folder holding pyproject.toml, found by walking up from this file."""
    for parent in Path(__file__).resolve().parents:
        if (parent / "pyproject.toml").is_file():
            return parent
    raise ToolError(
        "the package to run from its project folder (editable install)",
        "no pyproject.toml above the installed package",
        'install with `uv pip install -e ".[dev]"` from the project folder',
    )


def is_synthetic(path: Path) -> bool:
    """True if the path or one of its parents holds the synthetic-data marker."""
    folder = path if path.is_dir() else path.parent
    return any((p / MARKER).is_file() for p in [folder, *folder.parents])


def _inside(path: Path, folder: Path) -> bool:
    return path == folder or folder in path.parents


def check_paths(inputs: list[Path], out: Path) -> None:
    """Raise ToolError if an input or the output lies inside the project or out lies inside an input."""
    root = project_root()
    out = out.resolve()
    for raw in inputs:
        path = raw.resolve()
        if _inside(path, root) and not is_synthetic(path):
            raise ToolError(
                "an --input path outside the project folder",
                f"input {raw} is inside the project folder",
                "move the workbooks to a folder such as ~/alert_data/in",
            )
        if path.is_dir() and _inside(out, path):
            raise ToolError(
                "an --out folder outside the --input folder",
                f"--out {out.name} is equal to or inside --input {raw}",
                "use a separate folder such as ~/alert_data/out",
            )
    if _inside(out, root) and not is_synthetic(out):
        raise ToolError(
            "an --out path outside the project folder",
            "--out is inside the project folder",
            "use a folder such as ~/alert_data/out",
        )
