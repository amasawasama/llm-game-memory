# 实验快速开始

**已准备好的三模型小测试：**见 [Claude／GPT／Gemini 每模型 8 局](run_configs/three_models_20261203/README.md)，可直接设置 key 后运行，无需自己生成配置。

实验可直接在本地运行并导出结果，**不需要额外实现 agent 或训练对手**。完整实验解释见 [README.md](README.md)。

## 这次在测什么

实验包含两种带隐藏信息和诈唬的 LLM 双人游戏：简化扑克与吹牛骰。对手是已经写好的固定程序，不是另一个付费 LLM。

- **实验一，960 局／模型：**同一个模型读自己之前全部对局历史，与每局不读历史的表现相比。
- **实验二，120 局／模型：**不同模型读仓库里同样的五局历史，再独立测试；不把新测试结果加入下一次测试。

两项共 **1,080 局／模型**。局数不是 API 请求数，一局可能请求多次。CFR 额外对照本次不必运行。程序不会在小测试结束后自动启动完整实验。

## 运行前提与配置冻结

**实验配置：**代码 commit、准确模型 ID、provider、模型支持的推理设置、输出预算和费用上限。校准后固定这些设置，并保存生成的运行配置。

**环境要求：**Python 3.11+、具有对应模型访问权限的 API key、网络连接和账户额度。已有完整配置时，无需重新选择模型或修改游戏参数。

API key 只用于身份验证；它不决定模型 ID 或实验设置。因此未经配置时不是仅换 key 就能运行。已有冻结配置后，通常只需设置 key 和执行下列命令。

当前支持 macOS/Linux（断点续跑使用 POSIX 文件锁）；Windows 请使用 WSL，在 WSL 内执行命令。普通网页聊天账号不等于已开通 API 调用权限。API key 不应出现在群聊或 Git 提交中。

## 1. 获取代码和离线检查

```bash
# 克隆仓库后，从仓库根目录执行；不要 cd 到 gamebench 子目录
python3 --version
python3 -m gamebench --help
python3 -m unittest discover -s gamebench/tests -q
```

需要 Python 3.11 或更新版本。这个实验模块只使用 Python 标准库，**不必安装主平台的依赖，也不必运行 pip install .**。实验需使用固定的同一 commit；运行期间不要更新代码，否则续跑会拒绝源代码变化。

仓库必须包含整个 `gamebench/`，特别是 `artifacts/shared_history_5.json`；这是实验二各模型共用的冻结历史。不要自行重采样或按输赢筛选历史。

## 2. 准备配置：已有完整配置可跳过

以下命令只创建文件，不需要 key、不调用 API。把占位模型名换成账户实际可用的准确 ID：

```bash
python3 -m gamebench prepare \
  --provider openai \
  --model YOUR_ACTUAL_MODEL_ID \
  --name candidate \
  --out gamebench/run_configs/candidate
```

`YOUR_...` 占位符会被拒绝，必须填写真实 ID。生成的目录必须是新目录。provider 可选 `openai`、`openai_chat`、`anthropic`、`gemini`。

如果已确认 OpenAI 模型支持指定推理设置，可加 `--reasoning-effort medium`。默认不强行设置 effort，避免把某个型号不支持的字段发给它。其他厂商按完整 README 中的 `options` 配置；不要直接照搬 OpenAI 字段。

会生成：

| 配置 | 用途 | 数量／保护设置 |
| --- | --- | --- |
| `smoke.json` | 检查两种游戏、合法输出和最短历史是否正常 | 16 局；最多 100 次逻辑调用、1,000,000 估算 token |
| `continual.json` | 正式实验一 | 960 局；最多 10,000 次逻辑调用、10,000,000 估算 token |
| `shared.json` | 正式实验二，指向仓库共享历史库 | 120 局；同上 |
| `RUN.md` | 该套配置的简短说明 | 不含 key |

默认输出预算 8,192 token／调用，网络自动重试为 0。这是待校准起点，不是所有模型通用的最优参数。token 保护值不是美元额度承诺；正式运行前需检查 pricing、账户费用和预算，必要时增加 `max_estimated_usd`。不要把这些保护上限当成预计一定会消耗的量。

生成器不会测试模型是否真实存在、是否有权限、是否支持某字段；这些要靠下面的小规模付费试跑验证。16 局试跑只覆盖较短历史，校准还应关注正式实验后期最长历史的输入长度与成本。

## 3. 设置 API key

推荐在 Bash/Zsh 中通过隐藏输入读取（不会把 key 写进命令历史）：

```bash
printf 'API key: '
read -r -s GAMEBENCH_API_KEY
printf '\n'
export OPENAI_API_KEY="$GAMEBENCH_API_KEY"
unset GAMEBENCH_API_KEY
```

其他 provider 将最后的环境变量名改为 `ANTHROPIC_API_KEY` 或 `GEMINI_API_KEY`；`openai_chat` 默认也读取 `OPENAI_API_KEY`。兼容服务的地址与密钥变量可在配置里指定 `base_url` 和 `api_key_env`。

程序不自动读取 `.env`。不要把 key 填进 JSON，不要截图或回传包含 key 的终端内容。

## 4. 先预览，再进行小规模付费试跑

以下示例使用配置目录 `gamebench/run_configs/candidate`；其他配置目录需替换相应路径。

```bash
# 离线：只检查配置并打印规模，不调用 API
python3 -m gamebench run \
  --config gamebench/run_configs/candidate/smoke.json \
  --out gamebench/runs/candidate_smoke --dry-run

# 付费：去掉 --dry-run 才真正调用模型
python3 -m gamebench run \
  --config gamebench/run_configs/candidate/smoke.json \
  --out gamebench/runs/candidate_smoke
```

运行结束后检查：

- `manifest.json` 的 `status` 是否为 `complete`，`completed_games` 是否为 16。
- 打开 `report.html`，查看非法动作率和用量；不要把技术测试的胜负当作研究结论。
- `failures.jsonl` 是否有截断或运行错误；查看供应商实际用量／账单，确认预算设置合理。

正式运行前先检查小测试结果。若需要修改模型 ID、推理设置或输出预算，应同步修改两份正式配置，并另开小测试目录校准；不要直接把不同设置的结果混在一起。

## 5. 设置确认后，运行两项正式实验

```bash
python3 -m gamebench run \
  --config gamebench/run_configs/candidate/continual.json \
  --out gamebench/runs/candidate_continual

python3 -m gamebench run \
  --config gamebench/run_configs/candidate/shared.json \
  --out gamebench/runs/candidate_shared
```

每次新运行使用新输出目录；实验一与实验二不会互相读取对方的结果。不要为实验二重新生成历史，不要改对手、座位或历史条件。计时与完成提示会写入结果；实际耗时取决于供应商速度，没有固定完成时长承诺。

两个实验结束时，manifest 应分别显示 `complete` 和 **960／120** 局；若显示 partial，不能直接把它当作完整实验结果。

### 中断怎么办

代码、配置和资产不变时，原命令加 `--resume`，仍使用原输出目录：

```bash
python3 -m gamebench run \
  --config gamebench/run_configs/candidate/continual.json \
  --out gamebench/runs/candidate_continual --resume
```

成功请求与完成对局会复用。只有预算上限可以调整；改变模型、参数或代码应另开运行，不要删除旧日志来“修复”。如果提示有不确定 API 请求，可能已经计费，程序不会自动重发；保留报错和结果，用于核查请求与计费状态。

## 6. 结果导出

完整结果包含**两个实验的全部输出目录**，支持配置、历史一致性和配对统计检查。截图或 report 无法替代原始结果。结果默认被 Git 忽略，可打包导出：

```bash
tar -czf gamebench/runs/candidate_results.tar.gz \
  gamebench/runs/candidate_continual \
  gamebench/runs/candidate_shared
```

同时提供：使用的 git commit（`git rev-parse HEAD`）、是否完整结束、API 小测试发现的问题、供应商实际账单或用量汇总。结果中保存完整游戏提示和响应，但不主动保存 key；发送前检查是否有自行粘贴的敏感信息。结果包不得包含 key 或完整环境变量列表。

实验二的 `paired_gains.csv` 为空是预期情况，因为没有无记忆组。它不是实验运行失败。

## 常见报错

| 情况 | 怎么办 |
| --- | --- |
| `No module named gamebench` | 回到仓库根目录；确认已克隆整个 gamebench 文件夹 |
| 缺少 key 环境变量 | 在执行 Python 的同一个终端设置 key；程序不加载 .env |
| 模型不存在／无权限、401／403 | 检查账号、准确 model ID 和 API 权限，勿公开 key |
| 请求字段不支持／400 | 核对该型号参数；修改配置并重新校准 |
| 输出截断 | 调整输出预算，在新目录试跑；不记作模型非法动作 |
| budget guard 达上限 | 保存 partial 结果；核对费用后可仅调整预算上限并续跑 |
| 目录已存在 | 新实验换目录；同一实验中断恢复用 --resume |
| history bank 不匹配 | 使用固定 commit 和原始资产，不自行重建替换 |
| 源码哈希改变，不能续跑 | 恢复原 commit／资产，或另开有记录的实验；不要手改 manifest |
| 不确定请求、响应丢失 | 停止自动重发，保留日志并核查请求与计费状态 |
