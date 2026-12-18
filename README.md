# PvPoke-RL: Deep Reinforcement Learning for Imperfect Information Games

> **"Tabular and Deep Reinforcement Learning in Imperfect Information Games"**
> Published in *Telematics and Computing* (WITCOM 2026), Springer CCIS vol. 3228 · [DOI: 10.1007/978-3-032-42763-2_6](https://doi.org/10.1007/978-3-032-42763-2_6)

[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://python.org)
[![Gymnasium](https://img.shields.io/badge/Gymnasium-compatible-green)](https://gymnasium.farama.org)
[![Docker](https://img.shields.io/badge/Docker-required-blue)](https://docker.com)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![CI](https://github.com/SamuelValdepinoMojica/pvpoke/actions/workflows/ci.yml/badge.svg?branch=master)](https://github.com/SamuelValdepinoMojica/pvpoke/actions/workflows/ci.yml)
[![Eval](https://github.com/SamuelValdepinoMojica/pvpoke/actions/workflows/eval.yml/badge.svg?branch=master)](https://github.com/SamuelValdepinoMojica/pvpoke/actions/workflows/eval.yml)

---

## Overview

This repository provides a **Gymnasium-compatible reinforcement learning environment** built on top of the [PvPoke](https://pvpoke.com) Pokémon GO battle simulator. The environment is formally modeled as a **Partially Observable Markov Decision Process (POMDP)**, providing a tractable yet strategically rich benchmark for evaluating DRL algorithms under partial observability and adversarial dynamics.

The system bridges a JavaScript/PHP battle simulator with a Python DRL ecosystem through a **FastAPI WebSocket broker**, orchestrated with Docker Compose for one-command reproducible setup.

<p align="center">
  <img src="docs/battle_demo.gif" alt="Mantine (RL agent) battling Gligar in PvPoke" width="300">
  <br>
  <em>Trained PPO agent (Mantine) vs. the simulator AI (Gligar), 1v1.</em>
</p>



## Key Features

- **1v1 and 3v3 battle formats** — configurable via `battle_format` parameter.
- **Two observation modes** — `full` (rich state with move data, types, dex) and `minimal` (compact HP/energy only).
- **Two preprocessing modes** — `normalized` (continuous `[0,1]`) and `discrete` (bucketed bins for tabular methods).
- **Action masking** — three independent implementations per algorithm, preventing illegal actions during training:
  - **PPO** → `ActionMasker` from `sb3_contrib` (native integration)
  - **DQN** → custom `MaskedDQN` with masked Q-values in the training loop and masked exploration
  - **A2C** → custom `MaskedA2CPolicy` with masking directly on actor logits
- **Partial observability** — in `minimal` mode (used in the paper), the agent observes HP, energy and shields for both sides, while buff/debuff modifiers and cooldown timers remain hidden. `full` mode adds species, types and move information, but hides the power and energy cost of the enemy's moves.
- **TensorBoard support** — training metrics logged automatically for all algorithms.
- **CLI-configurable training** — all hyperparameters configurable via command-line arguments.

---

## System Architecture

```
┌─────────────────────────┐          ┌─────────────────────────┐          ┌──────────────────┐
│  Python RL Agent        │          │  FastAPI WebSocket       │          │  PvPoke (JS/PHP) │
│  training script        │◄────────►│  Broker                  │◄────────►│  Simulator       │
│  (local · conda)        │  ws://   │  (Docker · port 8000)    │  ws://   │  (Docker · :80)  │
└─────────────────────────┘          └─────────────────────────┘          └──────────────────┘
   connects as client_id                /ws/{client_id}/                     connects as pvpoke
                                         {target_client_id}
```

The FastAPI server acts as a **message broker**: it does not process game logic. It receives messages from the Python agent and forwards them to the PvPoke JS client, and vice versa. Both sides connect as named WebSocket clients and communicate through the broker.

---

## Baseline Results (1v1, paper experiments)

> Setup: 1v1, `minimal` observation mode, action masking enabled, Mantine (agent) vs. Gligar (simulator AI), fixed across episodes. Results for 3v3 and random team reset are pending evaluation.

| Algorithm | Win Rate | Convergence | Stability |
|-----------|----------|-------------|-----------|
| Q-Learning (b=5) | 87.5–100% | Fast | Low (sharp drops) |
| Q-Learning (b=25) | **100%** | ~420,000 steps | **Zero variance** |
| DQN | 100% | Moderate | Sensitive to buffer size |
| A2C | ~80% | Slow | Mid-training degradation |
| **PPO** | **100%** | **< 50,000 steps** | High |

### Multi-seed sweep (150,000 steps, 5 seeds, charge move priority fixed)

> Setup: 1v1, `minimal` observation mode, action masking, Mantine (agent) vs. the matchup's simulator AI (difficulty 3), 150,000 training steps per run, 5 seeds (0-4), 100 final evaluation episodes per run. Win rate is mean ± std across seeds. The PvPoke battle rating of Mantine (1v1, 2-2 shields) is shown to classify each matchup. Full table (with convergence) in [`resultados.md`](resultados.md); reproduce with `PVPOKE/configs/sweep.example.yaml`.

| Matchup (rating) | PPO | DQN | A2C |
|------------------|-----|-----|-----|
| Gligar (586, favorable) | **94.8% ± 2.6** | 77.8% ± 23.2 | 69.0% ± 21.1 |
| Skarmory (475, even) | 42.6% ± 10.7 | 39.8% ± 4.9 | 34.0% ± 5.1 |
| Vigoroth (427, unfavorable) | 0.0% | 0.0% | 0.0% |
| Mandibuzz (400, unfavorable) | 9.0% ± 20.1 | 0.4% ± 0.9 | 0.0% |

Notes:
- No algorithm reaches 100% on every seed in this sweep. PPO vs. Gligar converges (≥95% sustained) in 3 of 5 seeds. The 100% in the paper table above comes from the original experiments (several runs, one of them shown) and a different setup: 800,000 training steps instead of 150,000, and the charge move priority rule that was fixed afterwards (see below). The two tables are therefore not directly comparable.
- Results follow the PvPoke battle ratings: the agent learns where the matchup leaves room to win and fails where it is strongly unfavorable.
- Mandibuzz with PPO (9.0% ± 20.1) is driven by one seed; the others stay near 0%.
- Hyperparameters were not tuned for this environment (defaults in `train_*.py`): PPO lr 3e-4, n_steps 2048, batch 64, 10 epochs, gamma 0.99; DQN lr 1e-4, buffer 50,000, learning starts 10,000, batch 128, gamma 0.999; A2C lr 1e-4, n_steps 10, gamma 0.99; all with a [128, 64, 32] network.
- An earlier version of the simulator gave the agent charge move priority in half of the episodes regardless of Attack (the per-episode priority flag cancelled the Attack bonus). With that bug Mantine vs. Vigoroth gave exactly 50% for PPO; with the rule fixed it is 0%. Results obtained before commit `1523f9161` are not comparable.

Training curves and final win rates for the 60 runs of this sweep: [W&B report](https://forge.coreweave.com/wandb/svaldespinomojica-ipn/pvpoke-rl-cmpfix/reports/PvPoke-RL-PPO-vs-DQN-vs-A2C-across-four-matchups--VmlldzoxODQzMzg4Ng?accessToken=x7rtoej976qahn29lpnuvxgx0v6vq3cnhsophkghda6ofm96ehb83aeq8vx695k1).

---

## Environment Specification

### POMDP Formulation

| Element | Description |
|---------|-------------|
| **Hidden State (S)** | Full simulator state: exact HP, energy, buff/debuff modifiers, cooldown timers for both teams |
| **Observation (Ω)** | Partial view — see Observation Space below |
| **Discount Factor (γ)** | 0.99 |

### Action Space

| Action | Code | 1v1 | 3v3 |
|--------|------|-----|-----|
| Fast Attack | 0 | ✓ | ✓ |
| Charged Attack 1 | 1 | ✓ | ✓ |
| Charged Attack 2 | 2 | ✓ | ✓ |
| Shield | 3 | ✓ | ✓ |
| No Shield | 4 | ✓ | ✓ |
| Switch to Pokémon 2 | 5 | ✗ | ✓ |
| Switch to Pokémon 3 | 6 | ✗ | ✓ |

### Observation Space

**`full` mode** — per Pokémon:
- HP (normalized), energy (normalized), dex ID (normalized)
- Type 1 and Type 2 as 18-dimensional one-hot vectors
- **Ally only:** fast move (type + power + energy gain + cooldown), 2× charged moves (type + power + energy)
- **Enemy only (fog of war):** fast move (type + cooldown only), 2× charged (type only)
- Shields remaining; in 3v3: active Pokémon one-hot + remaining Pokémon count

**`minimal` mode** — compact:
- HP and energy per Pokémon (both teams)
- Shields remaining (both teams)

### Reward Function

```
r = +1   win or draw
r = -1   loss
r =  0   otherwise  (sparse — prevents reward hacking)
```

---

## Quickstart

### Prerequisites

- [Docker Desktop](https://www.docker.com/products/docker-desktop/) running
- Python 3.10+ with conda or venv

### Step 1 — Start the simulation infrastructure

```bash
git clone https://github.com/SamuelValdepinoMojica/pvpoke.git
cd pvpoke/docker
docker compose up -d
```

Verify both containers are healthy:

```bash
docker compose ps
# pvpoke                  Up (healthy)   →  http://localhost:80
# pvpoke-fastapi-prod     Up             →  ws://localhost:8000/ws
```

### Step 2 — Choose how to set up the battle

**Automated (recommended).** The scripts open the page in a browser, load both teams and start the battle for you, so there is nothing to click. Teams are passed on the command line (`--ally`, `--enemy`). Use `launch_run.py` for one training run and `run_sweep.py` for many (see [Automated runs](#automated-runs-and-multi-seed-sweeps)), or `demo.py` to watch the included model play (see Step 6).

**Manual.** Only needed if you run a `train_*.py` script or a notebook directly:

1. Open `http://localhost/pvpoke/src/train/` in your browser.
2. Select the Pokémon teams for both players.
3. Press **Train Fast** and leave the page open while the script runs.

### Step 3 — Set up your local Python environment

From the repository root (`cd ..` if you are still in `docker/`):

```bash
conda create -n pvpoke-rl python=3.10
conda activate pvpoke-rl
pip install -r PVPOKE/environment/requirements.txt
```

### Step 4 — Train an agent

All training scripts accept CLI arguments. Run with `--help` to see all options. Commands are run from the repository root.

```bash
# PPO — recommended, fastest convergence (uses MaskablePPO + ActionMasker)
python PVPOKE/scripts/train_ppo.py --battle-format 1v1 --total-timesteps 500000

# DQN — custom masked Q-values in training loop
python PVPOKE/scripts/train_dqn.py --battle-format 1v1 --total-timesteps 500000

# A2C — custom masked actor logits
python PVPOKE/scripts/train_a2c.py --battle-format 1v1 --total-timesteps 500000

# Tabular Q-Learning — discrete observation mode
python PVPOKE/scripts/train_qlearning.py --battle-format 1v1 --bins 25 --train-episodes 20000
```

Models and TensorBoard logs are saved to `PVPOKE/outputs/{algo}/{run-name}/`.

**Scripts vs. notebooks.** There are two ways to train, both using the same `PVPokeEnv` and the same code in `PVPOKE/rl/`:

- **Scripts (`PVPOKE/scripts/`)** — run from the terminal as shown above. Best for long runs, repeating experiments with different parameters, and Docker.
- **Notebooks (`PVPOKE/experiment/`)** — e.g. `01_qlearning.ipynb`. Best for quick experiments and plotting.

In both cases the PvPoke training page must be open in the browser with the same `pair_id` as the Python side (e.g. `http://localhost/pvpoke/src/train/?pair_id=0`, matching `--pair-id 0`), and the WebSocket broker must be running. Otherwise Python waits for a game state that never arrives.

**Reproducibility (`--seed`).** All training scripts accept `--seed` (default `42` for PPO/DQN/A2C). It seeds the Python side: the network initialization, exploration and minibatch sampling (it is passed to the Stable Baselines 3 model, and `train_qlearning.py` seeds NumPy). Battle randomness lives in the JS simulator (`Math.random`) and is **not** seeded, so runs are not exactly reproducible even with the same seed. Compare algorithms using several seeds rather than a single run.

#### Automated runs and multi-seed sweeps

The manual workflow above (open the page, pick teams, press *Train Fast*, start the script) can be automated with a headless browser ([Playwright](https://playwright.dev)). Install it once in your environment:

```bash
pip install playwright pyyaml
playwright install chromium
```

**One run** — `launch_run.py` starts the browser, waits for the battle, runs the training and always closes the browser at the end:

```bash
python PVPOKE/scripts/launch_run.py --algo ppo \
    --ally gligar --enemy whiscash --matchup-name gligar_vs_whiscash \
    --seed 0 --timesteps 150000 --wandb
```

Teams are CSV lines (`pokemon,fast,charged1,charged2`) separated by `;`; with only the name PvPoke uses the recommended moveset. Without `--ally/--enemy` the teams are random. Results go to `PVPOKE/outputs/{algo}/{matchup}_{algo}_s{seed}/` (including `final_eval.json` and logs in `launcher/`). Finished runs are skipped unless `--force` is passed.

**Sweep** — `run_sweep.py` runs every combination of matchup × algorithm × seed, several in parallel (each with its own browser and `pair_id`). See [`PVPOKE/configs/sweep.example.yaml`](PVPOKE/configs/sweep.example.yaml):

```bash
python PVPOKE/scripts/run_sweep.py PVPOKE/configs/sweep.example.yaml --dry-run   # list the jobs
python PVPOKE/scripts/run_sweep.py PVPOKE/configs/sweep.example.yaml
```

While it runs it prints the overall progress (jobs done, elapsed time, estimated time left) and, every `--status-every` seconds (default 60), the progress and ETA of each running job. The estimates are rough: they improve after the first runs finish, and the final evaluation of each run is not counted in its steps.

**Results table** — `summarize_results.py` reads every `final_eval.json` and prints the win rate (mean ± std over seeds) and the steps needed to converge:

```bash
python PVPOKE/scripts/summarize_results.py --out results.md
```

Each run's final evaluation plays `--final-eval-episodes` (default 100) episodes with the policy without exploration. A win is an episode with a positive return (the environment gives +1 win, -1 loss, 0 tie); `eval/win_rate` is also logged after every intermediate evaluation.

### Step 5 — Monitor training with TensorBoard

```bash
tensorboard --logdir PVPOKE/outputs/ppo/ppo_run/logs
```

#### Optional: Weights & Biases

PPO, DQN and A2C can also log to [Weights & Biases](https://wandb.ai) (it mirrors the TensorBoard metrics and stores the run's hyperparameters). It is off by default.

```bash
pip install wandb
wandb login
python PVPOKE/scripts/train_ppo.py --run-name gligar_vs_whiscash --wandb --wandb-project pvpoke-rl
```

Use `WANDB_MODE=offline` to keep data local and upload later with `wandb sync`.

### Step 6 — Evaluate a trained agent

**Watch it play.** With the Docker stack running, one command opens a browser window and plays the included PPO model (Mantine vs Gligar) with animations. It needs the Python environment of Step 3 and `playwright install chromium`.

```bash
python PVPOKE/scripts/demo.py                  # 5 battles
python PVPOKE/scripts/demo.py --episodes 10
python PVPOKE/scripts/demo.py --speed fast     # training speed, no animations
```

**Measure your own model.** `play.py` needs the training page open (manual setup of Step 2):

```bash
# Evaluate PPO model
python PVPOKE/scripts/play.py --algo ppo --model-path PVPOKE/outputs/ppo/ppo_run/models/ppo_final_model.zip --episodes 30

# Evaluate DQN model
python PVPOKE/scripts/play.py --algo dqn --model-path PVPOKE/outputs/dqn/dqn_run/models/dqn_final_model.zip --episodes 30

# Evaluate A2C model
python PVPOKE/scripts/play.py --algo a2c --model-path PVPOKE/outputs/a2c/a2c_run/models/a2c_final_model.zip --episodes 30
```

---

## Continuous Integration

Two GitHub Actions workflows check the project. Neither of them trains an agent.

| Workflow | Runs on | What it checks |
|----------|---------|----------------|
| [`ci.yml`](.github/workflows/ci.yml), job `checks` | every push and pull request | Syntax of `Battle.js` and of the Python files in `PVPOKE/` |
| [`ci.yml`](.github/workflows/ci.yml), job `smoke-test` | after `checks` passes | Starts the Docker stack and a headless browser, then plays 2 episodes with random valid actions to confirm that they finish |
| [`eval.yml`](.github/workflows/eval.yml) | pushes that change `src/js/`, `PVPOKE/environment/`, `eval_check.py`, the CI model or the workflow itself, and manual runs | A fixed PPO model plays 20 episodes of Mantine vs Gligar and must win at least 15 |

The evaluation is a regression check: the model in `PVPOKE/models/ci/` never changes, so a drop in wins points to a change in the simulator, the environment or a library. The simulator is not seeded, which is why the check uses a threshold instead of an exact result. If a change in the battle rules is intentional and alters this matchup, retrain the model and replace the file.

To run the same checks locally, start the Docker stack and open the matchup in one terminal, then run the checks in another:

```bash
python PVPOKE/scripts/browser_runner.py --pair-id 0 --ally mantine --enemy gligar --duration 300
python PVPOKE/scripts/smoke_test.py --pair-id 0
python PVPOKE/scripts/eval_check.py --pair-id 0            # add --random to see the random-agent baseline
```

---

## Training Script Arguments

All scripts share these common arguments:

| Argument | Default | Description |
|----------|---------|-------------|
| `--ws-uri` | `ws://localhost:8000/ws` | WebSocket URI |
| `--battle-format` | `1v1` | `1v1` or `3v3` |
| `--observation-mode` | `minimal` | `minimal` or `full` |
| `--total-timesteps` | `500000` | Total training steps |
| `--run-name` | `{algo}_run` | Experiment name for output folder |
| `--output-dir` | `PVPOKE/outputs/{algo}` | Base output directory |
| `--n-evals` | `5` | Number of intermediate evaluations |
| `--eval-episodes` | `10` | Episodes per intermediate evaluation |
| `--final-eval-episodes` | `100` | Episodes of the final evaluation (PPO/DQN/A2C), saved to `final_eval.json` |
| `--seed` | `42` | Random seed (PPO/DQN/A2C) |
| `--pair-id` | `0` | Client/target ID pair (must match the page's `?pair_id=`) |
| `--wandb` | off | Log to Weights & Biases (`--wandb-project`, `--wandb-entity`, `--wandb-group`) |

Q-Learning specific:

| Argument | Default | Description |
|----------|---------|-------------|
| `--bins` | `10` | Discretization bins (b) |
| `--train-episodes` | `2000` | Training episodes |
| `--alpha` | `0.1` | Learning rate |
| `--epsilon-decay` | `0.99` | Epsilon decay per episode |
| `--use-mask` / `--no-mask` | masked | Enable/disable action masking |

---

## WebSocket Broker

The FastAPI server (`mainSocket.py`) acts as a message broker, not a game engine. It routes messages between two named clients using the URL pattern:

```
ws://localhost:8000/ws/{client_id}/{target_client_id}
```

Both the Python agent and the PvPoke JS simulator connect as named clients and communicate through the broker. The Python agent connects as `rl_0` targeting `pvpoke_0`; the JS client connects as `pvpoke_0` targeting `rl_0`. The `--pair-id` argument in training scripts controls these IDs, enabling multiple parallel sessions.

---

## Changes to the original simulator

The original PvPoke code ends at commit `134f0c6c5`; everything after it belongs to this project. The full diff of the simulator is `git diff 134f0c6c5 HEAD -- src`.

### `src/js/battle/Battle.js` (main change)
- **`PokemonGameClient`** (new, top of the file): WebSocket client for the FastAPI broker. It receives the agent's
  discrete actions (`fast`, `charged1`, `charged2`, `shield`, `no_shield`, `switch1`, `switch2`, `wait`), handles
  `reset` / `reset_random`, and sends the game state as JSON: both teams (the enemy's moves are revealed only once used),
  reward, `done`, the valid actions, the normalization constants (the normalization itself is done in Python) and
  diagnostic info (charge move priority, Attack stats, per-turn log of charged moves).
- **`emulatestep()`** (new): the turn logic for agent-driven battles. Upstream `emulate()` only looped over `step()`;
  `emulate()` still exists, but its loop now calls `emulatestep()` instead.
- **`processAction()`**: when the opponent throws a charged move, the battle now waits for the agent's shield
  decision (`pendingChargedMove`) before resolving it.

### Other changes
- `src/js/training/BattleInterface.js`: reset driven from Python (`reset` / `reset_random`), buttons for manual actions,
  animations skipped when training, the end screen of a finished battle no longer hides the next one, and the call to
  `postTraining.php` is disabled.
- `src/js/training/TrainingSetupInterface.js`: global variables for speed, pause and actions, and the "Train Fast" button.
- `src/js/training/MatchHandler.js`: opens and closes the WebSocket client, and a `bothRandom` mode (random teams for both sides).
- `src/js/training/TrainingAI.js`: support for 1v1 (`partySize == 1`).
- `src/train/index.php`: 1v1 format, "Train Fast" button, pause toggle and speed selector (Normal / Evaluate / Fast).
- `src/modules/developer-panel.php`: one button per agent action, to test them manually.
- `src/data/training/teams/gobattleleague copy/*.json` (new): team pools used for training.

---

## Repository Structure

```
pvpoke/
├── README.md
├── LICENSE
├── .gitignore
│
├── assets/
│   └── plots/
│       ├── qlearning_granularity_comparison.png
│       └── deep_rl_masked_comparison.png
│   
├── src/                              # PvPoke simulator source (JavaScript/PHP)
│
├── docker/
│   ├── docker-compose.yml
│   ├── Dockerfile.pvpoke
│   ├── Dockerfile.agent-ai
│   └── requirements.api.txt          # FastAPI-only deps (no torch)
│
└── PVPOKE/
    ├── environment/
    │   ├── ClassPVPOKE.py            # Gymnasium wrapper (1v1/3v3, full/minimal, masking)
    │   ├── mainSocket.py             # FastAPI WebSocket broker
    │   └── requirements.txt          # Full training deps
    ├── rl/
    │   ├── masked_dqn.py             # Custom DQN with masked Q-values
    │   ├── masked_a2c.py             # Custom A2C policy with masked logits
    │   ├── qlearning.py              # Tabular Q-Learning implementation
    │   ├── eval_utils.py             # Win-rate eval callbacks + final evaluation (final_eval.json)
    │   └── wandb_utils.py            # Optional Weights & Biases integration
    ├── configs/
    │   └── sweep.example.yaml        # Example sweep (matchups x algos x seeds)
    ├── scripts/
    │   ├── train_ppo.py
    │   ├── train_dqn.py
    │   ├── train_a2c.py
    │   ├── train_qlearning.py
    │   ├── play.py
    │   ├── browser_runner.py         # Headless browser: sets up teams and starts training mode
    │   ├── launch_run.py             # One full run (browser + training)
    │   ├── demo.py                   # Watch the included model play in a browser window
    │   ├── smoke_test.py             # CI: random episodes must finish
    │   ├── eval_check.py             # CI: the fixed model must keep winning
    │   ├── run_sweep.py              # Parallel sweep from a YAML
    │   └── summarize_results.py      # Results table (win rate mean ± std)
    └── outputs/                      # Training logs, checkpoints, TensorBoard
        ├── ppo/
        ├── dqn/
        ├── a2c/
        └── qlearning/
```

---

## Dependencies

| File | Used by | Key packages |
|------|---------|--------------|
| `docker/requirements.api.txt` | FastAPI container | fastapi, uvicorn, websockets |
| `PVPOKE/environment/requirements.txt` | Local training env | gymnasium, torch, stable-baselines3, sb3-contrib |

---

## Citation

If you use this environment, please cite:

> S. Valdespino Mojica, R. Menchaca Méndez, R. Menchaca Méndez. "Tabular and Deep Reinforcement Learning in Imperfect Information Games." In *Telematics and Computing* (WITCOM 2026), Communications in Computer and Information Science, vol. 3228, pp. 103–116. Springer, Cham, 2027. https://doi.org/10.1007/978-3-032-42763-2_6

```bibtex
@inproceedings{valdespino2027tabular,
  title     = {Tabular and Deep Reinforcement Learning in Imperfect Information Games},
  author    = {Valdespino Mojica, Samuel and Menchaca M{\'e}ndez, Rolando and Menchaca M{\'e}ndez, Ricardo},
  booktitle = {Telematics and Computing (WITCOM 2026)},
  series    = {Communications in Computer and Information Science},
  volume    = {3228},
  pages     = {103--116},
  publisher = {Springer, Cham},
  year      = {2027},
  doi       = {10.1007/978-3-032-42763-2_6}
}
```

## Training Curves

### Tabular Q-Learning — Effect of state granularity
![Q-Learning training curves](assets/plots/qlearning_granularity_comparison.png)

### Deep RL with Action Masking — PPO, A2C, DQN
![Deep RL training curves](assets/plots/deep_rl_masked_comparison.png)

---

## Future Work

- **3v3 experimental results** — evaluation of MaskablePPO and MaskedDQN in the full 3v3 format.
- **Random team reset** — training with randomized team compositions per episode for generalization.
- **Self-play training** — co-evolution of strategies beyond a fixed rule-based opponent.
- **Recurrent architectures** — RNN/Transformer for exploiting temporal dependencies in POMDP sequences.
- **Belief-state estimation** — explicit modeling of hidden opponent team composition in 3v3.
- **Environment vectorization** — parallelized episode collection for scalable on-policy algorithms.

---

## Acknowledgments

We thank the **Centro de Investigación en Computación (CIC-IPN)** for infrastructure support, and the [PvPoke](https://pvpoke.com) open-source project for the underlying battle engine.

---

## License

MIT License — see [LICENSE](LICENSE) for details.
This project builds upon [pvpoke/pvpoke](https://github.com/pvpoke/pvpoke) (MIT License).