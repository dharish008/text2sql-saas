"""CI helper commands (standard library only).

    uv run tools/ci_gates.py image <name>   print a pinned tool image (research R9, R17)

More subcommands arrive with later stories (US5 adds `zap`).
"""

import argparse
import re
import sys
from collections.abc import Sequence
from pathlib import Path

PINS = Path(__file__).resolve().parents[1] / "ci" / "tool-images.Dockerfile"

# One pinned line: FROM <image>:<tag>@sha256:<64 hex> AS <name>
PINNED = re.compile(r"^FROM\s+(?P<ref>\S+:\S+@sha256:[0-9a-f]{64})\s+AS\s+(?P<name>[\w-]+)\s*$")


class PinError(Exception):
    """The pin list is unusable: a line is not pinned, or a name is unknown."""


def read_pins(path: Path) -> dict[str, str]:
    """Return {name: image reference} from the pin list.

    Every FROM line must carry a digest. One unpinned line makes the whole file
    unusable (fail closed), so an unpinned tool can never slip into CI.
    """
    pins: dict[str, str] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
        if not line.strip().upper().startswith("FROM"):
            continue  # comments and blank lines
        match = PINNED.match(line.strip())
        if match is None:
            raise PinError(
                f"{path.name}:{number}: every FROM line needs a tag, an @sha256 digest "
                "and an AS name"
            )
        pins[match["name"]] = match["ref"]
    return pins


def image(name: str, pins_path: Path) -> int:
    """Print the reference for one tool, and nothing else (workflows use "$(...)")."""
    try:
        pins = read_pins(pins_path)
        if name not in pins:
            raise PinError(f"no image named {name!r}; known: {', '.join(sorted(pins))}")
    except PinError as error:
        # stderr, so a failure can never be mistaken for an image reference.
        print(f"ERROR: {error}", file=sys.stderr)
        return 1
    print(pins[name])
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="tools/ci_gates.py", description="CI helper commands.")
    commands = parser.add_subparsers(dest="command", required=True)
    image_cmd = commands.add_parser("image", help="print a pinned tool image reference")
    image_cmd.add_argument("name")
    image_cmd.add_argument("--pins", type=Path, default=PINS, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    return image(args.name, args.pins)


if __name__ == "__main__":
    sys.exit(main())
