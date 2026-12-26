"""Open the local app after checking that the right service is listening."""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import build_opener, ProxyHandler
import webbrowser

BASE = "http://127.0.0.1:8766/"
ROOT = Path(__file__).resolve().parent
CLIENT = build_opener(ProxyHandler({}))


def ready():
    try:
        with CLIENT.open(BASE + "api/status", timeout=2) as r:
            data = json.load(r)
        return "transcriber" in data and "embedder" in data
    except (ValueError, OSError):
        return False


def main():
    os.chdir(ROOT)
    child = None
    if not ready():
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", 8766)) == 0:
                raise SystemExit("Another service occupies port 8766.")
        print("Starting cutline locally. Keep this window open. Press Ctrl+C to stop.")
        child = subprocess.Popen([sys.executable, "-B", "app.py"])
    try:
        for _ in range(100):
            if ready():
                print("Ready at", BASE, flush=True)
                if "--check" not in sys.argv:
                    webbrowser.open(BASE)
                if child and "--check" not in sys.argv:
                    return child.wait()
                return 0
            if child and child.poll() is not None:
                raise SystemExit("Startup failed. See the message above.")
            time.sleep(0.35)
        raise SystemExit("The local service did not respond. Check installation.")
    except KeyboardInterrupt:
        return 0
    finally:
        if child and child.poll() is None:
            child.terminate()
            child.wait()


if __name__ == "__main__":
    sys.exit(main())
