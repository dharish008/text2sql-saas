"""Developer command: run text2sql locally in a kind cluster (contracts/dev-cli.md).

Usage:  uv run tools/dev.py check-prereqs | up | status | down | reset

Standard library only, so it works on a fresh clone before anything is
installed, in PowerShell on Windows and in bash on Linux CI (research R8).

Rules (contracts/dev-cli.md):
- every external command is a list of arguments, never a shell string;
- kubectl always targets the kind cluster explicitly, never the current context;
- the database password is only ever passed on stdin, never printed or written.
"""

import argparse
import re
import secrets
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Sequence
from pathlib import Path

CLUSTER = "text2sql"
CONTEXT = f"kind-{CLUSTER}"  # the kubeconfig context kind creates for the cluster
NAMESPACE = "text2sql"
IMAGE = "text2sql:dev"
HEALTH_URL = "http://localhost:8000/health"
HEALTH_TIMEOUT_SECONDS = 5 * 60
# The kind version decides the Kubernetes version (research R17), so older kind
# versions get a warning. Keep this equal to the kind version CI uses (research R8)
# and to the value in CONTRIBUTING.md.
MIN_KIND_VERSION = "0.33.0"

ROOT = Path(__file__).resolve().parents[1]
KIND_CONFIG = ROOT / "deploy" / "kind-config.yaml"
MANIFESTS = ROOT / "deploy" / "k8s"

INSTALL_LINKS = {
    "docker": "https://docs.docker.com/desktop/setup/install/windows-install/",
    "kind": "https://kind.sigs.k8s.io/docs/user/quick-start/#installation",
    "kubectl": "https://kubernetes.io/docs/tasks/tools/",
    "uv": "https://docs.astral.sh/uv/getting-started/installation/",
    "git": "https://git-scm.com/downloads",
}


class StepFailed(Exception):
    """A step of `up` failed; the message names the step."""


# --- running commands -------------------------------------------------------


def tool(name: str) -> str:
    """Return the full path of a command-line tool.

    Using the full path (not just "kind") means Windows cannot pick up a
    same-named program from the current folder by mistake.
    """
    path = shutil.which(name)
    if path is None:
        raise StepFailed(f"{name} is not installed: {INSTALL_LINKS[name]}")
    return path


def run(args: Sequence[str], *, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    """Run one command and capture its output. Never uses a shell.

    The arguments are a list built only by this script, so no text is ever
    interpreted by a shell (no injection). check=False: callers decide what a
    non-zero exit code means.
    """
    return subprocess.run(  # noqa: S603 - list args built by this script; no shell
        list(args), input=stdin, capture_output=True, text=True, check=False
    )


def kubectl(*args: str, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    """kubectl, always pointed at our kind cluster, never the current context."""
    return run([tool("kubectl"), "--context", CONTEXT, *args], stdin=stdin)


def step(name: str, result: subprocess.CompletedProcess[str], *, show_error: bool = True) -> None:
    """Stop `up` with a message naming the step if the command failed."""
    if result.returncode != 0:
        detail = f"\n{result.stderr.strip()}" if show_error and result.stderr else ""
        raise StepFailed(f"{name}{detail}")
    print(f"done: {name}")


# --- check-prereqs ----------------------------------------------------------


def version_tuple(text: str) -> tuple[int, ...]:
    """'0.33.0' -> (0, 33, 0), so versions compare as numbers, not as text."""
    return tuple(int(part) for part in text.split("."))


def check_prereqs() -> int:
    """Print OK/MISSING per tool; 0 if all present and Docker is running, else 1."""
    ok = True
    for name, link in INSTALL_LINKS.items():
        if shutil.which(name):
            print(f"OK: {name}")
        else:
            print(f"MISSING: {name} — install: {link}")
            ok = False
    if not ok:
        return 1

    if run([tool("docker"), "info"]).returncode != 0:
        print("MISSING: a running Docker — start Docker Desktop, then try again")
        return 1
    print("OK: Docker is running")

    found = re.search(r"v(\d+\.\d+\.\d+)", run([tool("kind"), "version"]).stdout)
    if found and version_tuple(found.group(1)) < version_tuple(MIN_KIND_VERSION):
        # A warning only: an older kind still works, with an older Kubernetes.
        print(
            f"WARNING: kind {found.group(1)} is older than {MIN_KIND_VERSION}; "
            f"upgrade: {INSTALL_LINKS['kind']}"
        )
    return 0


# --- up -----------------------------------------------------------------------


def secret_manifest(password: str) -> str:
    """The Secret as YAML text, for kubectl to read from stdin (never a file)."""
    return (
        "apiVersion: v1\n"
        "kind: Secret\n"
        "metadata:\n"
        "  name: text2sql-db\n"
        f"  namespace: {NAMESPACE}\n"
        "type: Opaque\n"
        "stringData:\n"
        f'  password: "{password}"\n'
    )


def fetch_health() -> tuple[int, str] | None:
    """GET /health. Returns (status code, body), or None if nothing answers yet."""
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=5) as response:  # noqa: S310 - fixed http://localhost URL
            return response.status, response.read().decode()
    except urllib.error.HTTPError as error:  # 503 and friends still have a body
        return error.code, error.read().decode()
    except OSError:  # connection refused, reset, timed out...
        return None


def image_id() -> str:
    """The current ID of the app image, or "" if it does not exist yet."""
    result = run([tool("docker"), "image", "inspect", "--format", "{{.Id}}", IMAGE])
    return result.stdout.strip() if result.returncode == 0 else ""


def cluster_exists() -> bool:
    clusters = run([tool("kind"), "get", "clusters"]).stdout.split()
    return CLUSTER in clusters


def up() -> int:
    """Create or reuse the cluster, deploy the app and wait until it is healthy."""
    if check_prereqs() != 0:
        return 1
    try:
        # 1. Cluster: create it, or reuse it if its node is Ready.
        if cluster_exists():
            ready = kubectl("wait", "--for=condition=Ready", "nodes", "--all", "--timeout=30s")
            if ready.returncode != 0:
                raise StepFailed(
                    "the existing cluster is not Ready (probably half-created by an "
                    "interrupted run). Run: uv run tools/dev.py reset"
                )
            print(f"done: reuse cluster {CLUSTER}")
        else:
            step(
                "create the kind cluster",
                run(
                    [
                        tool("kind"),
                        "create",
                        "cluster",
                        "--name",
                        CLUSTER,
                        "--config",
                        str(KIND_CONFIG),
                        "--wait",
                        "120s",
                    ]
                ),
            )

        # 2. Image: build it and load it into the cluster's node.
        before = image_id()
        # --provenance=false: Docker Desktop otherwise attaches a timestamped build
        # record, giving every build a new image ID even when nothing changed.
        step(
            "build the app image",
            run([tool("docker"), "build", "--provenance=false", "-t", IMAGE, str(ROOT)]),
        )
        step(
            "load the image into kind",
            run([tool("kind"), "load", "docker-image", IMAGE, "--name", CLUSTER]),
        )

        # 3. Secret: created once with a random password, passed on stdin only.
        step("create the namespace", kubectl("apply", "-f", str(MANIFESTS / "namespace.yaml")))
        if kubectl("get", "secret", "text2sql-db", "-n", NAMESPACE).returncode != 0:
            password = secrets.token_urlsafe(24)
            step(
                "create the database Secret",
                kubectl("apply", "-f", "-", stdin=secret_manifest(password)),
                show_error=False,  # an error here could quote what it was given
            )

        # 4. Everything else, then wait for both deployments to be ready.
        step("apply the manifests", kubectl("apply", "-k", str(MANIFESTS)))
        if before and image_id() != before:
            # Same tag, new code: restart the API so it runs the new image.
            step(
                "restart the API with the new image",
                kubectl("rollout", "restart", "deployment/text2sql-api", "-n", NAMESPACE),
            )
        for deployment in ("postgres", "text2sql-api"):
            step(
                f"wait for {deployment}",
                kubectl(
                    "rollout",
                    "status",
                    f"deployment/{deployment}",
                    "-n",
                    NAMESPACE,
                    "--timeout=300s",
                ),
            )

        # 5. Poll /health until it is healthy or the time runs out.
        deadline = time.monotonic() + HEALTH_TIMEOUT_SECONDS
        while time.monotonic() < deadline:
            answer = fetch_health()
            if answer is not None and answer[0] == 200:
                print(answer[1])
                print(f"text2sql is healthy at {HEALTH_URL}")
                return 0
            time.sleep(3)
        raise StepFailed(f"wait for a healthy {HEALTH_URL} (5 minutes passed)")
    except StepFailed as failure:
        print(f"FAILED: {failure}")
        return 1


# --- status, down, reset --------------------------------------------------------


def status() -> int:
    """Show whether the cluster exists, its pods and /health. 0 if healthy."""
    if not cluster_exists():
        print(f"cluster {CLUSTER}: not found. Run: uv run tools/dev.py up")
        return 1
    print(f"cluster {CLUSTER}: exists")
    print(kubectl("get", "pods", "-n", NAMESPACE).stdout.strip())
    answer = fetch_health()
    if answer is None:
        print(f"{HEALTH_URL}: no answer")
        return 1
    print(f"{HEALTH_URL}: {answer[0]} {answer[1]}")
    return 0 if answer[0] == 200 else 1


def down() -> int:
    """Delete the cluster. Succeeds if it is already gone."""
    run([tool("kind"), "delete", "cluster", "--name", CLUSTER])
    print(f"cluster {CLUSTER}: deleted")
    return 0


def reset() -> int:
    """Start from scratch: down, then up (wipes the disposable database)."""
    down()
    return up()


# --- entry point ----------------------------------------------------------------


COMMANDS = {
    "check-prereqs": check_prereqs,
    "up": up,
    "status": status,
    "down": down,
    "reset": reset,
}


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tools/dev.py", description="Run text2sql locally in a kind cluster."
    )
    parser.add_argument("command", choices=COMMANDS)
    command = parser.parse_args(argv).command
    try:
        return COMMANDS[command]()
    except StepFailed as failure:  # e.g. a tool disappeared while running
        print(f"FAILED: {failure}")
        return 1


if __name__ == "__main__":
    sys.exit(main())
