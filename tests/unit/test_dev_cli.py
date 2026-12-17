"""Tests for tools/dev.py (contracts/dev-cli.md), with no real Docker or cluster.

shutil.which, subprocess.run, the /health request and time.sleep are replaced by
fakes, so these tests check the script's decisions: which commands it runs, in
what order, when it stops, and what it prints.
"""

import subprocess
from collections.abc import Callable, Sequence
from typing import Any

import pytest

from tools import dev

pytestmark = pytest.mark.unit

TOOLS = ("docker", "kind", "kubectl", "uv", "git")


class FakeRun:
    """Stands in for subprocess.run: records every call and answers from rules.

    `fail_when` names a word: the first call whose arguments contain it exits 1.
    """

    def __init__(self, *, kind_version: str = "kind v0.33.0 go1.26 windows/amd64") -> None:
        self.calls: list[tuple[list[str], dict[str, Any]]] = []
        self.fail_when: str | None = None
        self.kind_version = kind_version
        self.clusters = ""  # output of `kind get clusters`
        self.secret_exists = False

    def __call__(self, args: Sequence[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        args = list(args)
        self.calls.append((args, kwargs))
        joined = " ".join(args)

        def answer(code: int = 0, out: str = "") -> subprocess.CompletedProcess[str]:
            return subprocess.CompletedProcess(args, code, out, "")

        if self.fail_when and self.fail_when in joined:
            return answer(1)
        if "kind" in args[0] and "version" in args:
            return answer(out=self.kind_version)
        if "get" in args and "clusters" in args:
            return answer(out=self.clusters)
        if "get" in args and "secret" in args:
            return answer(0 if self.secret_exists else 1)
        if "image" in args and "inspect" in args:
            return answer(out="sha256:same-image-id")
        return answer()

    def commands(self) -> list[str]:
        """Every call as one string, with the tool's full path shortened to its name."""
        return [" ".join([name_of(args[0]), *args[1:]]) for args, _ in self.calls]


def name_of(path: str) -> str:
    """'C:/bin/kind.exe' -> 'kind'."""
    return path.replace("\\", "/").rsplit("/", 1)[-1].removesuffix(".exe")


@pytest.fixture
def fake_run(monkeypatch: pytest.MonkeyPatch) -> FakeRun:
    fake = FakeRun()
    monkeypatch.setattr(dev.subprocess, "run", fake)
    return fake


@pytest.fixture
def all_tools(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Pretend every tool is installed; `missing=` names tools to hide."""

    def install(missing: Sequence[str] = ()) -> None:
        paths = {name: f"/usr/bin/{name}" for name in TOOLS if name not in missing}
        monkeypatch.setattr(dev.shutil, "which", paths.get)

    install()
    return install


@pytest.fixture
def healthy(monkeypatch: pytest.MonkeyPatch) -> None:
    """/health answers 200 at once, and waiting takes no time."""
    body = '{"status":"healthy","checks":{"database":{"status":"reachable"}}}'
    monkeypatch.setattr(dev, "fetch_health", lambda: (200, body))
    monkeypatch.setattr(dev.time, "sleep", lambda _seconds: None)


# --- check-prereqs ----------------------------------------------------------


@pytest.mark.usefixtures("all_tools")
def test_check_prereqs_all_ok(fake_run: FakeRun, capsys: pytest.CaptureFixture[str]) -> None:
    assert dev.main(["check-prereqs"]) == 0

    out = capsys.readouterr().out
    for tool in TOOLS:
        assert f"OK: {tool}" in out


@pytest.mark.usefixtures("fake_run")
def test_check_prereqs_names_missing_tool_with_install_link(
    all_tools: Callable[..., None], capsys: pytest.CaptureFixture[str]
) -> None:
    all_tools(missing=["kind"])

    assert dev.main(["check-prereqs"]) == 1
    assert "MISSING: kind — install: https://" in capsys.readouterr().out


@pytest.mark.usefixtures("all_tools")
def test_check_prereqs_fails_when_docker_is_not_running(fake_run: FakeRun) -> None:
    fake_run.fail_when = "info"  # `docker info` fails: Docker Desktop is not running

    assert dev.main(["check-prereqs"]) == 1


@pytest.mark.usefixtures("all_tools")
def test_check_prereqs_warns_on_old_kind_but_passes(
    fake_run: FakeRun, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_run.kind_version = "kind v0.20.0 go1.20 windows/amd64"

    assert dev.main(["check-prereqs"]) == 0
    out = capsys.readouterr().out
    assert f"WARNING: kind 0.20.0 is older than {dev.MIN_KIND_VERSION}" in out


# --- up -----------------------------------------------------------------------


@pytest.mark.usefixtures("all_tools", "healthy")
def test_up_creates_cluster_with_default_node_image(fake_run: FakeRun) -> None:
    assert dev.main(["up"]) == 0

    create = [c for c in fake_run.commands() if c.startswith("kind create cluster")]
    assert len(create) == 1
    assert "--config" in create[0]
    assert "--image" not in create[0]  # the node image follows the kind version (R17)


@pytest.mark.usefixtures("all_tools", "healthy")
def test_up_reuses_existing_cluster(fake_run: FakeRun) -> None:
    fake_run.clusters = "text2sql\n"
    fake_run.secret_exists = True

    assert dev.main(["up"]) == 0
    assert not any(c.startswith("kind create cluster") for c in fake_run.commands())


@pytest.mark.usefixtures("all_tools", "healthy")
def test_up_stops_at_first_failed_step_and_names_it(
    fake_run: FakeRun, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_run.fail_when = "build"  # `docker build` fails

    assert dev.main(["up"]) == 1
    assert "FAILED: build the app image" in capsys.readouterr().out
    # Nothing after the failed step ran.
    assert not any("load" in c for c in fake_run.commands())


@pytest.mark.usefixtures("all_tools", "healthy")
def test_up_reports_half_created_cluster(
    fake_run: FakeRun, capsys: pytest.CaptureFixture[str]
) -> None:
    fake_run.clusters = "text2sql\n"
    fake_run.fail_when = "Ready"  # the node never becomes Ready

    assert dev.main(["up"]) == 1
    assert "reset" in capsys.readouterr().out


@pytest.mark.usefixtures("all_tools", "healthy")
def test_every_command_is_a_list_without_shell(fake_run: FakeRun) -> None:
    dev.main(["up"])

    assert fake_run.calls, "up should run commands"
    for args, kwargs in fake_run.calls:
        assert isinstance(args, list)
        assert kwargs.get("shell") is not True


@pytest.mark.usefixtures("all_tools", "healthy")
def test_kubectl_always_targets_the_kind_cluster(fake_run: FakeRun) -> None:
    # Never touch whatever cluster the developer's kubeconfig points at.
    dev.main(["up"])

    for command in fake_run.commands():
        if command.startswith("kubectl"):
            assert "--context kind-text2sql" in command


@pytest.mark.usefixtures("all_tools", "healthy")
def test_password_goes_on_stdin_and_is_never_printed(
    fake_run: FakeRun, capsys: pytest.CaptureFixture[str]
) -> None:
    assert dev.main(["up"]) == 0

    inputs = [str(kwargs["input"]) for _, kwargs in fake_run.calls if kwargs.get("input")]
    assert len(inputs) == 1, "the Secret is created once, from stdin"
    secret_yaml = inputs[0]
    password = secret_yaml.split("password:", 1)[1].strip().strip('"')
    assert len(password) >= 20

    printed = capsys.readouterr()
    assert password not in printed.out
    assert password not in printed.err
    # Not on any command line either (command lines are visible to other processes).
    assert not any(password in " ".join(args) for args, _ in fake_run.calls)


# --- down ---------------------------------------------------------------------


@pytest.mark.usefixtures("all_tools")
def test_down_deletes_the_cluster(fake_run: FakeRun) -> None:
    assert dev.main(["down"]) == 0
    assert "kind delete cluster --name text2sql" in fake_run.commands()


@pytest.mark.usefixtures("all_tools", "healthy")
def test_build_is_repeatable_so_a_second_up_changes_nothing(fake_run: FakeRun) -> None:
    # Docker Desktop attaches a timestamped provenance record to each build, which
    # gives every build a new image ID; `up` would then restart the API every time.
    dev.main(["up"])

    build = next(c for c in fake_run.commands() if c.startswith("docker build"))
    assert "--provenance=false" in build
    # With an unchanged image ID (the fake always reports the same one), no restart.
    assert not any("rollout restart" in c for c in fake_run.commands())
