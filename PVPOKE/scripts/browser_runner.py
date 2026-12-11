"""Open the PvPoke training page in a (headless) Chromium and start "Train Fast".

Prototype to automate the browser side of training. It does NOT start the Python
training script: run that yourself with the same --pair-id.

Teams are RANDOM (the "Random" button for your side, "Random" team method for
the opponent). Picking a specific matchup is not supported yet.

Example:
    python PVPOKE/scripts/browser_runner.py --pair-id 0 --duration 180
    python PVPOKE/scripts/browser_runner.py --pair-id 0 --headed   # see the window
"""
import argparse
import json
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

# Chrome throttles timers in hidden/background pages to ~1/s. The simulator relies
# on setInterval/setTimeout, so these flags keep it running at full speed.
CHROMIUM_ARGS = [
    "--disable-background-timer-throttling",
    "--disable-renderer-backgrounding",
    "--disable-backgrounding-occluded-windows",
]


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Drive the PvPoke training page with Playwright.")
    p.add_argument("--base-url", default="http://localhost/pvpoke/src/train/")
    p.add_argument("--pair-id", type=int, default=0)
    p.add_argument("--battle-format", default="1v1", choices=["1v1", "3v3"])
    p.add_argument("--league", default="1500 gobattleleague", help="Value of the league select")
    p.add_argument("--difficulty", default="3", help="0 Novice, 1 Rival, 2 Elite, 3 Champion")
    p.add_argument("--ally", default=None,
                   help="Your team as CSV lines separated by ';' (e.g. \"mantine,WING_ATTACK,AERIAL_ACE,BUBBLE_BEAM\"). Default: random")
    p.add_argument("--enemy", default=None,
                   help="Opponent team, same format as --ally. Default: random")
    p.add_argument("--speed", default="fast", choices=["fast", "evaluate"],
                   help="fast: for training. evaluate: slower and animated, to watch (from the next reset on)")
    p.add_argument("--screenshot", default=None, help="Save a screenshot of the battle page to this path")
    p.add_argument("--headed", action="store_true", help="Show the browser window")
    p.add_argument("--duration", type=int, default=180, help="Seconds to keep the page open (0 = until Ctrl+C)")
    p.add_argument("--report-every", type=int, default=10, help="Seconds between speed reports")
    p.add_argument("--ready-file", default=None,
                   help="Create this file once the battle has started (used by launch_run.py)")
    p.add_argument("--stop-file", default=None,
                   help="Close the browser as soon as this file exists (used by launch_run.py)")
    return p


def import_team(page, index: int, csv: str) -> None:
    """Fill a team through the selector's Import/Export dialog.

    index 0 = your team, 1 = opponent (only visible when team method is Manual).
    """
    lines = "\n".join(part.strip() for part in csv.split(";") if part.strip())
    page.locator(".export-btn:visible").nth(index).click()
    page.locator(".modal textarea.list-text").fill(lines)
    page.locator(".modal .button.import").click()
    page.wait_for_selector(".modal", state="detached", timeout=5000)


def main() -> None:
    args = build_parser().parse_args()
    url = f"{args.base_url}?pair_id={args.pair_id}"

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=not args.headed, args=CHROMIUM_ARGS)
        page = browser.new_page()

        counters = {"sent": 0, "received": 0}
        first_state = {}

        def on_sent(payload):
            counters["sent"] += 1
            first_state.setdefault("payload", payload)

        def on_ws(ws):
            print(f"[ws] opened {ws.url}")
            ws.on("framesent", on_sent)
            ws.on("framereceived", lambda _: counters.__setitem__("received", counters["received"] + 1))
            ws.on("close", lambda _: print("[ws] closed"))

        page.on("websocket", on_ws)
        page.on("pageerror", lambda e: print(f"[page error] {e}"))

        print(f"Opening {url} ({'headed' if args.headed else 'headless'})")
        page.goto(url, wait_until="networkidle")

        # Setup: mode, league, difficulty, random teams
        # League first: some cups force the mode back to 3v3, so mode must come after it.
        page.select_option("select.league-cup-select", args.league)
        page.select_option("select.mode-select", args.battle_format)
        page.select_option("select.difficulty-select", args.difficulty)
        page.select_option("select.team-method-select", "manual" if args.enemy else "random")
        page.wait_for_timeout(1500)  # ranking data / multiselect settle

        if args.ally:
            import_team(page, 0, args.ally)
        else:
            page.locator("a.random:visible").first.click()   # random team for your side
        if args.enemy:
            import_team(page, 1, args.enemy)
        page.wait_for_timeout(2000)

        counts = page.locator(".poke-count:visible").all_inner_texts()
        print(f"Team sizes (ally, enemy): {counts}")

        print("Clicking Train Fast")
        page.click("button.battle-btn-fast")
        if args.speed == "evaluate":
            # "Train Fast" is still needed to start the pause-and-wait mode; the selector then
            # changes the timers, which apply to the battle created by the next reset.
            page.select_option("#train-selector", "train-150")

        # Verify the real teams from the first state the page sends to Python.
        for _ in range(100):
            if "payload" in first_state:
                break
            page.wait_for_timeout(100)
        if "payload" in first_state:
            try:
                state = json.loads(first_state["payload"]).get("state", {})
                for side in ("teamAlly", "teamEnemy"):
                    team = state.get(side, {})
                    mons = [(k, v.get("dex"), v.get("hpMax")) for k, v in team.items()
                            if k.startswith("pokemon") and isinstance(v, dict)]
                    print(f"[state] {side}: (slot, dex, hpMax) = {mons}")
            except Exception as exc:  # noqa: BLE001
                print(f"[state] could not parse first frame: {exc}")

        if args.screenshot:
            page.wait_for_timeout(8000)
            page.screenshot(path=args.screenshot)
            print(f"Screenshot saved to {args.screenshot}")

        if args.ready_file:
            Path(args.ready_file).write_text("ready")

        start = time.time()
        last_t, last_sent = start, 0
        try:
            while args.duration == 0 or time.time() - start < args.duration:
                # Poll the stop file every second so we close promptly.
                for _ in range(args.report_every):
                    if args.stop_file and Path(args.stop_file).exists():
                        print("Stop file found, closing browser")
                        return
                    page.wait_for_timeout(1000)
                now = time.time()
                sent = counters["sent"]
                rate = (sent - last_sent) / (now - last_t)
                print(f"[{now - start:6.0f}s] states sent: {sent:7d} | {rate:6.1f}/s | actions received: {counters['received']}")
                last_t, last_sent = now, sent
        except KeyboardInterrupt:
            print("Interrupted")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
