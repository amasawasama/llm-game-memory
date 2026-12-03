"""Create a portable run packet without credentials or network calls."""

from copy import deepcopy
from pathlib import Path

from .config import plan, validate
from .storage import atomic_json, load_bank
import json


def prepare(
    provider,
    model,
    directory,
    *,
    name="candidate",
    max_output_tokens=8192,
    reasoning_effort=None,
):
    if provider not in ("openai", "openai_chat", "anthropic", "gemini"):
        raise ValueError("Choose openai/openai_chat/anthropic/gemini")
    spec = {
        "provider": provider,
        "model": model,
        "max_output_tokens": max_output_tokens,
        "transport_retries": 0,
    }
    if reasoning_effort:
        if provider != "openai":
            raise ValueError(
                "--reasoning-effort is only wired for OpenAI Responses; use provider options for others"
            )
        spec["options"] = {"reasoning": {"effort": reasoning_effort}}
    directory = Path(directory)
    # Artifact paths deliberately stay repository-relative: run from repo root.
    configs = Path(__file__).parent / "configs"
    continual = json.loads((configs / "pilot_continual.json").read_text())
    shared = json.loads((configs / "pilot_shared.json").read_text())
    for config in (continual, shared):
        config["models"] = {name: deepcopy(spec)}
        config["max_api_calls"] = 10000
        config["max_total_tokens"] = 10000000
    smoke = deepcopy(continual)
    smoke.update(
        sequences=1,
        games_per_sequence=2,
        bootstrap_samples=100,
        max_api_calls=100,
        max_total_tokens=1000000,
    )
    smoke["opponents"] = {"low_bluff": deepcopy(continual["opponents"]["low_bluff"])}
    packet = {
        "smoke": validate(smoke),
        "continual": validate(continual),
        "shared": validate(shared),
    }
    load_bank(shared["history_bank"], packet["shared"])
    directory.mkdir(parents=True, exist_ok=False)
    for label, config in packet.items():
        atomic_json(directory / f"{label}.json", config)
    guide = f"""# Run packet: {name}

Provider: {provider}; model: {model}. No API key is stored in these files.
Run from the repository root. Read `gamebench/QUICKSTART.md` first.
These settings are a starting point: verify model options and calibrate before freezing.

1. Set the provider API key as a shell environment variable; exclude it from Git.
2. Preview: `python3 -m gamebench run --config {directory.as_posix()}/smoke.json --out gamebench/runs/{name}_smoke --dry-run`
3. Paid smoke run: remove `--dry-run` only after reviewing settings and budget.
4. Inspect manifest/report/failures and actual provider usage before full runs.
5. Full runs: use continual.json (960 games) and shared.json (120 games), each with a new output directory.

No automatic chaining: the smoke run never launches the full experiment.
Keep the model ID, options and output budget identical across the two full configs.
Local token/call guards may stop a run; they are not dollar spending guarantees.
Export complete result directories (see QUICKSTART); exclude API keys.
"""
    (directory / "RUN.md").write_text(guide)
    return {label: plan(c) for label, c in packet.items()}
