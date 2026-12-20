#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14,<4"
# dependencies = []
# ///

"""Check that OpenTelemetry instrumentors support the libraries ArchiPy requires.

Resolve each library together with its instrumentor's optional "instruments" extra
to check version compatibility.

Exit codes:
    0: All pairs resolve.
    1: A library and instrumentor pair has conflicting requirements.
    2: The check failed, for example because of a network or index error.
"""

import subprocess
import sys
import tomllib
from pathlib import Path


def instrumentor_pairs() -> tuple[tuple[str, str], ...]:
    """Use the package requirements shipped in the workspace manifest."""
    root = Path(__file__).resolve().parents[1]
    with (root / "pyproject.toml").open("rb") as source:
        extras = tomllib.load(source)["project"]["optional-dependencies"]

    pairs = []
    # Only use instrumentors offering the "instruments" extra. "instruments-any"
    # would install mutually exclusive drivers together (e.g. Cassandra and Scylla).
    for extra, library in (
        ("sqlalchemy", "sqlalchemy"),
        ("grpc", "grpcio"),
        ("redis", "redis"),
        ("kafka", "confluent-kafka"),
    ):
        requirements = extras[extra]
        if extra in {"redis", "kafka"}:
            with (root / "packages" / extra / "pyproject.toml").open("rb") as source:
                requirements = tomllib.load(source)["project"]["dependencies"]
        requirement = next(req for req in requirements if req.startswith((f"{library}>=", f"{library}[")))
        instrumentor = next(req for req in extras[f"otel-{extra}"] if req.startswith("opentelemetry-instrumentation-"))
        pairs.append((requirement, instrumentor.replace(">=", "[instruments]>=", 1)))
    return tuple(pairs)


def main() -> int:
    """Run uv's resolver for each library and instrumentor pair."""
    status = 0
    for library, instrumentor in instrumentor_pairs():
        result = subprocess.run(
            ["uv", "pip", "compile", "--python", sys.executable, "--no-header", "--quiet", "-"],
            input=f"{library}\n{instrumentor}\n",
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            check=False,
        )
        if result.returncode == 0:
            print(f"SUPPORTED: {instrumentor} resolves with {library}.")
        elif "No solution found" in result.stdout and "network was disabled" not in result.stdout:
            print(f"CONFLICT: {instrumentor} with {library}")
            status = 1
        else:
            print(f"CHECK FAILED for {instrumentor}:\n{result.stdout}", end="")
            return 2
    return status


if __name__ == "__main__":
    raise SystemExit(main())
