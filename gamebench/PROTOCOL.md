> V1 historical protocol. Current V2 design: docs/DESIGN_V2.md at repository root. Do not splice V1 runs into V2.

# Frozen pilot protocol

This pilot measures performance changes attributable to access to legal prior-game replay. It does not update model weights, request reflection, summarize/retrieve history, or expose opponent policy parameters. Successful adaptation is evidence about this task, not a pure, prior-knowledge-free measure of general reasoning.

## Inputs and actions

Each stateless model request contains full game rules, the current player observation and enumerated legal actions, and the allowed past replays. Replay is a terminal player-view record containing that player's card/dice, public action events, legal reveals and payoff. Folded Leduc hands remain hidden. Seeds, full audits and opponent parameters stay outside prompts. Opponent label B is stable. Public actions from the ongoing game remain available in every arm.

- **Leduc-small-v1**: six cards J,J,Q,Q,K,K, one private card each and one public card; antes 1, bet increments 2/4, two aggressive actions maximum per betting round. Pair wins; otherwise higher rank wins. Return is net chips. Seat 0 opens each round. Maximum investment is 13 chips. Malformed/illegal model actions receive −13, separately counted.
- **Liar's Dice small**: two dice per player, faces 1–3, 3 wild. Increase the bid or challenge. Four dice determine whether the last quantity/face claim is true. One challenge ends one game; reward ±1. Illegal action receives −1. This is not full elimination-style Liar's Dice.

The exact text and hashes are in `artifacts/rules_v1.json`; each run additionally records code and artifact hashes. A game implementation change requires a new experiment, not a resume.

## Frozen opponents

Formal configs use `kind: style`; old cautious/aggressive presets are retained for demo compatibility only.

- Leduc low/high: weak current-rank equity (<0.5 under the remaining-card prior) attacks with probability 0.10/0.60. Value aggression is identical (0.8); conditional call/fold behavior is identical. This is a deliberately simplified stationary style, not a claim about equilibrium-optimal play. At a capped betting node aggression is unavailable.
- Dice low/high: bid support target 0.85/0.35; all other mechanics, including challenge threshold 0.5 and exploration 0.05, are identical. Softmax over legal bids uses their truth probability under a uniform hidden-dice prior. Legal constraints mean the target is not the realized bid truth frequency.
- Leduc CFR+: trained offline for this exact game, then frozen. The checked-in JSON contains the average policy, iteration count, rule hash and exact information-set-consistent best-response analysis. No training during evaluation; no solver hints in model prompts. No CFR opponent is claimed for Dice.

`check-opponents` checks normalized legal distributions, stationarity, measured behavior and returns against random play. For Leduc it also computes exact best-response values. A reasonable style opponent need not be optimal; it must be stationary, legally informed, behaviorally distinct and offer measurable room for exploitation. These checks do not establish that an LLM can discover the exploit.

## Experiment 1: own evolving replay

Two games × two style opponents × three independent sequences × both seats × 20 games × history/no-history = **960 games per model**. History receives all preceding permitted replays in its own sequence. No-history receives none from previous games. No reflection calls, diagnostics, truncation, or history retrieval. Conditions and models share initial deals and deterministic opponent randomization keyed by public history; divergent public histories can produce different opponent actions.

Both seats are paired within each independent sequence. Primary metric is paired mean return gain with a sequence-cluster bootstrap 95% interval. Report per-game units, invalid actions, tokens and latency too. Three independent sequences make this a feasibility pilot, not a conclusive ranking. CFR evaluation is an additional Leduc-only run, not included in 960.

## Experiment 2: identical fixed replay

24 history sets = two games × two opponents × three independent seeds × two seats. Each set has exactly five collector games against the same frozen policy used in subsequent probes. Collector is a seeded, memoryless random program. No filtering by outcome, no matching to a tested LLM's private trajectory, and no opponent cross-game learning. Uniform card/dice randomness and multiple independent sets reduce homogeneity; record coverage rather than selecting favorable histories.

Each tested model receives the identical five replays, then plays five probes with fresh deals. Every probe restarts from that same frozen history: **120 games per model**. No probe replay is appended to another probe. Paired cross-model conditional returns are interpretable; this experiment alone cannot estimate a causal benefit of memory because it intentionally has no no-memory arm. Experiment 1's trajectories are not a matched baseline for this bank. The 120 collector games are generated once and shared, not charged per model.

Experiments 1+2 therefore total **1,080 evaluation games per model**, correcting the earlier 1,020 estimate. This excludes CFR and the adaptation extension.

## Adaptation extension

Use paired stationary A→A, A→B and B→B schedules, matched switch points, deals, seats and sequence seeds. Retain the stable label B, do not announce the switch. Compare full history, no history, and reset-at-switch as a diagnostic control. Examine post-switch returns relative to the stationary B→B reference, early adaptation loss and windowed recovery. Recovery is a descriptive threshold, not direct evidence of detecting a switch. Repeat both switch directions and several independent sequences. Do not add explicit opponent predictions to the primary action prompt.

## Operational controls

- Real model IDs and supported reasoning/output settings must be calibrated first, then frozen. `pilot_api_template.json` intentionally fails validation until its placeholder is replaced. Local checks never call an API.
- `max_api_calls` counts logical generation requests; retries may cause additional HTTP attempts. Set `transport_retries: 0` for clean cost calibration. Raw attempt counts are logged.
- Optional `max_total_tokens` and `max_estimated_usd` guard requests using byte-based input reservations, configured output limits and retry allowance. Dollar caps require explicit per-model pricing (`input_per_million`, `output_per_million`, optional `cached_input_per_million`, `as_of`, `source`). Missing usage or retries retain conservative reservations. Actual provider billing may differ; these are not guaranteed account-level spending limits. No prices are silently assumed.
- Successes are flushed to disk. `--resume` requires identical source, artifacts and experiment settings; only caps may change. Completed games and successful requests are reused while reconstructing legal memory. A trailing torn JSONL record may be repaired; interior corruption fails. Only one process may write a run directory (POSIX lock).
- A lost API response can have an unknown charge. Such a reservation blocks automatic resending on resume. Inspect it, then start a separately documented run; do not silently delete the reservation.
- Output truncation stops the run and is not scored as an illegal action. Calibrate a larger output budget in a new run. Network errors and guard stops are separately logged; incomplete paired sequence clusters are excluded from primary means.
- Audit is written before the completed-game record. A crash between these writes can leave a duplicate audit on replay; join audits by `case_id` and use `games.jsonl` as the unique completion ledger.
