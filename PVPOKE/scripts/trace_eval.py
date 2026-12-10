"""Play a trained model for N episodes and record, for each one, the charge move priority
(CMP) of both players, the Attack stats, the actions taken and the result.

Diagnostic for questions like "does the result of a matchup depend on who has priority?".
The page must be open on the matchup (see browser_runner.py) with the same --pair-id.

Usage:
    python PVPOKE/scripts/trace_eval.py --algo ppo --pair-id 60 --episodes 20 \
        --model-path PVPOKE/outputs/ppo/mantine_vs_vigoroth_ppo_s0/models/ppo_final_model.zip \
        --out trace.json
"""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.append(str(ROOT_DIR))

from environment.ClassPVPOKE import PVPokeEnv  # noqa: E402
from play import MaskedDictObservationWrapper, mask_fn  # noqa: E402  (same folder)
from sb3_contrib import MaskablePPO  # noqa: E402
from sb3_contrib.common.wrappers import ActionMasker  # noqa: E402
from stable_baselines3 import A2C  # noqa: E402
from rl.masked_dqn import MaskedDQN  # noqa: E402

ACTION_NAMES = {0: "fast", 1: "charged1", 2: "charged2", 3: "shield", 4: "no_shield",
                5: "switch1", 6: "switch2", 7: "wait"}


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description="Trace episodes of a trained model (priority, actions, result).")
    p.add_argument("--algo", default="ppo", choices=["ppo", "dqn", "a2c"])
    p.add_argument("--model-path", required=True)
    p.add_argument("--episodes", type=int, default=20)
    p.add_argument("--pair-id", type=int, default=0)
    p.add_argument("--ws-uri", default="ws://localhost:8000/ws")
    p.add_argument("--battle-format", default="1v1", choices=["1v1", "3v3"])
    p.add_argument("--observation-mode", default="minimal", choices=["minimal", "full"])
    p.add_argument("--out", default=None, help="Write the full trace to this JSON file")
    return p


def main() -> int:
    args = build_parser().parse_args()
    base_env = PVPokeEnv(args.ws_uri, f"rl_{args.pair_id}", f"pvpoke_{args.pair_id}",
                         battle_format=args.battle_format, observation_mode=args.observation_mode,
                         reset_random=False)
    base_env.loop.run_until_complete(base_env.connect())

    if args.algo == "ppo":
        env, model = ActionMasker(base_env, mask_fn), MaskablePPO.load(args.model_path)
    elif args.algo == "dqn":
        env, model = MaskedDictObservationWrapper(base_env), MaskedDQN.load(args.model_path)
    else:
        env, model = MaskedDictObservationWrapper(base_env), A2C.load(args.model_path)

    episodes = []
    try:
        for ep in range(args.episodes):
            obs, _ = env.reset()
            done, total, actions, cmps, atks, detail = False, 0.0, [], [], [], []
            while not done:
                mask_used = [int(x) for x in base_env.action_masks()]   # mask the agent had when it chose
                obs_used = obs if not isinstance(obs, dict) else obs.get("observation")
                if args.algo == "ppo":
                    action, _ = model.predict(obs, action_masks=env.action_masks(), deterministic=True)
                else:
                    action, _ = model.predict(obs, deterministic=True)
                obs, reward, terminated, truncated, info = env.step(action)
                total += reward
                done = terminated or truncated
                actions.append(ACTION_NAMES.get(int(action), str(int(action))))
                meta = info.get("meta", {}) or {}
                detail.append({
                    "action": actions[-1],
                    "mask_used": mask_used,
                    "mask_next": [int(x) for x in base_env.action_masks()],
                    "phase_after": meta.get("phase"),
                    "actor_after": meta.get("actor"),
                    "obs_used": [round(float(x), 3) for x in obs_used] if obs_used is not None else None,
                    # turns with a charged move since the previous state, in execution order
                    "turn_log": info.get("turnLog") or [],
                })
                if info.get("cmp") is not None:
                    cmps.append(tuple(info["cmp"]))
                if info.get("atk") is not None:
                    atks.append(tuple(info["atk"]))
            episodes.append({
                "episode": ep,
                "cmp": sorted(set(cmps)),            # (player0, player1); >1 value = it changed mid-battle
                "atk": sorted(set(atks))[:1],
                "steps": len(actions),
                "reward": total,
                "actions": actions,
                "detail": detail,
            })
            e = episodes[-1]
            print(f"ep {ep:3d} | cmp(agent,rival)={e['cmp']} | atk={e['atk']} | steps={e['steps']:3d} | "
                  f"{'WIN ' if total > 0 else 'LOSS'}")
    finally:
        env.close()

    # Result vs. priority of the agent (player 0)
    table = Counter()
    for e in episodes:
        key = e["cmp"][0][0] if len(e["cmp"]) == 1 else "varies"
        table[(key, "win" if e["reward"] > 0 else "loss")] += 1
    print("\nAgent priority value  ->  results")
    for key in sorted({k for k, _ in table}, key=str):
        print(f"  {key}: wins={table[(key, 'win')]}  losses={table[(key, 'loss')]}")

    if args.out:
        Path(args.out).write_text(json.dumps(episodes, indent=1), encoding="utf-8")
        print(f"Trace written to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
