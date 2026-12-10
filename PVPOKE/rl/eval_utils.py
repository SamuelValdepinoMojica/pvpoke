"""Win-rate evaluation helpers shared by the training scripts.

The environment only gives a terminal reward: +1 win, -1 loss, 0 tie (see
``PokemonGameClient.sendGameState`` in Battle.js), so the return of an episode tells
the outcome: ``return > 0`` is a win.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from stable_baselines3.common.callbacks import EvalCallback


def add_eval_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--final-eval-episodes", type=int, default=100,
                        help="Episodes of the final post-training evaluation (policy without exploration)")


def outcome_stats(returns) -> dict:
    r = np.asarray(returns, dtype=float)
    return {
        "win_rate": float((r > 0).mean()),
        "loss_rate": float((r < 0).mean()),
        "tie_rate": float((r == 0).mean()),
    }


class _WinRateMixin:
    """Adds ``eval/win_rate`` and ``eval/tie_rate`` after every evaluation.

    Needs ``log_path`` to be set (EvalCallback only keeps per-episode results then).
    """

    def _on_step(self) -> bool:
        n_before = len(self.evaluations_results)
        keep_going = super()._on_step()
        if len(self.evaluations_results) > n_before:
            stats = outcome_stats(self.evaluations_results[-1])
            self.logger.record("eval/win_rate", stats["win_rate"])
            self.logger.record("eval/tie_rate", stats["tie_rate"])
            # EvalCallback already dumped its own metrics, so dump these at the same step.
            self.logger.dump(self.num_timesteps)
        return keep_going


class WinRateEvalCallback(_WinRateMixin, EvalCallback):
    """EvalCallback that also logs the win rate."""


try:  # sb3_contrib is only needed by the PPO script
    from sb3_contrib.common.maskable.callbacks import MaskableEvalCallback

    class WinRateMaskableEvalCallback(_WinRateMixin, MaskableEvalCallback):
        """MaskableEvalCallback that also logs the win rate."""
except ImportError:  # pragma: no cover
    pass


def run_final_evaluation(model, env, evaluate_fn, episodes: int, out_path, meta=None, wandb_run=None) -> dict:
    """Play ``episodes`` episodes with the final policy and save the results as JSON.

    ``evaluate_fn`` is the ``evaluate_policy`` matching the algorithm (the sb3_contrib one
    for the masked PPO). Returns the stats dict that is also written to ``out_path``.
    """
    returns, lengths = evaluate_fn(
        model, env, n_eval_episodes=episodes, deterministic=True, return_episode_rewards=True
    )
    stats = {
        "episodes": int(episodes),
        "mean_reward": float(np.mean(returns)),
        "std_reward": float(np.std(returns)),
        "mean_ep_length": float(np.mean(lengths)),
        **outcome_stats(returns),
        "returns": [float(x) for x in returns],
        **(meta or {}),
    }
    Path(out_path).write_text(json.dumps(stats, indent=2), encoding="utf-8")

    if wandb_run is not None:
        wandb_run.summary.update({
            "final/win_rate": stats["win_rate"],
            "final/tie_rate": stats["tie_rate"],
            "final/mean_reward": stats["mean_reward"],
            "final/episodes": stats["episodes"],
        })
    return stats
