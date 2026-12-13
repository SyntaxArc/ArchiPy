#!/usr/bin/env -S uv run --script
# /// script
# requires-python = ">=3.14,<4"
# dependencies = ["archipy[behave,redis,postgres,sqlalchemy,fastapi,dependency-injection]", "click>=8"]
#
# [tool.uv.sources]
# archipy = { path = "..", editable = true }
# archipy-redis = { path = "../packages/redis", editable = true }
# archipy-postgres = { path = "../packages/postgres", editable = true }
# ///

"""Execute Python examples from the quickstart, tutorials and upgrade guide."""

import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from uuid import uuid4

logger = logging.getLogger(__name__)


QUICKSTART = Path("docs/getting-started/quickstart.md")
UPGRADE = Path("docs/community/deprecations.md")


def fences(language: str) -> re.Pattern[str]:
    """Match complete fenced examples, including those nested inside tabs."""
    return re.compile(rf"^ *```{re.escape(language)}\n(.*?)^ *```[ \t]*$", re.MULTILINE | re.DOTALL)


PYTHON_FENCES = fences("python")


def example(page: Path, filename: str, language: str = "python") -> str:
    """Read the fenced example identified by its filename comment."""
    prefix = f"# {filename}\n"
    blocks = fences(language).findall(page.read_text(encoding="utf-8"))
    matches = [block for block in map(dedent, blocks) if block.startswith(prefix)]
    if len(matches) != 1:
        raise SystemExit(f"{page}: expected one example for {filename}")
    return matches[0]


def run_python(directory: Path, *args: str, env: dict[str, str] | None = None) -> str:
    """Run an example in a fresh interpreter using the current environment."""
    result = subprocess.run(
        [sys.executable, *args],
        cwd=directory,
        env=env,
        check=False,
        capture_output=True,
        text=True,
        timeout=20,
    )
    output = result.stdout + result.stderr
    if result.returncode:
        raise SystemExit(f"Example failed: {' '.join(args)}\n{output}")
    return output


def quickstart(directory: Path) -> None:
    """Check the documented CLI output and Redis TTL through the adapter."""
    for filename in ("configs/app_config.py", "adapters/cache_adapter.py", "logics/user_logic.py", "manage.py"):
        target = directory / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(example(QUICKSTART, filename), encoding="utf-8")

    user_id = f"docs-smoke-{uuid4().hex}"
    output = run_python(directory, "manage.py", "run", user_id)
    cache_misses = [line for line in output.splitlines() if f"Cache miss — fetching user {user_id}" in line]
    responses = [line for line in output.splitlines() if line == f"INFO:__main__:User-{user_id}"]
    if len(cache_misses) != 1 or len(responses) != 2:
        raise SystemExit(f"Expected one cache miss and two matching results:\n{output}")

    key = f"user:name:{user_id}"
    run_python(
        directory,
        "-c",
        "import configs.app_config\n"
        "from adapters.cache_adapter import redis\n"
        "import sys\n"
        "key = sys.argv[1]\n"
        "ttl = redis.ttl(key)\n"
        "redis.delete(key)\n"
        "if not 0 < ttl <= 60:\n"
        "    raise SystemExit(f'Expected a cache TTL between 1 and 60 seconds, found {ttl}')\n",
        key,
    )


def tutorials(directory: Path) -> None:
    """Verify nested configuration and the sync and async Redis round trips."""
    settings = example(Path("docs/tutorials/config_management.md"), "settings_demo.py")
    output = run_python(
        directory,
        "-c",
        settings,
        env={**os.environ, "APP_NAME": "inventory", "PAGINATION__MAX_ITEMS": "500"},
    )
    if "Service inventory at /v1\nPage limit 500\nCount threshold 500" not in output:
        raise SystemExit(f"Unexpected settings tutorial output:\n{output}")

    for filename in ("redis_demo.py", "async_redis_demo.py"):
        code = example(Path("docs/tutorials/adapters/redis.md"), filename)
        output = run_python(directory, "-c", code)
        match = re.search(r"Value ready\nTTL (\d+)\nAfter deletion None", output)
        if not match or not 0 < int(match[1]) <= 60:
            raise SystemExit(f"Unexpected {filename} output:\n{output}")


def upgrade(directory: Path) -> None:
    """Verify that the documented replacement decorator and Redis TLS setting work."""
    retry = example(UPGRADE, "retry_example.py")
    run_python(
        directory,
        "-c",
        f"{retry}\nif result != 'ready':\n    raise SystemExit('Retry example did not recover')\n",
    )

    tls = example(UPGRADE, "redis_tls.py")
    run_python(
        directory,
        "-c",
        f"{tls}\nif not redis_tls_enabled:\n    raise SystemExit('Nested Redis TLS env var was ignored')\n",
        env={**os.environ, "REDIS__TLS__IS_ENABLED": "true"},
    )


def user_service(directory: Path, dsn: str) -> None:
    """Run the complete example against a disposable PostgreSQL database and Redis."""
    page = Path("docs/getting-started/complete_user_example.md")
    app = directory / "my_app"
    for block in PYTHON_FENCES.findall(page.read_text(encoding="utf-8")):
        filename = block.splitlines()[0].removeprefix("# ")
        if not re.fullmatch(r"(?:\w+/)*\w+\.py", filename):
            raise SystemExit(f"Expected a relative Python filename in {page}: {filename}")
        target = (directory if filename == "manage.py" else app) / filename
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(block, encoding="utf-8")

    env = {**os.environ, "PYTHONPATH": str(app), "POSTGRES_SQLALCHEMY__POSTGRES_DSN": dsn}
    run_python(directory, "manage.py", "init-db", env=env)
    testing = Path("docs/tutorials/testing_strategy.md")
    feature = "features/user_management.feature"
    steps = "features/steps/user_steps.py"
    (directory / steps).parent.mkdir(parents=True)
    (directory / steps).write_text(example(testing, steps), encoding="utf-8")
    (directory / feature).write_text(example(testing, feature, "gherkin"), encoding="utf-8")
    run_python(directory, "-m", "behave", feature, env={**env, "PYTHONPATH": os.pathsep.join((".", str(app)))})
    logger.info("Data table scenario passed")
    run_python(
        directory,
        "-c",
        """from uuid import uuid4

from fastapi.testclient import TestClient
from manage import create_app
from archipy.adapters.redis.adapters import RedisAdapter

name = uuid4().hex
payload = {"username": name, "email": f"{name}@example.org"}
url = "/api/v1/users/"
with TestClient(create_app()) as client:
    created = client.post(url, json=payload)
    assert created.status_code == 201, created.text
    user_id = created.json()["id"]
    cache = RedisAdapter()
    key = f"user:{user_id}"
    assert cache.get(key) is None
    for _ in range(2):
        result = client.get(url + user_id)
        assert result.status_code == 200 and result.json() == {"id": user_id, **payload}, result.text
        assert cache.ttl(key) > 0
    duplicate = client.post(url, json=payload)
    assert duplicate.status_code == 409, duplicate.text
""",
        env=env,
    )


def main() -> None:
    """Run the docs smoke checks without reusing project or Redis state."""
    with TemporaryDirectory(prefix="archipy-docs-examples-") as directory:
        root = Path(directory)
        quickstart(root)
        tutorials(root)
        upgrade(root)
        if dsn := os.environ.get("DOCS_POSTGRES_DSN"):
            user_service(root / "service", dsn)
            logger.info("User registration, cache and conflict examples passed.")
    logger.info("Quickstart, configuration, Redis and 6.0 upgrade examples passed.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    try:
        main()
    except SystemExit as exc:
        if isinstance(exc.code, str):
            logger.error("%s", exc.code)
            raise SystemExit(1) from None
        raise
