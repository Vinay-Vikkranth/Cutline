"""Launch a temporary loopback instance and drive the real browser workflow."""

from pathlib import Path
import socket
import subprocess
import sys
import tempfile
import threading
import time

import uvicorn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import app  # noqa: E402


def run(folder):
    app.configure_event_loop()
    app.DATA = folder / "projects"
    api = app.app
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        server = uvicorn.Server(
            uvicorn.Config(api, log_level="warning", proxy_headers=False)
        )
        worker = threading.Thread(
            target=server.run, kwargs={"sockets": [sock]}, daemon=True
        )
        worker.start()
        try:
            deadline = time.monotonic() + 30
            while not server.started:
                if not worker.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Temporary server did not start")
                time.sleep(0.05)
            subprocess.run(
                ["node", "tests/ui.cjs", url, str(folder)],
                cwd=ROOT,
                check=True,
                timeout=240,
            )
        finally:
            server.should_exit = True
            worker.join(60)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as folder:
        run(Path(folder))
