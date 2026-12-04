"""Smoke test: play full episodes with random valid actions and check that they finish.

It does not train and does not need torch. It checks the whole chain:
PvPoke page (Battle.js) <-> WebSocket broker <-> PVPokeEnv.

The page must be open on a matchup with the same --pair-id (see browser_runner.py)
and the broker must be running. Exit code 0 = OK, 1 = failure (so CI can use it).

Usage:
    python PVPOKE/scripts/smoke_test.py --pair-id 0 --episodes 2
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


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Play random episodes and check that they finish.")
    p.add_argument("--pair-id", type=int, default=0)
    p.add_argument("--ws-uri", default="ws://localhost:8000/ws")
    p.add_argument("--battle-format", default="1v1", choices=["1v1", "3v3"])
    p.add_argument("--observation-mode", default="minimal", choices=["minimal", "full"])
    p.add_argument("--episodes", type=int, default=2)
    p.add_argument("--max-steps", type=int, default=500, help="Fail if an episode does not end before this")
    p.add_argument("--timeout", type=float, default=30.0,
                   help="Seconds to wait for each answer from the page before failing")
    p.add_argument("--seed", type=int, default=0)
    return p


def fail(message: str) -> int:
    print(f"SMOKE TEST FAILED: {message}")
    return 1


def main() -> int:
    args = build_parser().parse_args()
    rng = np.random.default_rng(args.seed)
    env = PVPokeEnv(args.ws_uri, f"rl_{args.pair_id}", f"pvpoke_{args.pair_id}",
                    battle_format=args.battle_format, observation_mode=args.observation_mode,
                    reset_random=False)

    def run(coro):
        """Run a coroutine of the env with a timeout (a closed page would block forever)."""
        return env.loop.run_until_complete(asyncio.wait_for(coro, timeout=args.timeout))

    try:
        try:
            run(env.connect())
        except Exception as exc:  # broker down, wrong URI...
            return fail(f"could not connect to {args.ws_uri}: {exc!r}")

        for ep in range(args.episodes):
            try:
                obs, info = run(env.reset_async())
            except asyncio.TimeoutError:
                return fail(f"episode {ep}: no answer to reset after {args.timeout}s "
                            f"(is the page open with pair_id={args.pair_id}?)")

            obs = np.asarray(obs)
            if obs.size == 0 or not np.all(np.isfinite(obs)):
                return fail(f"episode {ep}: invalid observation after reset: {obs}")

            done, total, steps = False, 0.0, 0
            while not done:
                if steps >= args.max_steps:
                    return fail(f"episode {ep}: did not end after {args.max_steps} steps")
                valid = np.flatnonzero(env.action_masks())
                if valid.size == 0:
                    return fail(f"episode {ep}, step {steps}: the mask has no valid action")
                action = int(rng.choice(valid))
                try:
                    obs, reward, done, _terminated, _info = run(env.step_async(action))
                except asyncio.TimeoutError:
                    return fail(f"episode {ep}, step {steps}: no answer to action {action} "
                                f"after {args.timeout}s")
                if not np.all(np.isfinite(np.asarray(obs))):
                    return fail(f"episode {ep}, step {steps}: invalid observation: {obs}")
                total += reward
                steps += 1

            print(f"episode {ep}: finished in {steps} steps, reward {total:+.1f}")
    finally:
        try:
            env.close()
        except Exception:
            pass

    print("SMOKE TEST OK")
    return 0


if __name__ == "__main__":
    sys.exit(main())
