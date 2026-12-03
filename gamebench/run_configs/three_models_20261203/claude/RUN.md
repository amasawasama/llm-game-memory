# Run packet: claude

Provider: anthropic; model: claude-opus-5-5. No API key is stored in these files.
Run from the repository root. Read `gamebench/QUICKSTART.md` first.
These settings are a starting point: verify model options and calibrate before freezing.

1. Set the provider API key as a shell environment variable; exclude it from Git.
2. Preview: `python3 -m gamebench run --config gamebench/run_configs/three_models_20261203/claude/smoke.json --out gamebench/runs/claude_smoke --dry-run`
3. Paid smoke run: remove `--dry-run` only after reviewing settings and budget.
4. Inspect manifest/report/failures and actual provider usage before full runs.
5. Full runs: use continual.json (960 games) and shared.json (120 games), each with a new output directory.

No automatic chaining: the smoke run never launches the full experiment.
Keep the model ID, options and output budget identical across the two full configs.
Local token/call guards may stop a run; they are not dollar spending guarantees.
Export complete result directories (see QUICKSTART); exclude API keys.
