"""Launch ONE complete training run: headless browser + training script.

1. Starts browser_runner.py (headless Chromium) with the matchup and waits until the
   battle is ready.
2. Starts the training script (ppo / dqn / a2c) with the same --pair-id.
3. Waits for the training to finish, then ALWAYS closes the browser (also if the
   training crashes, the browser dies or you press Ctrl+C).

Requires the Docker stack to be running (web + WebSocket broker).

Example:
    python PVPOKE/scripts/launch_run.py --algo ppo --ally gligar --enemy whiscash \
        --matchup-name gligar_vs_whiscash --seed 0 --timesteps 150000 --wandb

Unknown arguments are forwarded to the training script, e.g. --learning-rate 1e-4.
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
ROOT_DIR = SCRIPTS_DIR.parent  # PVPOKE/
TRAIN_SCRIPTS = {"ppo": "train_ppo.py", "dqn": "train_dqn.py", "a2c": "train_a2c.py"}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Run one full training (browser + agent).")
    p.add_argument("--algo", required=True, choices=sorted(TRAIN_SCRIPTS))
    p.add_argument("--pair-id", type=int, default=0)
    p.add_argument("--seed", type=int, default=0)
    p.add_argument("--timesteps", type=int, default=150_000)
    p.add_argument("--n-evals", type=int, default=10)
    p.add_argument("--eval-episodes", type=int, default=20)
    p.add_argument("--final-eval-episodes", type=int, default=100)
    p.add_argument("--battle-format", default="1v1", choices=["1v1", "3v3"])
    p.add_argument("--observation-mode", default="minimal", choices=["minimal", "full"])

    # Matchup (passed to the browser). Omit for random teams.
    p.add_argument("--matchup-name", default="custom", help="Used in the run name, e.g. gligar_vs_whiscash")
    p.add_argument("--ally", default=None, help="Your team (CSV lines separated by ';')")
    p.add_argument("--enemy", default=None, help="Opponent team (CSV lines separated by ';')")
    p.add_argument("--league", default="1500 gobattleleague")
    p.add_argument("--difficulty", default="3")

    # Output / logging
    p.add_argument("--run-name", default=None, help="Default: <matchup-name>_<algo>_s<seed>")
    p.add_argument("--output-dir", default=None, help="Default: PVPOKE/outputs/<algo>")
    p.add_argument("--wandb", action="store_true")
    p.add_argument("--wandb-project", default="pvpoke-rl")
    p.add_argument("--wandb-group", default=None, help="Default: <matchup-name>_<algo>")

    # Behaviour
    p.add_argument("--force", action="store_true", help="Run even if the final model already exists")
    p.add_argument("--headed", action="store_true", help="Show the browser window")
    p.add_argument("--ready-timeout", type=int, default=120, help="Seconds to wait for the browser to be ready")
    p.add_argument("--timeout-min", type=int, default=0, help="Kill the run after N minutes (0 = no limit)")
    p.add_argument("--quiet", action="store_true", help="Do not echo the training output to the console")
    p.add_argument("--torch-threads", type=int, default=1,
                   help="CPU threads for PyTorch/NumPy in the training process (the network is tiny, and "
                        "several runs in parallel would otherwise fight for the cores). 0 = do not limit")
    return p


def kill_tree(proc: subprocess.Popen) -> None:
    """Kill a process and its children (Chromium is a child of browser_runner)."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    else:
        proc.kill()


def tail(path: Path, n: int = 15) -> str:
    try:
        return "\n".join(path.read_text(errors="replace").splitlines()[-n:])
    except OSError:
        return ""


def main() -> int:
    args, extra = build_parser().parse_known_args()

    run_name = args.run_name or f"{args.matchup_name}_{args.algo}_s{args.seed}"
    output_dir = Path(args.output_dir) if args.output_dir else ROOT_DIR / "outputs" / args.algo
    run_dir = output_dir / run_name
    final_eval = run_dir / "final_eval.json"   # written last, so it marks a fully finished run

    if final_eval.exists() and not args.force:
        print(f"[launch] {run_name}: already finished (final_eval.json exists), skipping (use --force to rerun)")
        return 0

    log_dir = run_dir / "launcher"
    log_dir.mkdir(parents=True, exist_ok=True)
    browser_log = log_dir / "browser.log"
    train_log = log_dir / "train.log"

    tmp = Path(tempfile.mkdtemp(prefix=f"pvpoke_run_{args.pair_id}_"))
    ready_file, stop_file = tmp / "ready", tmp / "stop"

    browser_cmd = [
        sys.executable, "-u", str(SCRIPTS_DIR / "browser_runner.py"),
        "--pair-id", str(args.pair_id),
        "--battle-format", args.battle_format,
        "--league", args.league,
        "--difficulty", args.difficulty,
        "--duration", "0",
        "--ready-file", str(ready_file),
        "--stop-file", str(stop_file),
    ]
    if args.ally:
        browser_cmd += ["--ally", args.ally]
    if args.enemy:
        browser_cmd += ["--enemy", args.enemy]
    if args.headed:
        browser_cmd.append("--headed")

    train_cmd = [
        sys.executable, "-u", str(SCRIPTS_DIR / TRAIN_SCRIPTS[args.algo]),
        "--pair-id", str(args.pair_id),
        "--seed", str(args.seed),
        "--run-name", run_name,
        "--output-dir", str(output_dir),
        "--total-timesteps", str(args.timesteps),
        "--n-evals", str(args.n_evals),
        "--eval-episodes", str(args.eval_episodes),
        "--final-eval-episodes", str(args.final_eval_episodes),
        "--battle-format", args.battle_format,
        "--observation-mode", args.observation_mode,
    ]
    if args.wandb:
        train_cmd += ["--wandb", "--wandb-project", args.wandb_project,
                      "--wandb-group", args.wandb_group or f"{args.matchup_name}_{args.algo}"]
    train_cmd += extra

    browser = train = None
    return_code = 1
    browser_fh = open(browser_log, "w", encoding="utf-8")
    train_fh = open(train_log, "w", encoding="utf-8")
    try:
        print(f"[launch] {run_name} (pair_id={args.pair_id}) starting browser")
        browser = subprocess.Popen(browser_cmd, stdout=browser_fh, stderr=subprocess.STDOUT)

        deadline = time.time() + args.ready_timeout
        while not ready_file.exists():
            if browser.poll() is not None:
                print(f"[launch] browser exited early (code {browser.returncode}):\n{tail(browser_log)}")
                return 2
            if time.time() > deadline:
                print(f"[launch] browser not ready after {args.ready_timeout}s:\n{tail(browser_log)}")
                return 2
            time.sleep(0.5)

        print(f"[launch] browser ready, starting {args.algo} training ({args.timesteps} steps)")
        train_env = dict(os.environ)
        if args.torch_threads > 0:
            # Read when PyTorch / NumPy start, so they must be set in the child's environment.
            for var in ("OMP_NUM_THREADS", "MKL_NUM_THREADS", "OPENBLAS_NUM_THREADS"):
                train_env[var] = str(args.torch_threads)
        train = subprocess.Popen(train_cmd, stdout=train_fh, stderr=subprocess.STDOUT, env=train_env)

        start = time.time()
        while train.poll() is None:
            if browser.poll() is not None:
                print(f"[launch] browser died during training (code {browser.returncode}); aborting")
                kill_tree(train)
                return 3
            if args.timeout_min and time.time() - start > args.timeout_min * 60:
                print(f"[launch] timeout of {args.timeout_min} min reached; aborting")
                kill_tree(train)
                return 4
            time.sleep(2)

        return_code = train.returncode
        status = "finished" if return_code == 0 else f"FAILED (code {return_code})"
        print(f"[launch] {run_name} {status} in {(time.time() - start) / 60:.1f} min")
        if return_code != 0 or not args.quiet:
            print(tail(train_log, 8 if return_code == 0 else 25))
        return return_code

    except KeyboardInterrupt:
        print("[launch] interrupted")
        return 130
    finally:
        # Always close the browser, even if something above failed.
        stop_file.write_text("stop")
        if browser is not None:
            try:
                browser.wait(timeout=20)
            except subprocess.TimeoutExpired:
                kill_tree(browser)
        if train is not None:
            kill_tree(train)
        browser_fh.close()
        train_fh.close()
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
