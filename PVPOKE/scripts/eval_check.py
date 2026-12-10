"""Regression check: play a fixed model for N episodes and fail if it wins too few.

The model never changes, so a drop in wins means that the code around it did
(Battle.js, the environment or a library). The simulator is not seeded, so the
check uses a loose threshold instead of an exact result.

The page must be open on Mantine vs Gligar with the same --pair-id (see
browser_runner.py) and the broker must be running. Exit code 0 = OK, 1 = failure.

Usage:
    python PVPOKE/scripts/eval_check.py --pair-id 0
    python PVPOKE/scripts/eval_check.py --random     # baseline: random valid actions
"""
import argparse
import asyncio
import sys
from pathlib import Path

import numpy as np

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from environment.ClassPVPOKE import PVPokeEnv  # noqa: E402

DEFAULT_MODEL = ROOT_DIR / "models" / "ci" / "ppo_mantine_vs_gligar.zip"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Play a fixed model and require a minimum number of wins.")
    p.add_argument("--model-path", default=str(DEFAULT_MODEL))
    p.add_argument("--pair-id", type=int, default=0)
    p.add_argument("--ws-uri", default="ws://localhost:8000/ws")
    p.add_argument("--episodes", type=int, default=20)
    p.add_argument("--min-wins", type=int, default=15)
    p.add_argument("--max-steps", type=int, default=500)
    p.add_argument("--timeout", type=float, default=30.0, help="Seconds to wait for each answer from the page")
    p.add_argument("--random", action="store_true", help="Ignore the model and play random valid actions")
    return p


def main() -> int:
    args = build_parser().parse_args()
    model = None
    if not args.random:
        from sb3_contrib import MaskablePPO  # heavy import, not needed for --random
        model = MaskablePPO.load(args.model_path, device="cpu")

    rng = np.random.default_rng(0)
    env = PVPokeEnv(args.ws_uri, f"rl_{args.pair_id}", f"pvpoke_{args.pair_id}",
                    battle_format="1v1", observation_mode="minimal", reset_random=False)

    def run(coro):
        """Run a coroutine of the env with a timeout, so a closed page does not hang CI."""
        return env.loop.run_until_complete(asyncio.wait_for(coro, timeout=args.timeout))

    wins = 0
    try:
        run(env.connect())
        for ep in range(args.episodes):
            obs, _ = run(env.reset_async())
            done, total, steps = False, 0.0, 0
            while not done:
                if steps >= args.max_steps:
                    print(f"EVAL FAILED: episode {ep} did not end after {args.max_steps} steps")
                    return 1
                mask = env.action_masks()
                if model is None:
                    action = int(rng.choice(np.flatnonzero(mask)))
                else:
                    action, _ = model.predict(obs, action_masks=mask, deterministic=True)
                obs, reward, done, _, _ = run(env.step_async(int(action)))
                total += reward
                steps += 1
            wins += total > 0
            print(f"episode {ep}: {'WIN ' if total > 0 else 'LOSS'} in {steps} steps")
    except asyncio.TimeoutError:
        print(f"EVAL FAILED: no answer after {args.timeout}s (is the page open with pair_id={args.pair_id}?)")
        return 1
    finally:
        try:
            env.close()
        except Exception:
            pass

    ok = wins >= args.min_wins
    print(f"{wins}/{args.episodes} wins (minimum {args.min_wins}) -> {'OK' if ok else 'EVAL FAILED'}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
