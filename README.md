# LLM Game Memory Benchmark — V2

独立的双人游戏实验框架，使用简化 Leduc 扑克和吹牛骰，研究跨局经历利用及固定对手风格变化后的适应。Python 3.11+ 标准库；macOS/Linux 或 Windows WSL；所有命令从仓库根目录执行，不需要部署 AltruAgent。

**V2 与旧运行分开保存，不拼接旧版结果。**旧配置和程序采集的历史库仍保留供复现，当前入口为 `gamebench/run_configs/v2/`。完整机制、参数、统计范围见 [实验设计](docs/DESIGN_V2.md)。本地测试不代表真实 LLM 已完成评测。

## 实验总览

| 实验 | 设计 | 每模型新运行局数 |
| --- | --- | ---: |
| 1 continual | 2游戏 × 2对手 × 3独立序列 × 2座位 × history/none × 20局 | 960 |
| 2 shared | 2游戏 × 2对手 × 3份共同历史 × 2座位 × 5个共同probe | 120 |
| 3 switch | 2游戏 × 2切换方向 × 3序列 × 2座位 × history/none × 切换后10局 | 480 |
| 合计 | 不含 tiny/smoke、可选CFR；复用数据不重复计算 | **1,560** |

每步输入：完整规则、己方合法可见状态、当前局事件、合法动作、允许的历史。只输出动作，不接搜索／引擎／代码执行，不增加反思摘要、理由、检索或预测调用。历史含逐步状态、动作、反馈和终局结果。格式偏离时，只提取唯一 JSON 对象；动作仍必须合法，提取次数单独记录。

固定 low/high 程序不跨局学习：Leduc 弱牌进攻概率0.1/0.6，其他规则相同；骰子 support_target 为0.85/0.35，质疑阈值0.5、距离尺度0.22、随机噪声0.05相同。**已知不可能叫点仍保留**。旧 cautious/aggressive 与可选冻结CFR不混入V2主对照。

## 运行一个模型

已准备 `claude`、`gpt`、`gemini` 三套配置。模型ID、推理与价格信息继承自2026-12-03配置，运行时需核对账户权限、参数支持和费率；三家medium不代表相同计算预算。

```bash
python3 --version
python3 -m unittest discover -s gamebench/tests -q

GAMEBENCH_MODEL=claude  # 或 gpt、gemini
GAMEBENCH_CONFIG="gamebench/run_configs/v2/$GAMEBENCH_MODEL"
```

| 配置 | 模型ID | key变量 | 推理设置／单次输出预算 |
| --- | --- | --- | --- |
| claude | claude-opus-5-5 | ANTHROPIC_API_KEY | medium／8,192 |
| gpt | gpt-6.2-astra | OPENAI_API_KEY | medium／8,192 |
| gemini | gemini-4-carbon | GEMINI_API_KEY | 默认medium／32,768 |

当前候选配置用于校准；正式比较前冻结输出和计算预算政策。key只作为环境变量，不写入JSON，程序不自动加载`.env`。

```bash
case "$GAMEBENCH_MODEL" in
  claude) GAMEBENCH_KEY_ENV=ANTHROPIC_API_KEY ;;
  gpt) GAMEBENCH_KEY_ENV=OPENAI_API_KEY ;;
  gemini) GAMEBENCH_KEY_ENV=GEMINI_API_KEY ;;
esac
printf '%s: ' "$GAMEBENCH_KEY_ENV"
read -r -s gamebench_key_value
printf '\n'
export "$GAMEBENCH_KEY_ENV=$gamebench_key_value"
unset gamebench_key_value
```

先预览，再做付费小测试：

```bash
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/tiny.json" --out "gamebench/runs/${GAMEBENCH_MODEL}_tiny_v2" --dry-run
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/tiny.json" --out "gamebench/runs/${GAMEBENCH_MODEL}_tiny_v2"
```

tiny为8局，smoke为16局，只用于技术检查。不同种子仍可能碰巧生成相同牌面。检查 manifest 的 complete 状态、非法率、提取次数、截断、token与实际账单；较短历史的测试不能充分验证正式后期长历史费用。tiny有5美元本地估算守卫，**正式配置不自动继承该美元上限**。新输出目录不能覆盖旧目录。

### 实验一：先完成各模型的 continual

```bash
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/continual.json" --out "gamebench/runs/${GAMEBENCH_MODEL}_continual_v2" --dry-run
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/continual.json" --out "gamebench/runs/${GAMEBENCH_MODEL}_continual_v2"
```

完成应有960局。模型与条件、low/high、两个座位在对应序列／局位置使用相同物理发牌，三条序列则使用不同种子。history逐局累积到19局；none仍保留当前局事件。动作路径允许分化，API输出不保证可复现。

### 实验二：三份真实来源齐备后导入共同历史

来源计划为 [history_sources.json](gamebench/configs/v2/history_sources.json)，默认预先固定：

| 历史ID | 实验一来源 | 序列（程序从0编号） | 取哪些局 |
| --- | --- | ---:| --- |
| H1 | Claude history组 | 0 | 前5局 |
| H2 | GPT history组 | 1 | 前5局 |
| H3 | Gemini history组 | 2 | 前5局 |

每个游戏、目标对手、模型座位都各自建立这三份历史；目标对手保持相同。不同LLM来源与不同发牌序列同时控制。不是每个模型只看自己的历史。来源、序列和前5局在结果产生前固定，不按输赢或预期效果挑选。

```bash
python3 -m gamebench histories-from-runs \
  --config gamebench/run_configs/v2/claude/shared.json \
  --sources gamebench/configs/v2/history_sources.json \
  --out gamebench/runs/v2_shared_trajectories.json

python3 -m gamebench run --config "$GAMEBENCH_CONFIG/shared.json" --out "gamebench/runs/${GAMEBENCH_MODEL}_shared_v2"
```

导入不调用API。默认来源目录必须与实验一输出一致；自定义路径／模型标签时需事先修改来源计划和相应switch配置。代码校验来源完整性、版本、规则、对手、座位和合法回放。三个来源不足时停止，**不拿程序历史冒充LLM历史**。

共24份五局历史。所有模型读取相同H1/H2/H3，且三份历史分别测试同一组S1–S5。每个格子独立开始，不累积probe经历；5个测试种子不随历史编号、模型或对手风格变化。自然重复牌面会记录，不自动剔除。完成应有120局／模型。

历史库记录来源哈希、初始牌面ID、轨迹重复情况和差异节点覆盖。不同来源不保证证据量相同；重复仅报告，不按成绩重新筛选。“轨迹＋理由”是后续备选，当前不实现。

### 实验三：自己的实验一完成后运行 switch

```bash
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/switch.json" --out "gamebench/runs/${GAMEBENCH_MODEL}_switch_v2" --dry-run
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/switch.json" --out "gamebench/runs/${GAMEBENCH_MODEL}_switch_v2"
```

每条完整序列20局，第11局切换。low→low、high→high完整引用实验一；low→high、high→low引用各自原策略的前10局，只新增后10局。模型不收到切换通知。history携带原前缀，none不读取跨局历史。

`reuse_from`默认指向对应的 `${GAMEBENCH_MODEL}_continual_v2`。来源的模型配置、代码、对手、种子、记忆设置必须相同；所有复用单元在新请求前校验，不允许拼旧版本。

完成时 manifest 应显示：`completed_games:1920`、`reused_games:1440`、`new_games:480`。这是1920条逻辑记录，**只有480局新运行**；复用数据的原调用／用量放在source_resources，新运行计费统计为0，不重复计费。引用的前缀、对照不是新的独立样本。

主要看切换后前5局、最后5局、整个后10局收益，以及与固定新对手对照的配对差。当前不将“恢复时间”作为V2结论，reset_at_switch暂不加入主实验。

## 续跑、分析与导出

```bash
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/continual.json" --out "gamebench/runs/${GAMEBENCH_MODEL}_continual_v2" --resume

# 完成各模型的shared后，生成跨模型配对统计；不请求API
python3 -m gamebench compare --runs \
  gamebench/runs/claude_shared_v2 gamebench/runs/gpt_shared_v2 gamebench/runs/gemini_shared_v2 \
  --out gamebench/runs/shared_comparison_v2
```

续跑只允许调整预算上限，要求相同代码、资产及配置。成功请求和复用记录不会重复执行。来源文件也需保留且不改变。未决API请求可能已计费，程序拒绝自动重发，不能手改manifest或删除reservation绕过。

| 文件 | 内容 |
| --- | --- |
| manifest.json | 设计版本、代码／历史库哈希、完成状态、新运行／复用数量、预算用量 |
| games.jsonl | 每局收益、回放、历史哈希、初始状态ID、测试ID、复用来源 |
| calls.jsonl | 实际调用的完整输入、文本响应、usage与耗时；复用局不重复生成调用 |
| audit.jsonl | 仅评估者使用的全知审计，绝不进入模型输入 |
| histories.jsonl | 本次shared实际读取的冻结历史 |
| summary.csv / paired_gains.csv | 分组结果／实验一和三的history−none配对差 |
| curves.csv / report.html | 窗口曲线与离线报告 |
| model_comparisons.csv | V2 shared的跨模型配对收益差及探索性区间；单模型运行时为空 |
| switch_windows.csv | V2切换后first5／last5／post_all及对照差 |
| case_inventory.csv | 历史、初始状态、轨迹ID及实际到达的策略差异节点 |
| failures.jsonl / reservations.jsonl | 运行错误与预算预留 |

结果打包导出，保留三个完整运行目录及commit；不得包含key或环境变量转储。

```bash
git rev-parse HEAD
tar -czf "gamebench/runs/${GAMEBENCH_MODEL}_results_v2.tar.gz" \
  "gamebench/runs/${GAMEBENCH_MODEL}_continual_v2" \
  "gamebench/runs/${GAMEBENCH_MODEL}_shared_v2" \
  "gamebench/runs/${GAMEBENCH_MODEL}_switch_v2"
```

主指标按游戏分别报告净收益，Leduc不以胜率替代筹码盈利。实验一按序列配对、合并两个座位；实验二重采样选定历史与共同probe两个维度、保持座位配对；实验三按匹配序列比较，不将复用对照重复算成独立数据。3份历史、5个probe和3条序列均为pilot规模，区间是探索性的，不能据此保证模型排名或泛化到任意历史／模型来源。

## 参数与错误处理

完整参数和规则见 [DESIGN_V2.md](docs/DESIGN_V2.md)。核心可变项：`models`、`max_output_tokens`、厂商`options`、`timeout_s`、`transport_retries`、预算上限和输出路径；校准后冻结。`design_version:v2`、seed、对手、条件、历史来源和复用关系改变后必须新建实验版本。

- `max_api_calls`是逻辑请求上限，不是局数；当前候选禁用自动网络重试。
- `max_total_tokens`与可选`max_estimated_usd`是本地估算守卫，不是账户账单硬限额。美元守卫要求配置pricing。
- 输出截断、网络错误、预算停止分别记录，不能当作游戏失败伪造收益。
- 无唯一JSON对象或非法动作：Leduc惩罚−13、骰子−1，非法率单列；额外文字包含唯一合法JSON时接受并计数。
- 缺少真实历史、复用来源或版本不匹配：付费请求前失败。
- partial结果中的不完整配对块不进入主要收益区间，排错计数仍保留。

本地全流程验收及代码结构见 [快速指南](gamebench/QUICKSTART.md)。旧版完整说明见 [V1历史文档](docs/legacy/EXPERIMENT_V1.md)；不要把旧运行用于V2拼接。
