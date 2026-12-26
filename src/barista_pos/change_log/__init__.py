"""What changed in each version: one file per version, such as v0/v0_2_0.md. The app shows them after an update."""

from pathlib import Path

from .. import __version__

HERE = Path(__file__).parent


def number(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


def path(version: str) -> Path:
    return HERE / f"v{version.split('.')[0]}" / f"v{version.replace('.', '_')}.md"


def changes(after: str = "0", upto: str = __version__) -> list[dict]:
    """Versions later than `after`, newest first. One that isn't released yet is left out."""
    versions = [f.stem[1:].replace("_", ".") for f in HERE.glob("v*/v*.md")]
    wanted = sorted((v for v in versions if number(after) < number(v) <= number(upto)), key=number, reverse=True)
    return [{"version": v, "text": path(v).read_text("utf-8")} for v in wanted]
