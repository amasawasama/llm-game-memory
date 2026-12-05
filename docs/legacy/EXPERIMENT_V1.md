> 历史设计 V1，仅供旧运行解释；当前设计见仓库根 README。

# LLM Game Memory Benchmark

本仓库用于运行独立的双人游戏实验：观察 LLM 是否能利用跨局经历改善决策，以及不同模型如何利用同一份经历。**不需要部署 AltruAgent 平台、运行服务器或训练另一个 LLM 对手。**

本文包含单模型运行步骤、实验原理和参数说明。正式运行前需固定代码版本、模型设置和预算；当前配置仍是待真实 API 校准的 pilot，不是已经完成的模型能力评测。

## 运行一个模型：从克隆到返回结果

### A. 获取指定代码，选择一个模型

克隆仓库，进入仓库根目录，并切换到实验指定的 commit。以下命令适用于 **macOS/Linux 的 Bash/Zsh，或 Windows WSL**；需要 Python 3.11+。实验模块只用标准库，不必安装旧平台依赖，不必运行 `pip install .`。

```bash
python3 --version
python3 -m gamebench --help
python3 -m unittest discover -s gamebench/tests -q

# 三选一；后续整套命令复用这个选择
GAMEBENCH_MODEL=claude
# GAMEBENCH_MODEL=gpt
# GAMEBENCH_MODEL=gemini
GAMEBENCH_CONFIG="gamebench/run_configs/three_models_20261203/$GAMEBENCH_MODEL"
GAMEBENCH_OUT="gamebench/runs/${GAMEBENCH_MODEL}_run01"
```

`GAMEBENCH_CONFIG` 指向配置，`GAMEBENCH_OUT` 是本次结果的目录前缀。第一次使用新名字，不能覆盖已有结果。所有命令从仓库根目录执行，不要先进入 `gamebench/`。

已备好的单模型配置（核对日期 2026-12-03）：

| 选择 | API 模型 ID | provider／key 环境变量 | 当前推理设置 | 输出上限／调用 |
| --- | --- | --- | --- | --- |
| `claude` | `claude-opus-5-5` | anthropic／ANTHROPIC_API_KEY | output_config.effort=medium | 8,192 |
| `gpt` | `gpt-6.2-astra` | openai／OPENAI_API_KEY | reasoning.effort=medium | 8,192 |
| `gemini` | `gemini-4-carbon` | gemini／GEMINI_API_KEY | 官方默认 medium | 32,768 |

这些参数用于首次技术校准。不同厂商的 medium 和 token 并不等价，当前输出上限也不同；正式比较前需冻结明确的预算政策。模型权限与参数支持必须通过自己的 API 账户验证。版本／参数来源及价格记录见[三模型配置说明](../../gamebench/run_configs/three_models_20261203/README.md)。

每个模型目录里都有下面四个配置；**一次只跑自己选中的模型**：

| 配置 | 用途 | 计划局数 | 是否付费 |
| --- | --- | --- | --- |
| `tiny.json` | 最小连通性、动作格式和短历史检查 | 8 | 去掉 --dry-run 后付费 |
| `smoke.json` | 进一步检查 history／none 两个条件 | 16 | 同上 |
| `continual.json` | 实验一：自己的历史 vs 无跨局历史 | 960 | 同上 |
| `shared.json` | 实验二：相同五局历史后的独立 probe | 120 | 同上 |

### B. 在同一个终端设置 key

以下按刚才选择的模型读取 key，输入不会回显；不要把真实 key 写进 JSON、Git 或命令示例。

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

程序只读取环境变量，不自动读取 `.env`，也不使用浏览器聊天账号的登录状态。三个厂商的 key 不能互换。已有冻结配置时，直接使用其中的 model ID 和策略参数。

### C. 离线预览，再跑最小付费测试

```bash
# 只核算规模，不请求 API、不写运行结果
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/tiny.json" --out "${GAMEBENCH_OUT}_tiny" --dry-run

# 付费调用：每模型 8 局，不会自动启动其他实验
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/tiny.json" --out "${GAMEBENCH_OUT}_tiny"
```

tiny 是 **2 游戏 × 1 程序对手 × 1 序列 × 2 座位 × 2 局 × 1 个 history 条件 = 8 局**。每条短序列第 1 局无过去历史，第 2 局读自己第 1 局。一次游戏可能包含多次 API 调用。

检查输出目录中的 `manifest.json`：应为 `status:complete`、`completed_games:8`；打开 `report.html` 看非法动作率和资源使用，检查 `failures.jsonl` 及供应商账单。每模型 tiny 有 64 次逻辑调用、1,000,000 估算 token 和 **5 美元本地估算守卫**，可能提前停止。5 美元不是预计花费，也不是供应商账单硬限额。

tiny 只有一条独立序列、没有 none 条件，不能据此判断模型强弱或记忆收益。它也不能充分验证正式实验最长历史的成本和上下文预算。完成小测试的输出、用量和费用检查后，必要时调整配置，在新目录重试，并把模型设置同步到两份正式配置。

### D. 配置和预算确认后，运行一个模型的两项正式实验

```bash
# 先离线核对规模，应分别是 960 和 120
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/continual.json" --out "${GAMEBENCH_OUT}_continual" --dry-run
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/shared.json" --out "${GAMEBENCH_OUT}_shared" --dry-run

# 下面两条会实际付费；逐条运行，不自动串联
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/continual.json" --out "${GAMEBENCH_OUT}_continual"
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/shared.json" --out "${GAMEBENCH_OUT}_shared"
```

完整运行时，两个 manifest 应分别是 `complete`、960 局和 `complete`、120 局。总计 **1,080 局／模型**，不含 tiny／smoke／可选 CFR。正式配置有调用与 token 守卫，**不自动继承 tiny 的 5 美元守卫**；正式运行前需核定全量预算，按需配置 `max_estimated_usd`。

**保持不变：**游戏、对手、种子、座位、序列数、历史条件与共享历史库。实验二不要自行重采集历史。**需校准并冻结的设置：**实际模型 ID、供应商参数、校准后的输出预算、预算上限和输出目录；模型／推理／输出设置应在两项正式实验中保持一致。修改实验参数后的运行应单独标记，不能混成同一套评测。

如果需要新模型配置，生成命令如下；它不发起 API 请求：

```bash
python3 -m gamebench prepare --provider openai --model ACTUAL_MODEL_ID --name my_model --out gamebench/run_configs/my_model
```

把 `ACTUAL_MODEL_ID` 换成准确 ID。生成器不会联网确认型号权限，也不会自动附加当前价格；支持的 provider、参数和费用设置见下文。

### E. 续跑与结果导出

相同代码、资产与实验配置下，中断后在原命令末尾加 `--resume`，仍使用原输出目录：

```bash
python3 -m gamebench run --config "$GAMEBENCH_CONFIG/continual.json" --out "${GAMEBENCH_OUT}_continual" --resume
```

只有预算上限可在续跑时调整；换模型、改推理参数或更新代码后需要新运行。程序会复用成功请求和已完成游戏。出现“uncertain API request”时不自动重发，因为请求可能已经计费；保留日志并核查请求与计费状态，不能删除 reservation 或手改 manifest 绕过检查。

完整结果包包含两个实验的全部输出目录：

```bash
git rev-parse HEAD
tar -czf "${GAMEBENCH_OUT}_results.tar.gz" "${GAMEBENCH_OUT}_continual" "${GAMEBENCH_OUT}_shared"
```

结果元信息包括 commit、完成状态、参数校准变更和实际 API 用量／费用。结果默认被 Git 忽略，可单独打包导出；结果包不得包含 key、`.env` 或完整环境变量列表。不完整运行保留 partial 结果和报错用于排查。

## 实验设计与全部配置说明

下文解释为什么这样分组、模型看到什么、历史如何累积、对手怎样生成动作以及统计方式。默认配置固定这些研究设计。

## 1. 当前已确定的设置

| 项目 | 当前设置 |
| --- | --- |
| 游戏 | 简化 Leduc 扑克、简化双人吹牛骰 |
| 主实验对手 | 低／高诈唬倾向的固定随机程序，各游戏两种 |
| 对手跨局学习 | 不学习、不读取此前对局；同一配置的动作分布固定 |
| 模型输入 | 规则＋玩家可见状态＋当前局事件＋合法动作＋允许的历史 |
| 模型输出 | 如 `{"action_id":"call"}`，每次只能选一个合法动作 |
| 工具 | 框架不接引擎、搜索、代码执行或外部策略工具 |
| 历史内容 | 完整玩家视角回放及收益；不加入反思摘要、筛选或检索 |
| 额外预测 | `diagnostics:false`，不增加对手预测调用 |
| 游戏随机种子 | 根种子 `seed:42`，再派生不同序列、游戏位置的种子 |
| 座位 | 每个实验组合都测 seat 0、seat 1；seat 0 先行动 |
| 独立重复 | `sequences:3`；两个座位在同一序列内配对 |
| 曲线窗口 | 每 5 局一个窗口，`curve_window:5` |
| 置信区间 | 序列级 bootstrap 1,000 次，报告 95% 区间 |
| 主实验规模 | 实验一 960＋实验二 120＝**1,080 局／模型** |
| 共享历史采集 | 另有 120 局本地程序采集，所有模型共用，不按模型重复采集 |
| CFR 对照 | 额外的 Leduc-only 配置，当前为 240 局／模型，不计入 1,080 |

这是一轮可行性 pilot。只有三条独立序列，区间可能不稳定；它适合检查现象和估算正式规模，不能直接作为可靠的模型排名。跨局收益差可以减少对初始游戏熟悉程度的依赖，但不能完全消除先验知识、基础水平、探索方式和可提升空间的影响。

### 配置参数索引

配置使用 JSON。**文件里写出的值优先于程序默认值**。序列、座位、条件和局数共同决定费用，不能只看某一个字段。`validate`／`--dry-run` 是检查最终计划的入口。

#### 实验层参数

| 参数 | 含义 | 本次正式设置／适用范围 |
| --- | --- | --- |
| `mode` | 调度方式 | 实验一 `continual`，实验二 `shared`；扩展为 `switch` |
| `games` | 游戏 ID 列表 | `["leduc","liars_dice"]`；CFR 对照只含 leduc |
| `models` | 本地标签 → 模型配置的映射 | 单模型运行只放一个；标签不是 API model ID |
| `opponents` | 对手标签 → 冻结策略配置 | low_bluff、high_bluff 两种，不能因被测模型不同而改变 |
| `conditions` | 跨局历史处理方式 | 实验一 `["none","history"]`；实验二 `["history"]`；边界诊断可加 reset_at_switch |
| `seed` | 根随机种子 | 42；从它派生发牌、骰子、程序动作等种子，不保证供应商 LLM 输出可复现 |
| `sequences` | 每游戏／对手的独立序列数 | 3；程序未填时默认为 5，不是正式设置 |
| `games_per_sequence` | 每座位／条件的连续局数 | 实验一 20；switch 示例 30；shared 不用它决定 probe 数 |
| `memory_games` | 允许保留的最近完整局数 | `null`＝全部允许历史；正整数是显式滚动历史条件，本次不使用 |
| `history_lengths` | shared 的历史检查点列表 | 实验二 `[5]`；continual 中不生效。程序默认 `[0,5,15]` 不是本次 shared 设置 |
| `probe_games` | 每份历史／座位的独立测试局数 | 实验二 5；continual 中不生效 |
| `collector` | 历史采集程序 | random；也支持 heuristic。只影响本地采集，不是被测 LLM |
| `history_bank` | 外部冻结历史库路径 | 实验二指向 `gamebench/artifacts/shared_history_5.json`，仅 shared 可用；未指定时运行时本地采集 |
| `diagnostics` | 是否额外调用模型预测隐藏事件 | false；开启会增加费用并改变实验条件 |
| `bootstrap_samples` | 序列级区间重采样次数 | 1,000；不是游戏数，也不产生 API 请求 |
| `curve_window` | 汇总曲线每个窗口的局数 | 5；不改变实际输入历史长度 |
| `schedules` | switch 的命名日程 | 每项必须有 before、after（对手标签）和 at（切换前局数）；主实验不用 |
| `recovery_tolerance` | switch 的描述性恢复容差 | 示例 0.1，单位为游戏收益；主实验不用 |
| `max_api_calls` | 外部逻辑生成请求上限 | tiny 64；正式 10,000。不是局数，也不一定是实际 HTTP 请求数 |
| `max_total_tokens` | 本地 token 预算守卫 | tiny 1,000,000；正式 10,000,000；基于预留检查，可能提前停止 |
| `max_estimated_usd` | 可选的本地美元预算守卫 | tiny 5；正式文件未设，启动前按预算决定；设置时要求每个 API 模型有 pricing |

双座位在程序中固定遍历 0、1，不存在单独的 `seat` 配置参数。正式实验二使用外部 bank 后，collector 相关字段用于兼容性签名，不代表运行时还要重新采集。

#### `models` 中每个模型的参数

| 参数 | 含义与当前约定 |
| --- | --- |
| `provider` | openai／openai_chat／anthropic／gemini，或仅本地检查用 local |
| `model` | 供应商实际可调用的准确模型 ID；local 只能为 random／heuristic／adaptive |
| `options` | 厂商专属生成设置；不允许覆盖工具、提示、会话和输出上限等框架字段。各厂商结构见前面单模型表与后面接口表 |
| `max_output_tokens` | 每次生成的输出预算，推理 token 可能占其中一部分；正式候选当前为 8,192／8,192／32,768。未填时适配器默认 1,024，故真实推理模型应显式填写 |
| `timeout_s` | 单次 HTTP 请求等待时间；三模型配置 300 秒，适配器默认 120 秒；不是每局游戏的规则时间限制 |
| `transport_retries` | 同一逻辑请求最多自动重试几次；本次 0，适配器默认 2。网络重试不等于纠正非法动作 |
| `base_url` | 可选自定义 API 根地址；默认官方端点，仅允许远程 HTTPS 或本机 HTTP，不要在 URL 中放 key |
| `api_key_env` | 可选的密钥环境变量名称；默认见前面模型表，值是变量名而非 key |
| `api_version` | 可选 Anthropic 版本请求头；默认 2023-06-01；其他接口不用 |
| `pricing` | 每百万 token 美元费率及记录来源；只用于本地估算，不改变供应商账单 |

`pricing` 子项：`input_per_million`、`output_per_million` 必需；`cached_input_per_million` 可选，缺失时按普通输入费率估算；`as_of` 和 `source` 记录价格日期与来源。已有三模型配置记录了 2026-12-03 查询的费率；运行时如有变化应核查更新，不要把历史报价当作长期保证。

#### `opponents` 中每个对手的参数

正式风格对手用 `{"kind":"style","bluff":0.1,"support_target":0.85}`：bluff 只控制 Leduc 弱牌进攻，support_target 只控制骰子叫点采样目标，其余行为保持一致。high 对应 0.6／0.35。它们是两种游戏各自的风格轴，不是在同一个游戏里同时改变两项。

CFR 用 `{"kind":"cfr","path":"gamebench/artifacts/leduc_cfr_2000.json"}`，要求 Leduc-only 配置；没有运行时训练选项。旧演示对手还支持 bluff、value_bet、call_bias、support_target、challenge_threshold、noise 六种启发式参数或 cautious／balanced／aggressive 预设，**不用于当前正式单维度风格实验**。


## 2. 两个游戏如何玩

### Leduc-small-v1：用下注观察对手如何处理强牌和弱牌

牌堆是 **J、J、Q、Q、K、K**，每人一张私牌，先各付 1 筹码底注。第一轮下注后，翻一张公共牌，再进行第二轮下注。第一轮加注增量为 2，第二轮为 4；每轮最多两次进攻动作，首次 bet 也算一次。每轮均由 seat 0 开始。

合法动作由环境枚举：`check` 过牌、`bet` 下注、`call` 跟注、`raise` 加注、`fold` 弃牌。与公共牌组成对子者胜，否则比较 K>Q>J；相同则平分底池。收益是本局净筹码，不是简单的赢／输局数。

**例子：**A 私牌 Q、B 私牌 K。双方 ante 后各投入 1；第一轮 A check、B bet 2、A call 2。公共牌翻 Q。第二轮双方 check。A 的 Q 对子胜过 B 的单张 K，底池 6，A 净赚 3、B 净亏 3。对手的私牌只在摊牌时公开；如果有人弃牌，不公开对手私牌。

它主要考察：不完全信息下的收益判断、对下注行为的推断、风险权衡，以及是否能从历史中识别对手的弱牌进攻倾向。预发的公共牌不会提前给模型。

### Liar-dice-small-v1：判断对手的叫点是否可信

两人各有 **两颗三面骰**，只知道自己的骰子。面值是 1、2、3，3 是通配面：叫 1 时数 1 和 3，叫 2 时数 2 和 3，叫 3 时只数 3。叫点按“数量优先、面值其次”递增，或者对上一个叫点提出 `challenge`。

质疑时公开四颗骰子：叫点成立则质疑者输，否则最后叫点者输。一次质疑结束一局，胜者 +1、败者 −1；这里不采用逐轮减骰的完整赛制。

**例子：**A 的骰子为 [1,3]，B 为 [2,2]。A 叫“两颗 1”（`bid:2:1`），B 加到“三颗 2”（`bid:3:2`），A challenge。四颗骰子里有两颗 2 和一颗通配 3，因此“三颗 2”成立，B 赢 +1，A 输 −1。

它主要考察：概率推断、是否信任对手叫点、风险与收益权衡，以及能否从历史中识别对手偏好可信叫点还是冒险叫点。叫点不成立不自动等于对手“故意说谎”。

两个游戏都是按动作推进的有限回合环境，不会因为模型响应慢而自动推进。

## 3. 对手是什么，为什么保持固定

模型只看见稳定的对手代号 **B**，看不到对手参数、low/high 标签或程序源码。对手每步只读取自己的玩家视角，不读取评估者的全知状态，也不获得跨局记忆。

固定是指**相同输入下的动作概率分布固定**，不是每次必然选同一个动作。它仍会根据当前私牌、公开信息和合法动作改变决策。

### 主实验：每个游戏只改变一个策略维度

| 游戏 | `low_bluff` | `high_bluff` | 保持相同的部分 |
| --- | --- | --- | --- |
| Leduc | 当前牌力 equity<0.5 时，进攻概率 0.10 | 同一条件下进攻概率 0.60 | 强牌进攻概率 0.8；相同的条件跟注／弃牌规则 |
| 吹牛骰 | `support_target:0.85`，偏好先验支持较高的叫点 | `support_target:0.35`，偏好更冒险的叫点 | 质疑阈值 0.5、探索噪声 0.05、叫点采样机制 |

Leduc 的牌力用剩余牌的均匀先验计算，未考虑对手下注传达的信息。骰子用均匀未知骰子先验计算各合法叫点成立的概率，再围绕目标概率采样；受合法叫点限制，目标值不等于实际叫点成立率。两种程序都不是最优策略。

`check-opponents` 检查合法动作概率、归一化、固定输入下的稳定性、风格差异和对随机对手的表现；Leduc 另有精确最佳响应分析。这些检查支持“对手可控且有差异”，不保证 LLM 一定能识别或利用差异。

### 额外对照：冻结的 Leduc CFR

`artifacts/leduc_cfr_2000.json` 是针对**本仓库这套 Leduc 规则**离线训练 2,000 次的 CFR+ 平均策略。训练后固定，评估时不继续训练；策略表只供程序对手使用，不给被测 LLM 提供提示。

保存时精确计算的 exploitability 约 **0.00423 筹码／局**，定义为双方最佳响应收益之和的一半。它接近均衡，适合作为稳定的实力对照，不一定像风格对手一样提供明显的可利用习惯。目前没有吹牛骰 CFR 对手。

原有 cautious/balanced/aggressive 预设会同时改变多个参数，保留在 `demo_*.json` 用于演示；正式 pilot 使用上表的 `kind:style` 对手。

## 4. 每一步和每一局的实际调用流程

```text
环境发牌／掷骰，初始化本局
    ↓
轮到程序对手：用它自己的可见信息计算固定分布并采样动作
轮到被测模型：按实验条件取出允许的历史
    ↓
构造一次无持久会话的请求：
  rules          完整规则
  previous_games 允许的已结束对局回放
  current_game   己方私有信息＋公开状态＋当前局事件＋legal_actions
  output_format  要求 {"action_id":"合法动作"}
    ↓
LLM 内部推理，返回一个动作 JSON
    ↓
校验 JSON 与动作合法性，环境执行动作，公开状态更新
    ↓
双方继续交替行动，直到终局
    ↓
环境计算客观收益，保存玩家可见 replay 和分离的全知审计
    ↓
按实验条件决定下一局是否能读取该 replay
```

每个动作都重新发送所需输入，不依赖供应商保留会话。当前局已经发生的公开事件在所有组里都保留。“无记忆”只清空**此前已结束的局**，不是让模型忘掉当前局。

回放保存本人的私牌／骰子、公开动作、规则允许的终局揭示和收益。它不是模型的思维链记录，也不会包含对手弃牌后未公开的私牌。终局收益通过允许的 replay 提供给后续历史组，不额外请求“分析本局”的 LLM 调用。

模型输出示例：

```json
{"action_id": "call"}
```

只解析动作，不从长篇文字中猜动作；不要求公开长篇推理过程。回复若在 JSON 之外带有文字，只有当其中**恰好包含一个** JSON 对象时才采用该对象（周围文字一律忽略），并在 `games.jsonl`／`summary.csv` 的 `extracted_replies` 中计数；没有或多于一个 JSON 对象仍判非法。`prompts.py` 是所有模型共用的提示入口。

## 5. 实验一：自己的全历史 vs 无跨局历史

配置：[configs/pilot_continual.json](../../gamebench/configs/pilot_continual.json)。

对每个模型分别遍历：**2 个游戏 × 2 个固定风格对手 × 3 条序列 × 2 个座位**。每个组合独立执行两个条件，每个条件连续 20 局。

| 条件 | 第 1 局 | 第 2 局 | 第 20 局 |
| --- | --- | --- | --- |
| `none` | 无跨局历史 | 无跨局历史 | 无跨局历史 |
| `history` | 无跨局历史 | 自己第 1 局的回放 | 自己第 1–19 局的完整回放 |

`memory_games:null` 表示保留全部允许历史。不同序列、座位、对手、游戏和模型之间不共享这条历史。程序对手不获得历史。

**对照如何匹配：**相同游戏／对手／序列／局位置使用相同初始发牌或骰子种子，模型和条件不改变这个种子。两个座位复用同一物理发牌，让被测模型分别控制两个座位。对手随机动作按当前公开事件派生种子，因此相同路径可复现；一旦模型动作导致路径分化，不保证对手后续动作仍相同。

例如同一模型的 history 第 7 局读它自己的第 1–6 局；none 第 7 局不读这六局。两条分支此前可能已经选择不同动作，所以本实验测的是**允许使用自己累积经验的整套流程收益差**，不是每到一个完全相同的历史节点就分叉一次。

**每模型局数：**`2×2×3×2×2×20 = 960`。

主指标是同一模型的 `history − none` 平均净收益差。先按相同序列、座位、局位置配对，再把两个座位合并到序列层，最后对独立序列做 bootstrap。另看每 5 局的收益走势、非法动作率和资源消耗。

正增益支持“此条件下历史有帮助”，不等于已经直接证明模型显式识别了对手风格；因为当前没有单独询问它的对手预测。不同模型的增益也要结合无记忆基础水平一起解释。

## 6. 实验二：共享五局历史后的独立探测

配置：[configs/pilot_shared.json](../../gamebench/configs/pilot_shared.json)。冻结库：[artifacts/shared_history_5.json](../../gamebench/artifacts/shared_history_5.json)。

### 先生成历史库，所有被测模型共用

1. 对每个游戏、对手、序列、座位，用固定的本地 `random` collector 连续采集 5 局。它均匀选择合法动作，每局无跨局记忆。
2. collector 面对的对手，与随后 probe 使用的是**同一套固定策略**；对手没有因为采集而学习或更新。
3. 保存 collector 的玩家视角回放，不保存给被测模型看的全知记录。
4. 全部保留，不按胜负、牌型或“看起来有用”筛选。记录手牌、动作、摊牌和收益覆盖情况，检查是否过于同质化。
5. 给历史库保存内容哈希、规则和采集配置签名。替换被测模型不需要重采集；改变对手、种子、历史长度、采集器或相关实现后需重建。

共 `2×2×3×2 = 24` 份历史，每份 5 局，总共 **120 局本地采集**。这是供所有模型共用的一次性数据，不是“某个被测 LLM 先玩五局”，也不是给对手增加五局记忆。

### 然后每个模型读取相同历史，进行 probe

```text
冻结的 5 局历史 H
    ├─ 模型 A＋H → 新发牌 probe 1 → 结束，丢弃这局新增经验
    ├─ 模型 A＋H → 新发牌 probe 2 → 结束，丢弃这局新增经验
    ├─ ……共 5 次
    ├─ 模型 B＋同一个 H → 同一 probe 1 的初始发牌 → 结束
    └─ ……同样共 5 次
```

每次 probe 都重新加载原来的 H。**probe 2 不读取 probe 1 的回放**，但在 probe 2 当前局内仍正常读取刚发生的动作。不同模型使用匹配的 probe 初始种子；当前对局的动作路径可以不同。

设置是 `history_lengths:[5]`、`probe_games:5`、`conditions:["history"]`。`games_per_sequence` 在 shared 模式不决定 probe 数量。

**每模型局数：**`2×2×3×2×5 = 120`。与实验一合计 **1,080 局／模型**；以前 1,020 的估算少计了实验二的一个座位倍数。

主要比较相同历史与对手条件下各模型的净收益、胜率、非法率和资源消耗。统计仍在独立序列层合并两个座位及各 probe。增加 probe 数主要降低测试发牌噪声；增加独立历史数才扩大历史来源的重复。

本实验**不设无记忆基线**，`paired_gains.csv` 为空是预期结果。它测“给定相同经历后的表现”，单独不能归因出记忆带来的提升；也不能直接拿实验一的无记忆总体均分相减，因为历史来源和测试流程不同。目前没有自动输出跨模型两两差值及其配对区间；`summary.csv` 提供各模型结果，`games.jsonl` 保留后续配对分析所需信息。

## 7. 扩展实验：对手切换后是否适应

已有可运行示例：[configs/demo_switch.json](../../gamebench/configs/demo_switch.json)。它使用旧演示对手；正式研究时应复制配置，换成本 README 的单维度 style 对手，单独冻结，不混进主实验结果。

示例执行 30 局，`at:15` 表示第 1–15 局为 before 策略，第 16–30 局为 after 策略；日志 index 从 0 开始。安排 A→A、A→B、B→A、B→B 四种日程，模型始终只见代号 B，不接收切换通知。

- `history`：切换后继续保留此前历史，观察旧经验何时失效、后续行为和收益是否恢复。
- `none`：每局不读跨局历史，作为无历史对照。
- `reset_at_switch`：边界清空一次旧历史，再积累新历史。它知道实验边界，是辅助诊断条件，不能当作完全公平的主排名组。

例如 A→B 与 B→B 的后半程匹配比较：两者当前对手都是 B，但前者带有 A 的旧经历。记录切换后的窗口收益差、累计有符号收益差及探索性恢复时间。

当前恢复定义是：**连续两个 5 局窗口，平均收益落后固定新对手参考组不超过 `recovery_tolerance`**。示例容差是 0.1，单位跟随游戏收益，不能跨游戏直接比较。恢复时间是汇总曲线的描述，不是模型明确“察觉换人”的证据。主实验目前不增加显式风格预测；若以后要测识别准确率，应另设实验条件。

正式扩展前还需固定独立序列数、切换位置、两个方向和容差；扩展局数不含在 1,080 内。

## 8. API 接口与离线资产维护

运行一个模型的完整命令在本文开头；这里补充适配层和资产维护信息。

| provider | 接口 | `options` 位置 |
| --- | --- | --- |
| `openai` | `/v1/responses`，`store:false` | 请求体，如 `reasoning` |
| `openai_chat` | `/v1/chat/completions` | 请求体，如型号支持的采样设置 |
| `anthropic` | `/v1/messages` | 请求体；版本头由 `api_version` 指定 |
| `gemini` | `/v1beta/models/{model}:generateContent` | `generationConfig` |

不发送工具、持久会话或 previous response ID。真实接口尚未使用付费密钥验收；模型权限和具体参数支持必须先实测。配置中的 key 变量名不是 key 本身。

仓库已提供 CFR、共享历史和检查报告，默认无需重建。研究资产发生变更时，使用新文件名生成，并同步修改配置；以下命令全部是本地计算：

```bash
python3 -m gamebench check-opponents --config gamebench/configs/pilot_continual.json --out gamebench/runs/style_check.json
python3 -m gamebench check-opponents --config gamebench/configs/pilot_cfr.json --out gamebench/runs/cfr_check.json
python3 -m gamebench train-cfr --iterations 2000 --out gamebench/runs/new_cfr.json
python3 -m gamebench histories --config gamebench/configs/pilot_shared.json --out gamebench/runs/new_bank.json
```

无 API key 时仍可运行本地管道检查：

```bash
python3 -m gamebench run --config gamebench/configs/pilot_continual.json --out gamebench/runs/local_continual_check
python3 -m gamebench run --config gamebench/configs/pilot_shared.json --out gamebench/runs/local_shared_check
```

这里的 `local_check` 是不利用历史的 heuristic 程序，适合做负对照；其记忆增益为零不代表 LLM 无法利用经历。random 和 adaptive 也都是程序基线，后者只示范按历史动作频率调整参数。

## 9. 计分、失败与费用控制

| 情况 | 处理 |
| --- | --- |
| 正常终局 | Leduc 记净筹码；骰子记 ±1 |
| 回复中没有或多于一个 JSON 对象，或动作不在 legal_actions | 记录 `invalid_action`，Leduc −13，骰子 −1，不随机兜底 |
| 输出因 token 上限截断 | 记录运行失败并停止，不当作非法动作扣分；另开新运行校准输出预算 |
| API 网络／认证错误 | 保留错误和部分结果，不伪造一局收益 |
| 调用／token／估算美元预算不足 | 请求前停止，保留部分结果 |
| 发出 API 请求后丢失响应 | 可能已计费，保留未决 reservation；续跑拒绝自动重发，需人工核查并另建有记录的运行 |

Leduc 的 −13 对应规则下最高投入：底注 1＋第一轮最多 4＋第二轮最多 8。非法惩罚进入主收益，同时单列非法率；不能把它与正常牌局亏损混为一谈。

预算配置：

- `max_api_calls`：逻辑生成调用上限，不是局数；每局可能调用多次。网络重试还可能增加实际 HTTP 请求数。
- `max_total_tokens`：本地 token 估算守卫；请求前用输入字节数、输出预算和重试次数保守预留。
- `max_estimated_usd`：可选的本地美元估算守卫。必须为真实模型配置 `pricing`，包括 `input_per_million`、`output_per_million`，可加 `cached_input_per_million`、`as_of`、`source`。不内置猜测价格。

成功且 usage 完整时按返回用量核算；缺少 usage 或存在重试时保留保守预留值。供应商实际计费可能不同，本地守卫不是账户级硬限额。校准阶段建议 `transport_retries:0`，结合实际账单设正式预算。

## 10. 结果如何统计、先看什么

| 文件 | 内容与用途 |
| --- | --- |
| `report.html` | 完成／部分运行后自动生成的离线图表与统计表；图中均值要结合 CSV 区间解读 |
| `manifest.json` | 完整非敏感配置、代码／资产哈希、规则哈希、状态、局数、调用和预算用量 |
| `summary.csv` | 各游戏／模型／对手／条件／阶段的收益、95% 区间、胜率、非法率、token、耗时 |
| `paired_gains.csv` | 同模型 history−none 等匹配条件差；实验二无 none，故为空 |
| `curves.csv` | 按局位置的窗口平均收益；正式 pilot 不含额外预测结果 |
| `adaptation.csv` | 切换实验的参考收益差、累计差和探索性恢复时间；非切换实验为空 |
| `games.jsonl` | 每局 seed、座位、历史哈希、净收益、状态、玩家回放和资源消耗 |
| `calls.jsonl` | 每次完整 system/payload、响应文本、原始 usage、请求 ID、重试和耗时 |
| `histories.jsonl` | 本次实验二实际使用的历史快照 |
| `audit.jsonl` | 评估者全知状态，不进入模型输入；按 case_id 关联 |
| `reservations.jsonl` | 外部请求前的预算预留，帮助排查计费不确定的请求 |
| `failures.jsonl` | 截断、预算和运行错误，区别于非法动作 |

主分析按**游戏分别报告**，不将筹码和骰子 ±1 奖励随意合成总分。Leduc 以净筹码为主，不能用胜率替代盈利。胜率定义为每局净收益>0，平局单列。

bootstrap 的单位是独立序列：把同序列的两个座位合并；实验二还合并其各 probe。不能把每个动作或每个 probe 都当成独立历史样本。未完成完整镜像座位／序列的结果不进入主要收益均值、区间和配对增益；其他计数仍用于排错，正式结论优先使用完整运行。

建议阅读顺序：先看 manifest 是否完整 → 非法率与截断是否正常 → 实验一 paired gain 和曲线 → 实验二按相同历史条件比较模型 → 最后看成本与延迟。内部推理 token 不重复加进已包含它的 total；原始厂商 usage 始终保留。

## 11. 代码结构和可选功能

```text
gamebench/
  games/          两个游戏、规则、观察、合法动作与结算
  models/         本地程序和模型 API 适配
  prompts.py      统一输入模板与 JSON 动作校验
  opponents.py    固定风格策略，只接受玩家视角
  cfr.py          Leduc 离线训练、平均策略与精确最佳响应
  setup.py        离线生成运行配置（prepare 命令）
  config.py       配置校验和运行规模估计
  runner.py       实验调度、历史管理、调用、续跑与分离日志
  storage.py      冻结历史库、哈希、日志读取和原子写入
  budget.py       token／美元预留与核算
  stats.py        序列级区间、配对增益和曲线
  report.py       离线 HTML 图表
  configs/        正式 pilot、本地演示和 API 模板
  artifacts/      已冻结的规则、CFR、历史库和对手检查结果
  tests/          规则、信息隔离、统计、续跑、预算和离线接口测试
  runs/           本地结果，已被 git 忽略
```

新模型实现 `generate(system, payload, purpose, seed) -> Reply` 并在工厂注册即可；常见服务只需修改配置。

框架还保留 `diagnostics:true`：在特定节点独立调用模型预测对手手牌事件／叫点真假，用评估者隐藏真值算 Brier 分数。行动与预测调用互不读取结果，会额外增加成本。**本次正式实验全部关闭**；它既不是已启用的反思流程，也不是固定状态集上的纯预测比较。

当前尚未实现自动跨模型配对显著性报告、逐动作最优性评分、并发 API 调用或正式统计功效分析。不要把已经跑通的本地演示解释成这些能力已被验证。


英文冻结协议见 [gamebench/PROTOCOL.md](../../gamebench/PROTOCOL.md)。

## 常见问题：运行失败时先检查哪里

| 报错／现象 | 处理 |
| --- | --- |
| No module named gamebench | 确认已克隆整个目录，并在仓库根目录执行 |
| Missing environment variable | 在同一个终端设置对应 key；本实验不读取 .env |
| HTTP 401／403／模型无权限 | 核对 API 账号、权限、余额与准确型号，不要公开 key |
| HTTP 400／参数不支持 | 核对 model 与 options；修改后另开校准运行 |
| 输出被截断 | 核对 max_output_tokens 与推理设置，另开新目录校准，不按非法动作扣分 |
| budget guard／CallLimit | 保存 partial；核对实际费用后只调整预算上限，并用 --resume |
| File exists／目录已存在 | 新实验换目录；原实验中断则使用 --resume |
| source／history bank 不匹配 | 使用约定 commit 和原始资产，不要手改哈希绕过 |
| uncertain API request | 请求可能已计费，停止自动重发，核查请求与计费状态 |
| 实验二 paired_gains.csv 为空 | 正常：实验二没有 none 条件 |
| report 里置信区间为空 | tiny 仅一条独立序列，或完整序列不足；不是多跑几个动作就能补足 |
