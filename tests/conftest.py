"""Shared test fixtures.

`mosquitto_broker` spins up a real, ephemeral local Mosquitto instance
for the whole test session — on a dedicated port, never 1883, so it
never touches any real/production broker on the machine running tests.
Same fixture as the main auping-connect-bridge project's
tests/conftest.py, duplicated here since this package is deliberately
standalone rather than sharing test infrastructure across repos.

Requires the `mosquitto` binary on PATH. Tests using this fixture are
skipped — not failed — when it isn't available.
"""

from __future__ import annotations

import os
import shutil
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

MOSQUITTO_TEST_PORT = 18831  # distinct from the main project's test port too


def _wait_until_accepting_connections(port: int, timeout_seconds: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_seconds
    last_error: OSError | None = None
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("localhost", port), timeout=0.2):
                return
        except OSError as exc:
            last_error = exc
            time.sleep(0.05)
    raise TimeoutError(f"mosquitto did not start accepting connections: {last_error}")


@pytest.fixture(scope="session")
def mosquitto_broker() -> Iterator[int]:
    # GitHub Actions already provides a Mosquitto service.
    if os.environ.get("GITHUB_ACTIONS") == "true":
        yield 1883
        return

    # Locally, start our own Mosquitto broker.
    mosquitto_path = shutil.which("mosquitto")
    if mosquitto_path is None:
        pytest.skip("mosquitto is not installed; skipping tests that need a real broker")

    with tempfile.TemporaryDirectory() as tmpdir:
        conf_path = Path(tmpdir) / "mosquitto.conf"
        conf_path.write_text(
            f"listener {MOSQUITTO_TEST_PORT}\nallow_anonymous true\n"
        )

        process = subprocess.Popen(
            [mosquitto_path, "-c", str(conf_path)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            _wait_until_accepting_connections(MOSQUITTO_TEST_PORT)
            yield MOSQUITTO_TEST_PORT
        finally:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
