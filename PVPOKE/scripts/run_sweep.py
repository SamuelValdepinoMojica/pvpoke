"""Run a sweep of trainings (matchup x algorithm x seed), several in parallel.

Each job is a call to launch_run.py with its own --pair-id (a pool of ids is reused),
so every job gets its own headless browser and its own WebSocket pair.
Jobs whose final model already exists are skipped, so an interrupted sweep can be resumed.

Usage:
    python PVPOKE/scripts/run_sweep.py PVPOKE/configs/sweep.example.yaml
    python PVPOKE/scripts/run_sweep.py PVPOKE/configs/sweep.example.yaml --dry-run
"""
import argparse
import queue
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
    p.add_argument("--force", action="store_true", help="Rerun jobs even if their final model exists")
    p.add_argument("--headed", action="store_true", help="Show browser windows")
    return p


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
    print_lock = threading.Lock()
    results = []

    def run_job(job):
        name = f"{job['matchup']['name']}_{job['algo']}_s{job['seed']}"
        pair_id = pair_ids.get()          # blocks until a slot is free
        try:
            start = time.time()
            proc = subprocess.run(job_command(cfg, job, pair_id, args),
                                  stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            minutes = (time.time() - start) / 60
            with print_lock:
                status = "ok" if proc.returncode == 0 else f"FAILED({proc.returncode})"
                print(f"[sweep] {name}: {status} ({minutes:.1f} min, pair_id={pair_id})")
                if proc.returncode != 0:
                    print("\n".join(proc.stdout.splitlines()[-15:]))
            return name, proc.returncode, minutes
        finally:
            pair_ids.put(pair_id)

    t0 = time.time()
    try:
        with ThreadPoolExecutor(max_workers=parallel) as pool:
            futures = [pool.submit(run_job, job) for job in jobs]
            for fut in as_completed(futures):
                results.append(fut.result())
    except KeyboardInterrupt:
        print("[sweep] interrupted; running jobs will be stopped by their launchers")
        return 130

    failed = [r for r in results if r[1] != 0]
    print(f"\n[sweep] done in {(time.time() - t0) / 60:.1f} min: {len(results) - len(failed)} ok, {len(failed)} failed")
    for name, code, _ in failed:
        print(f"  FAILED {name} (code {code})")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
