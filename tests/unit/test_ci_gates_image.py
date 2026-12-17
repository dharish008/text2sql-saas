"""Tests for `tools/ci_gates.py image <name>` (research R9, R17).

Workflows get every container tool reference from this command, so it must
return exactly the pinned reference, and refuse anything unpinned (fail closed).
"""

from pathlib import Path

import pytest

from tools import ci_gates

pytestmark = pytest.mark.unit

DIGEST = "sha256:" + "a" * 64


def write_pins(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "tool-images.Dockerfile"
    path.write_text(text, encoding="utf-8")
    return path


def test_prints_full_reference_for_known_name(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pins = write_pins(
        tmp_path,
        "# a comment\n"
        f"FROM ghcr.io/example/scanner:1.2.3@{DIGEST} AS scanner\n"
        f"FROM ghcr.io/example/other:4.5.6@{DIGEST} AS other\n",
    )

    assert ci_gates.main(["image", "scanner", "--pins", str(pins)]) == 0
    # Exactly the reference and a newline: workflows use it as "$(...)".
    assert capsys.readouterr().out == f"ghcr.io/example/scanner:1.2.3@{DIGEST}\n"


def test_unknown_name_fails_with_clear_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    pins = write_pins(tmp_path, f"FROM ghcr.io/example/scanner:1.2.3@{DIGEST} AS scanner\n")

    assert ci_gates.main(["image", "nope", "--pins", str(pins)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""  # nothing a workflow could mistake for an image
    assert "nope" in captured.err
    assert "scanner" in captured.err  # lists the names that do exist


def test_rejects_file_with_an_unpinned_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    # Even asking for a properly pinned name fails: the whole file must be pinned.
    pins = write_pins(
        tmp_path,
        f"FROM ghcr.io/example/scanner:1.2.3@{DIGEST} AS scanner\n"
        "FROM ghcr.io/example/other:latest AS other\n",
    )

    assert ci_gates.main(["image", "scanner", "--pins", str(pins)]) == 1
    assert "digest" in capsys.readouterr().err


def test_real_pin_list_is_fully_pinned(capsys: pytest.CaptureFixture[str]) -> None:
    # The committed file: every tool the workflows ask for resolves.
    for name in ("gitleaks", "trivy", "semgrep", "zap"):
        assert ci_gates.main(["image", name]) == 0
        reference = capsys.readouterr().out.strip()
        assert "@sha256:" in reference
