"""Optional Weights & Biases (W&B) integration shared by the training scripts.

W&B is only imported when ``--wandb`` is passed, so it is not a hard dependency.
"""
import argparse


def add_wandb_args(parser: argparse.ArgumentParser) -> None:
    group = parser.add_argument_group("Weights & Biases")
    group.add_argument("--wandb", action="store_true", help="Log the run to Weights & Biases")
    group.add_argument("--wandb-project", default="pvpoke-rl", help="W&B project name")
    group.add_argument("--wandb-entity", default=None, help="W&B entity (user or team). Default: your account")
    group.add_argument("--wandb-group", default=None,
                       help="W&B group, so runs with different seeds are plotted together. Default: the algorithm name")


def init_wandb(args, algo: str):
    """Start a W&B run and return ``(run, callback)``.

    Must be called BEFORE the SB3 model is created so that ``sync_tensorboard``
    can hook into the TensorBoard writer.
    """
    import wandb
    from wandb.integration.sb3 import WandbCallback

    run = wandb.init(
        project=args.wandb_project,
        entity=args.wandb_entity,
        name=args.run_name,
        group=args.wandb_group or algo,
        tags=[algo, args.battle_format, args.observation_mode],
        config=vars(args),
        sync_tensorboard=True,
    )
    return run, WandbCallback(verbose=0)
