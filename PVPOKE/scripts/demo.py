"""Watch the fixed model play: one command opens the battle window and plays it.

It starts browser_runner.py, waits for the battle, runs eval_check.py and closes
the browser. The Docker stack must be running.

Usage:
    python PVPOKE/scripts/demo.py
    python PVPOKE/scripts/demo.py --episodes 10
"""
import argparse
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent


def main() -> int:
    p = argparse.ArgumentParser(description="Open the battle window and watch the model play.")
    p.add_argument("--episodes", type=int, default=5)
    p.add_argument("--pair-id", type=int, default=0)
    p.add_argument("--speed", default="evaluate", choices=["evaluate", "fast"],
                   help="evaluate: slower and animated, so it can be watched")
    p.add_argument("--headless", action="store_true", help="Do not show the window")
    args = p.parse_args()

    with tempfile.TemporaryDirectory() as tmp:
        ready, stop = Path(tmp) / "ready", Path(tmp) / "stop"
        browser_cmd = [sys.executable, str(SCRIPTS_DIR / "browser_runner.py"),
                       "--pair-id", str(args.pair_id), "--ally", "mantine", "--enemy", "gligar",
                       "--speed", args.speed,
                       "--ready-file", str(ready), "--stop-file", str(stop), "--duration", "0"]
        if not args.headless:
            browser_cmd.append("--headed")
        browser = subprocess.Popen(browser_cmd)
        try:
            deadline = time.time() + 90
            while not ready.exists():
                if browser.poll() is not None or time.time() > deadline:
                    print("The battle did not start. Is Docker running? (docker compose up -d)")
                    return 1
                time.sleep(0.5)
            return subprocess.call([sys.executable, str(SCRIPTS_DIR / "eval_check.py"),
                                    "--pair-id", str(args.pair_id),
                                    "--episodes", str(args.episodes), "--min-wins", "0"])
        finally:
            stop.write_text("stop")
            try:
                browser.wait(timeout=20)
            except subprocess.TimeoutExpired:
                browser.kill()


if __name__ == "__main__":
    sys.exit(main())
