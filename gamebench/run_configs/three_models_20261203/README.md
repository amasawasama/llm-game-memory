> V1 historical protocol. Current V2 design: docs/DESIGN_V2.md at repository root. Do not splice V1 runs into V2.

# 三家高能力模型：先做每模型 8 局的小测试

这些文件已经生成，不需要再执行 prepare。生成日期：2026-12-03。仅做了离线校验，**尚未发送付费请求，尚未验证实际 API 账户的对应模型权限**。

| 目录 | API 模型 ID | 推理设置 | 单次输出上限 | key 环境变量 |
| --- | --- | --- | --- | --- |
| claude | claude-opus-5-5 | output_config.effort: medium | 8,192 | ANTHROPIC_API_KEY |
| gpt | gpt-6.2-astra | reasoning.effort: medium | 8,192 | OPENAI_API_KEY |
| gemini | gemini-4-carbon | 采用官方默认 medium | 32,768 | GEMINI_API_KEY |

模型与参数来源：[Claude 模型说明](https://platform.claude.com/docs/en/models/opus-5-5/overview)、[Claude effort](https://platform.claude.com/docs/en/build-with-claude/effort)、[GPT 模型说明](https://developers.openai.com/api/docs/models/gpt-6.2-astra)、[Gemini 模型与输出预算建议](https://aistudio.google.com/docs/whats-new-gemini-4-carbon)、[Gemini 价格](https://aistudio.google.com/docs/pricing#gemini-4-carbon)。选择 Opus 是高能力通用起点，不声称它是 Anthropic 所有产品中最强的模型。

三家的 medium 并不代表相同计算量。Gemini Carbon 官方建议已有较小输出预算的应用至少提高到 32,768，因此小测试先这样设置；其他两家先试 8,192。这是接口和预算校准，**不是公平的模型强弱评测设置**。发生截断时应调整并重新校准，而不是把截断当作非法动作。

## 这次实际跑多少

每个 `tiny.json`：

- 两个游戏 × 一个低诈唬程序对手 × 一条序列 × 两个座位 × 连续两局 = **8 局**。
- 只有 history 条件：每条序列第 1 局无历史，第 2 局能读自己第 1 局。
- 三模型全部跑完共 **24 局**；每局可能调用模型多次。
- 没有反思、预测、工具调用，也不更新模型权重。
- 最多 64 次逻辑请求、1,000,000 估算 token，并设 **5 美元／模型的本地估算守卫**；无自动网络重试。

5 美元不是预计花费，也不是供应商账单的硬限额。程序使用文件里注明日期／来源的标准文本费率估算；若费率或计费项目变化，以实际账单为准。预算守卫可提前停止，所以不能保证所有局数都完成。先运行一个模型，检查实际消耗，再决定是否运行另两个。

## 1. 设置 key

从仓库根目录，在 Bash/Zsh 中执行下面的辅助函数（输入 key 不回显，也不写进命令历史）：

```bash
set_gamebench_key() {
  printf '%s: ' "$1"
  read -r -s gamebench_key_value
  printf '\n'
  export "$1=$gamebench_key_value"
  unset gamebench_key_value
}

# 可先只设置本次运行所需的 key
set_gamebench_key ANTHROPIC_API_KEY
set_gamebench_key OPENAI_API_KEY
set_gamebench_key GEMINI_API_KEY
```

三家的 key 各自独立。key 不得写入配置或结果包，程序也不读取聊天网页的登录状态。

## 2. 离线预览

```bash
python3 -m gamebench run --config gamebench/run_configs/three_models_20261203/claude/tiny.json --out gamebench/runs/claude_tiny_v1 --dry-run
python3 -m gamebench run --config gamebench/run_configs/three_models_20261203/gpt/tiny.json --out gamebench/runs/gpt_tiny_v1 --dry-run
python3 -m gamebench run --config gamebench/run_configs/three_models_20261203/gemini/tiny.json --out gamebench/runs/gemini_tiny_v1 --dry-run
```

这一步不需要 key、不请求 API。应看到每个模型 `evaluation_games:8`。

## 3. 真正运行（付费）

建议逐个执行并检查结果，不必一次启动三家：

```bash
python3 -m gamebench run --config gamebench/run_configs/three_models_20261203/claude/tiny.json --out gamebench/runs/claude_tiny_v1

python3 -m gamebench run --config gamebench/run_configs/three_models_20261203/gpt/tiny.json --out gamebench/runs/gpt_tiny_v1

python3 -m gamebench run --config gamebench/run_configs/three_models_20261203/gemini/tiny.json --out gamebench/runs/gemini_tiny_v1
```

输出目录必须是新目录。三套配置使用同样游戏、对手、种子和座位，但模型自行选动作后路径可能不同。任何命令都不会自动启动下一项或正式实验。

## 4. 看什么算通过

打开对应输出目录：

1. `manifest.json`：正常完成应有 `status:complete`、`completed_games:8`。
2. `failures.jsonl`：不应出现截断或接口错误。
3. `summary.csv`／`report.html`：检查非法动作率；若不为零，查看 `calls.jsonl` 的输出是否符合动作 JSON。
4. `calls.jsonl`：第 2 局调用的 `payload.previous_games` 应有一局回放；原始 usage 保留。
5. 核对 manifest 的用量估算及供应商真实账单。两家使用的 token 字段可能不同，Gemini 思考 token 会计入输出成本。

仅一条独立序列，不会给出有意义的置信区间；tiny 没有无记忆组，配对增益文件为空。**不要用这 8 局的输赢比较模型能力或证明记忆有效。**

## 5. 后续配置已经备好，但先不要直接跑满

每个目录还包含：

- `smoke.json`：16 局，包括 history/none，用于进一步检查分组。
- `continual.json`：正式实验一 960 局。
- `shared.json`：正式实验二 120 局，读取共同五局历史库。
- `RUN.md`：通用运行说明；本文件的 tiny 步骤优先用于第一次测试。

tiny 通过后，再校准长历史的输入长度、输出预算和实际费用，将修改同步到全部正式配置。正式配置只有调用／token 上限，**没有继承 tiny 的 5 美元守卫**；必须在核对全量预算后再启动。正式对比还需确定计算预算政策，不能把相同的 medium 字样当作公平预算的证明。

若需要重新生成一套配置，可使用 `python3 -m gamebench prepare --help`；通用 prepare 不会自动查模型或添加这些有日期的价格及专用参数。
