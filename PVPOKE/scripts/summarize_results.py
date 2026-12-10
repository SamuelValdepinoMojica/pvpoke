"""Summarize finished runs into a table: win rate (mean +/- std over seeds) and convergence.

Looks for ``final_eval.json`` files (written by the training scripts) under a root folder.
Run names must look like ``<matchup>_<algo>_s<seed>`` (what launch_run.py generates).

Convergence = first evaluation step from which the win rate stays >= --threshold in every
later intermediate evaluation (read from models/evaluations.npz).

Usage:
    python PVPOKE/scripts/summarize_results.py                       # scans PVPOKE/outputs
    python PVPOKE/scripts/summarize_results.py --root PVPOKE/outputs/ppo --out results.md
"""
import argparse
import csv
import json
import re
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

ROOT_DIR = Path(__file__).resolve().parents[1]  # PVPOKE/
RUN_RE = re.compile(r"^(?P<matchup>.+)_(?P<algo>ppo|dqn|a2c)_s(?P<seed>\d+)$")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Summarize training runs (win rate mean +/- std over seeds).")
    p.add_argument("--root", default=str(ROOT_DIR / "outputs"), help="Folder to scan for final_eval.json")
    p.add_argument("--threshold", type=float, default=0.95, help="Win rate considered 'converged'")
    p.add_argument("--out", default=None, help="Also write the Markdown table to this file")
    p.add_argument("--csv", default=None, help="Also write one row per run to this CSV file")
    return p


def steps_to_converge(run_dir: Path, threshold: float):
    """First evaluation timestep after which every evaluation has win rate >= threshold."""
    npz = run_dir / "models" / "evaluations.npz"
    if not npz.exists():
        return None
    data = np.load(npz)
    timesteps, results = data["timesteps"], data["results"]
    win = (results > 0).mean(axis=1)
    ok = win >= threshold
    if len(ok) == 0 or not ok[-1]:
        return None
    first = len(ok) - 1
    while first > 0 and ok[first - 1]:
        first -= 1
    return int(timesteps[first])


def load_runs(root: Path, threshold: float) -> list:
    runs = {}
    for path in sorted(root.rglob("final_eval.json")):
        m = RUN_RE.match(path.parent.name)
        if not m:
            print(f"[skip] {path.parent.name}: name does not match <matchup>_<algo>_s<seed>")
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        key = (m["matchup"], m["algo"], int(m["seed"]))
        row = {
            "matchup": m["matchup"], "algo": m["algo"], "seed": int(m["seed"]),
            "win_rate": data["win_rate"], "tie_rate": data.get("tie_rate", 0.0),
            "mean_reward": data["mean_reward"], "episodes": data["episodes"],
            "converged_at": steps_to_converge(path.parent, threshold),
            "mtime": path.stat().st_mtime, "path": str(path.parent),
        }
        # Same (matchup, algo, seed) found twice: keep the most recent one.
        if key not in runs or row["mtime"] > runs[key]["mtime"]:
            runs[key] = row
    return list(runs.values())


def pct(values) -> str:
    v = np.asarray(values, dtype=float) * 100
    if len(v) == 1:
        return f"{v[0]:.1f}%"
    return f"{v.mean():.1f}% ± {v.std(ddof=1):.1f}"


def build_table(runs: list, threshold: float) -> str:
    groups = defaultdict(list)
    for r in runs:
        groups[(r["algo"], r["matchup"])].append(r)

    lines = [
        f"| Algorithm | Matchup | Win rate (mean ± std) | Seeds | Seeds at 100% | Converged (≥{threshold:.0%}) | Steps to converge (mean) |",
        "|---|---|---|---|---|---|---|",
    ]
    for (algo, matchup), rs in sorted(groups.items()):
        wins = [r["win_rate"] for r in rs]
        perfect = sum(1 for w in wins if w >= 1.0)
        conv = [r["converged_at"] for r in rs if r["converged_at"] is not None]
        conv_str = f"{np.mean(conv):,.0f}" if conv else "—"
        lines.append(
            f"| {algo.upper()} | {matchup} | {pct(wins)} | {len(rs)} | {perfect}/{len(rs)} "
            f"| {len(conv)}/{len(rs)} | {conv_str} |"
        )
    return "\n".join(lines)


def main() -> int:
    # The Windows console often uses cp1252, which cannot print "≥".
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    args = build_parser().parse_args()
    root = Path(args.root)
    runs = load_runs(root, args.threshold)
    if not runs:
        print(f"No finished runs found under {root} (looking for final_eval.json).")
        return 1

    table = build_table(runs, args.threshold)
    n_eps = sorted({r["episodes"] for r in runs})
    print(table)
    print(f"\n{len(runs)} runs; final evaluation episodes per run: {n_eps}. Std is the sample std across seeds.")

    if args.out:
        Path(args.out).write_text(table + "\n", encoding="utf-8")
        print(f"Markdown table written to {args.out}")
    if args.csv:
        fields = ["matchup", "algo", "seed", "win_rate", "tie_rate", "mean_reward", "episodes", "converged_at", "path"]
        with open(args.csv, "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, fieldnames=fields, extrasaction="ignore")
            writer.writeheader()
            writer.writerows(sorted(runs, key=lambda r: (r["algo"], r["matchup"], r["seed"])))
        print(f"Per-run CSV written to {args.csv}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
