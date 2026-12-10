"""Run a sweep of trainings (matchup x algorithm x seed), several in parallel.

Each job is a call to launch_run.py with its own --pair-id (a pool of ids is reused),
so every job gets its own headless browser and its own WebSocket pair.
Jobs that already finished (final_eval.json exists) are skipped, so an interrupted sweep
can be resumed.

While it runs it prints the overall progress (jobs done, elapsed, estimated time left) and,
every --status-every seconds, the progress of each running job. The per-job progress is read
from the "total_timesteps" lines that Stable Baselines 3 prints in each run's train.log
(the progress bar itself is only written at the end when the output goes to a file).

Usage:
    python PVPOKE/scripts/run_sweep.py PVPOKE/configs/sweep.example.yaml
    python PVPOKE/scripts/run_sweep.py PVPOKE/configs/sweep.example.yaml --dry-run
"""
import argparse
import queue
import re
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import yaml

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPTS_DIR.parent


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Run a training sweep from a YAML file.")
    p.add_argument("config", help="Path to the sweep YAML")
    p.add_argument("--parallel", type=int, default=None, help="Override 'parallel' from the YAML")
    p.add_argument("--dry-run", action="store_true", help="Only list the jobs")
    p.add_argument("--force", action="store_true", help="Rerun jobs even if they already finished")
    p.add_argument("--headed", action="store_true", help="Show browser windows")
    p.add_argument("--status-every", type=int, default=60,
                   help="Seconds between progress reports of the running jobs (0 = only when a job ends)")
    return p


def fmt_duration(seconds: float) -> str:
    seconds = int(max(seconds, 0))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m"
    return f"{secs}s"


STEPS_RE = re.compile(r"total_timesteps\s*\|\s*(\d+)")


def read_logged_steps(log_path: Path):
    """Latest 'total_timesteps' that Stable Baselines 3 printed in a run's train.log."""
    try:
        with open(log_path, "rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(size - 20_000, 0))
            text = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return None
    found = STEPS_RE.findall(text)
    return int(found[-1]) if found else None


def run_log_path(cfg: dict, job: dict, run_name: str) -> Path:
    base = Path(cfg["output_dir"]) / job["algo"] if cfg.get("output_dir") else ROOT_DIR / "outputs" / job["algo"]
    return base / run_name / "launcher" / "train.log"


def build_jobs(cfg: dict) -> list:
    jobs = []
    for matchup in cfg["matchups"]:
        for algo in cfg["algos"]:
            for seed in cfg["seeds"]:
                jobs.append({"matchup": matchup, "algo": algo, "seed": seed})
    return jobs


def job_command(cfg: dict, job: dict, pair_id: int, args) -> list:
    m = job["matchup"]
    cmd = [
        sys.executable, "-u", str(SCRIPTS_DIR / "launch_run.py"),
        "--algo", job["algo"],
        "--pair-id", str(pair_id),
        "--seed", str(job["seed"]),
        "--matchup-name", m["name"],
        "--timesteps", str(cfg.get("timesteps", 150_000)),
        "--n-evals", str(cfg.get("n_evals", 10)),
        "--eval-episodes", str(cfg.get("eval_episodes", 20)),
        "--final-eval-episodes", str(cfg.get("final_eval_episodes", 100)),
        "--battle-format", cfg.get("battle_format", "1v1"),
        "--observation-mode", cfg.get("observation_mode", "minimal"),
        "--league", cfg.get("league", "1500 gobattleleague"),
        "--quiet",
    ]
    if m.get("ally"):
        cmd += ["--ally", m["ally"]]
    if m.get("enemy"):
        cmd += ["--enemy", m["enemy"]]
    if cfg.get("output_dir"):
        cmd += ["--output-dir", str(Path(cfg["output_dir"]) / job["algo"])]
    if cfg.get("wandb"):
        cmd += ["--wandb", "--wandb-project", cfg.get("wandb_project", "pvpoke-rl")]
    if args.force:
        cmd.append("--force")
    if args.headed:
        cmd.append("--headed")
    cmd += [str(x) for x in cfg.get("extra_args", {}).get(job["algo"], [])]
    return cmd


def main() -> int:
    args = build_parser().parse_args()
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    jobs = build_jobs(cfg)
    parallel = args.parallel or cfg.get("parallel", 1)
    base_pair_id = cfg.get("base_pair_id", 10)

    print(f"Sweep '{cfg.get('name', Path(args.config).stem)}': {len(jobs)} jobs, {parallel} in parallel")
    if args.dry_run:
        for i, job in enumerate(jobs):
            print(" ", " ".join(job_command(cfg, job, base_pair_id + i % parallel, args)))
        return 0

    pair_ids: "queue.Queue[int]" = queue.Queue()
    for i in range(parallel):
        pair_ids.put(base_pair_id + i)

    total_steps = int(cfg.get("timesteps", 150_000))
    lock = threading.Lock()          # protects the state below and keeps printed lines together
    running = {}                     # run name -> {"start": time, "log": Path}
    durations = []                   # seconds of runs that really trained
    counters = {"done": 0}
    results = []
    t0 = time.time()

    def snapshot():
        """Progress of every running job: (name, steps, fraction, elapsed s, own ETA s). Lock held."""
        now = time.time()
        rows = []
        for name, info in running.items():
            steps = read_logged_steps(info["log"])
            frac = min(steps / total_steps, 1.0) if steps else None
            elapsed = now - info["start"]
            own_eta = elapsed * (1 - frac) / frac if frac and 0.02 <= frac < 1 else None
            rows.append((name, steps, frac, elapsed, own_eta))
        return rows

    def overall_eta(rows):
        """Rough time left for the whole sweep, or None if there is not enough data yet. Lock held."""
        if durations:
            avg = sum(durations) / len(durations)
        else:
            # No finished run yet: extrapolate from the running ones.
            guesses = [elapsed / frac for _, _, frac, elapsed, _ in rows if frac and frac >= 0.05]
            avg = sum(guesses) / len(guesses) if guesses else None
        if avg is None:
            return None
        queued = len(jobs) - counters["done"] - len(running)
        left = [(1 - (frac or 0)) * avg for _, _, frac, _, _ in rows]
        # Work left spread over the parallel slots; never less than the slowest running job.
        return max((queued * avg + sum(left)) / parallel, max(left, default=0))

    def print_status(detail: bool = True):
        rows = snapshot()
        eta = overall_eta(rows)
        eta_txt = f"~{fmt_duration(eta)} left" if eta is not None else "estimating time left..."
        print(f"[status] {counters['done']}/{len(jobs)} done | {len(running)} running | "
              f"elapsed {fmt_duration(time.time() - t0)} | {eta_txt}")
        if not detail:
            return
        for name, steps, frac, elapsed, own_eta in rows:
            if frac is None:
                print(f"    {name}: starting ({fmt_duration(elapsed)})")
            elif frac >= 1:
                print(f"    {name}: {steps:,}/{total_steps:,} steps, final evaluation")
            else:
                eta_part = f" | ETA {fmt_duration(own_eta)}" if own_eta is not None else ""
                print(f"    {name}: {frac:4.0%} ({steps:,}/{total_steps:,}){eta_part}")

    def run_job(job):
        name = f"{job['matchup']['name']}_{job['algo']}_s{job['seed']}"
        pair_id = pair_ids.get()          # blocks until a slot is free
        start = time.time()
        with lock:
            running[name] = {"start": start, "log": run_log_path(cfg, job, name)}
        try:
            proc = subprocess.run(job_command(cfg, job, pair_id, args),
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            seconds = time.time() - start
            with lock:
                running.pop(name, None)
                counters["done"] += 1
                if seconds > 30:          # runs skipped as "already finished" return almost instantly
                    durations.append(seconds)
                status = "ok" if proc.returncode == 0 else f"FAILED({proc.returncode})"
                print(f"[sweep] {name}: {status} ({seconds / 60:.1f} min, pair_id={pair_id})")
                if proc.returncode != 0:
                    print("\n".join(proc.stdout.splitlines()[-15:]))
                print_status(detail=False)
            return name, proc.returncode, seconds / 60
        finally:
            with lock:
                running.pop(name, None)
            pair_ids.put(pair_id)

    stop_status = threading.Event()

    def status_loop():
        while not stop_status.wait(args.status_every):
            with lock:
                if running:
                    print_status()

    if args.status_every > 0:
        threading.Thread(target=status_loop, daemon=True).start()

    try:
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            futures = [pool.submit(run_job, job) for job in jobs]
            for fut in as_completed(futures):
                results.append(fut.result())
    except KeyboardInterrupt:
        print("[sweep] interrupted; running jobs will be stopped by their launchers")
        return 130
    finally:
        stop_status.set()

    failed = [r for r in results if r[1] != 0]
    print(f"\n[sweep] done in {(time.time() - t0) / 60:.1f} min: {len(results) - len(failed)} ok, {len(failed)} failed")
    for name, code, _ in failed:
        print(f"  FAILED {name} (code {code})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
