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

PAIRS = (("sqlalchemy>=2.1.10", "opentelemetry-instrumentation-sqlalchemy[instruments]>=0.67b1"),)


def main() -> int:
    """Run uv's resolver for each library and instrumentor pair."""
    status = 0
    for library, instrumentor in PAIRS:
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
        elif "No solution found" in result.stdout:
            print(f"CONFLICT: {instrumentor} with {library}")
            status = 1
        else:
            print(f"CHECK FAILED for {instrumentor}:\n{result.stdout}", end="")
            return 2
    return status


if __name__ == "__main__":
    raise SystemExit(main())
