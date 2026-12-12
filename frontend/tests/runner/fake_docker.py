"""Подмена Docker CLI: записывает аргументы и имитирует исход команды без Docker."""

import os
import shlex
import sys
from pathlib import Path

COMPOSE_ACTIONS = ("config", "build", "up", "run", "down")


def _simulate_e2e_artifact_write() -> None:
    """Оставляет маркер на хосте вместо настоящего скриншота."""
    results_dir = Path(os.environ["PLAYWRIGHT_HOST_RESULTS_DIR"])
    expected_group_id = os.environ["PLAYWRIGHT_HOST_RESULTS_DIR_GROUP_ID"]
    if str(results_dir.stat().st_gid) != expected_group_id:
        raise SystemExit("Expected the host results directory group.")
    (results_dir / "playwright-result.marker").touch()


def main() -> int:
    args = sys.argv[1:]
    with Path(os.environ["STUB_LOG"]).open("a", encoding="utf-8") as log:
        print(shlex.join(args), file=log)

    if "DOCKER_HOST" in os.environ or "DOCKER_CONTEXT" in os.environ:
        raise SystemExit("Docker must receive the selected socket via --host only.")
    if args[:2] == ["context", "inspect"]:
        print(os.environ["STUB_SOCKET"])
        return 0
    if args[:2] != ["--host", os.environ["STUB_SOCKET"]]:
        raise SystemExit("Expected an explicit local Docker socket.")

    match args[2:]:
        case ["build", *_]:
            step = "image_build"
        case ["run", *_, "--list"]:
            step = "list"
        case ["run", *_]:
            step = "browser"
        case ["compose", *options]:
            step = next((arg for arg in options if arg in COMPOSE_ACTIONS), "")
            if not step:
                raise SystemExit("Unexpected Compose command.")
        case _:
            raise SystemExit("Unexpected Docker command.")

    status = int(os.environ.get(f"STUB_{step.upper()}_STATUS", "0"))
    if step == "list" and status == 1:
        print("Error: No tests found", file=sys.stderr)
    if step == "run":
        _simulate_e2e_artifact_write()
        if signum := os.environ.get("STUB_RUN_SIGNAL"):
            # Родитель — отдельный процесс раннера, а не pytest.
            os.kill(os.getppid(), int(signum))
    return status


if __name__ == "__main__":
    raise SystemExit(main())
