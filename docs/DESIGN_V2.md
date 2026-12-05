# 实验设计与参数 V2

## 目标与边界

- continual：同模型使用自己累积的经历，与无跨局历史相比的收益变化。
- shared：给定相同轨迹和相同测试发牌，比较模型的条件表现及不同轨迹的影响。
- switch：对手策略切换后，旧经验的帮助／干扰，以及与持续面对新对手的匹配参考之间的差异。

模型权重冻结；不加入理由、显式反思、摘要、检索、额外预测调用或外部策略工具。不是完全排除先验知识的纯推理测量；各模型的基础水平和可提升空间不同。V2不改变游戏规则或对手机制，也不排除概率为0的骰子叫点。

## 游戏与合法信息

### Leduc-small-v1

牌堆J,J,Q,Q,K,K，不放回抽取双方各一张私牌及一张预发公共牌。双方底注1。两轮下注，各轮seat 0先行动；第一轮结束才公开公共牌。增量依次为2、4，每轮最多两次进攻（一次bet及最多一次raise）。

- check：不欠下注时过牌。
- bet：本轮首次下注，支付本轮增量。
- call：补齐与对手的本轮下注差额。
- raise：补齐差额，再提高一个增量。例如对手bet 2，raise需付4。
- fold：面对下注时放弃本局，已付筹码不退。

两次check或下注被跟齐结束本轮。fold立即结束整局。未弃牌则摊牌：与公共牌成对子优先，否则K>Q>J；同手牌平分底池。收益为分得底池减本局投入。最高投入1+4+8=13。弃牌不公开对手私牌；每局独立重置筹码，无破产退出。

例：A私牌Q、B私牌K；第一轮A bet 2、B raise（付4）、A call（再付2），双方含底注各投入5。公共牌Q；第二轮A bet 4、B call 4，最终各投入9、底池18，A对子获胜，收益+9，B为−9。

### Liar-dice-small-v1

双方各两颗独立公平三面骰，面值1、2、3，3为通配。叫1数1/3，叫2数2/3，叫3只数3。`bid:q:f`声称四颗骰子中至少q颗符合f（q=1..4，f=1..3）。seat 0先行动。

开局任意叫点；之后提高数量，或相同数量提高面值，或challenge。质疑后公开全部骰子，叫点成立则质疑者输，否则最后叫点者输。胜+1、败−1，一次challenge结束一局，不减骰。最高“四颗3”后只能challenge。

例：A[1,3]叫“两颗1”，B[2,2]叫“三颗2”，A质疑；两颗2和一颗通配3使叫点成立，B赢。

### 模型输入与记录

当前行动输入为规则、己方信息、公共状态与事件、合法动作，以及允许的previous_games。回放含终局view／收益和steps：每步before、actor、action、after。状态快照不重复包含events数组，行动顺序已由steps表示；终局view保留完整公开事件。

每步快照仅含该玩家当时合法可见信息。对手私牌／骰子不提前揭示；公共牌不提前出现；没有原始模型回答、理由、推理摘要或评估者审计。对手动作也仅记录公开动作及其可见后果。非法动作结束记录保留状态与声明惩罚，不编造未执行动作。

格式规则沿用PR #1：纯JSON／代码块可读；额外文字里有且只有一个JSON对象时提取，仍检查action_id是否合法；extracted_replies记录非严格接受次数。非法动作Leduc−13、骰子−1；截断与网络错误另记，不伪造得分。

## 固定对手参数

| 游戏 | low | high | 共用规则 |
| --- | --- | --- | --- |
| Leduc | 弱牌进攻0.10 | 弱牌进攻0.60 | 非弱牌进攻0.80；弱牌为当前equity<0.5 |
| 骰子 | support_target=0.85 | support_target=0.35 | 距离尺度0.22、质疑阈值0.5、陡度10、噪声0.05 |

Leduc equity=对剩余牌均匀私牌先验的当前胜率+0.5×平局率，不考虑未来公共牌或下注推断。第一轮J/Q/K分别0.1/0.5/0.9。允许进攻时用上述概率r选择bet/raise；面对下注且不raise时，以c=clip(equity,0.05,0.95)跟注。最终raise/call/fold为r、(1−r)c、(1−r)(1−c)。达到加注上限时r=0，无额外均匀噪声。没有下注则bet概率r，其余check。

骰子枚举对方两颗骰子的9种均匀结果，计算每个叫点成立概率p。叫点权重exp(−|p−target|/0.22)，在更高合法叫点间归一化。原始质疑概率为1/[1+exp(10(p_last−0.5))]，其余概率分给叫点，再混入5%的全部合法动作均匀分布。没有更高叫点时强制challenge。目标不是实际诈唬率，也不考虑对手未来质疑概率；成立概率0的叫点仍可能被采样。

旧cautious/balanced/aggressive保留为V1演示；正式V2不使用。CFR策略与其检查资产保持不变，作为可选Leduc对照，不包含在1,560局中。

## 实验一与共同种子

每模型2游戏×2对手×3序列×2座位×2条件×20局=960局。每个组合history/none从空历史分别开始；history每局追加完整回放，无显式摘要；none只排除已结束局。

V2 chance种子由root seed、版本、domain、game、batch、index派生。play域下batch为序列号；不包含模型、条件、对手或座位。这样对手风格、模型和条件在对应位置有匹配物理发牌；控制的座位轮换，历史各自积累。三条序列使用不同batch。

程序对手的动作随机化按game_seed、opponent、对手座位和公开事件派生，相同路径可复现，路径分化后不保证相同行动。LLM的harness seed仅记录，不声称供应商输出可复现。

## 实验二：来源×历史×共同测试集

每个游戏、目标对手和座位预先固定三份历史：Claude的sequence 0、GPT的sequence 1、Gemini的sequence 2，各取history条件index 0..4。不同来源与不同发牌序列同时控制；不使用每个被测模型各自的三份历史。所有模型读同一H1/H2/H3集合。

来源计划必须在模型结果分析前固定。当前是每种来源一份的平衡pilot，来源模型与发牌序列并非独立交叉因素，不能仅凭三份历史估计来源效应。自生成历史可能更熟悉的偏差也未完全消除；比较对象是相同混合来源历史池下的条件表现。

probe域的batch统一为0，index为0..4；测试种子不随history编号、模型、对手风格改变。三个H都测试同样S1..S5；两座位对应同样物理发牌。每次probe独立加载原H，不读之前probe。

2游戏×2对手×3历史×2座位×5probe=120局／模型。历史库24份、120个来源局，不新增付费采集。随机种子不同仍可能生成相同牌面；不通过事后去重或挑赢局改变分布。库内报告distinct_trajectories、distinct_initial_draw_sequences及每份历史的policy_difference_nodes、showdown_confirmable_difference_nodes；覆盖不足只报告，不悄悄更换来源。

histories-from-runs只接受同引擎V2、规则一致、对手与seed一致的完整continual结果，重放事件并比对合法player_replay，检查来源模型、序列、座位和前五局。不同标签不能冒充不同底层模型。raw calls中的理由不会导入。所有来源不足、损坏或不匹配时在新API请求前失败。

本地程序验收需显式--allow-local-fixtures，生成source_kind=local_fixture；API模型禁止使用此库。正式source_kind=llm库需要实际三种来源结果，本仓库不伪造该资产。

“轨迹＋理由”只作为后续备选，不在当前条件内。

## 实验三：20局、切换于第11局

四种日程low→low、low→high、high→low、high→high；模型只见稳定代号B，没有切换通知。主条件history/none，不加入reset_at_switch。

reuse_from指向相同模型的完整实验一。静态日程20局全部引用；切换日程只引用前10局，其history前缀被逐局恢复，然后实际执行第11–20局。模型版本、厂商options、输出预算等模型配置必须精确匹配；root seed、游戏、对手、记忆设置和规则／引擎也要相同。

每模型4日程×2游戏×3序列×2座位×2条件×20=1,920条逻辑记录；其中1,440条复用，只新增480局。所有必需复用单元先校验，history_hash不匹配时停止，不补跑付费前缀。每个复用行保留source case/run hash与source_resources，当前generation_calls/token/latency为0，无新增calls记录。复用来源文件必须保存且不可改动，续跑也核对来源哈希。

主指标为后10局整体及前5／后5局平均收益、相对相同局位置的固定新对手组配对差，以及history−none。当前V2不报告恢复时间或明确察觉切换的结论。固定新对手history组已积累相应新对手经验，是熟悉该对手的参考，并非每局无经验的绝对最优基线。

## 统计与重复的解释

- 实验一按独立序列聚合镜像座位后bootstrap，history−none逐case配对。
- 实验二对选定历史批次及共同probe两个维度做探索性bootstrap，座位保持配对。共享测试集不是三份独立测试集；各模型按相同history_hash、game_seed、initial_state_id和test_id配对。跨模型结果可通过compare聚合独立输出目录，拒绝混合引擎／数据集版本。
- 三份历史来自指定模型，不是随机抽取整个模型总体；区间不支持泛化到任意来源模型。三历史／五probe均太少，当前不声称充分统计功效。
- 切换指标按相同sequence/seat/index与固定新对手组配对；first5/last5/post_all分别报告。复用记录不当作新增独立重复，不对两个窗口推断精细适应速度。
- 主指标按游戏分别报告：Leduc净筹码，骰子±1收益，不合成未经定义的总分。非法率、非严格JSON接受次数和资源消耗单列。
- case_inventory只做评估分析：同一对手状态下两策略动作概率TV>1e−12计差异节点。它不是模型识别准确率，也不是严格的信息量；未摊牌状态的私牌标签不能提前提供给模型。
- 部分运行的不完整配对块不进入主要区间；图表仍保留排错计数，正式比较使用complete运行。

## 全部配置字段

未提供design_version时为V1。V2正式参数如下；其他模式的无效字段即使在JSON中存在，也不改变当前模式。

| 字段 | V2含义／默认配置 |
| --- | --- |
| design_version | v2；与旧版种子、回放和数据集分开 |
| mode | continual/shared/switch |
| games | leduc、liars_dice |
| models | 标签到模型spec的映射；每个配置可只运行一个模型 |
| opponents | low_bluff/high_bluff的kind:style参数 |
| seed | 42；不随模型变化 |
| sequences | 3；shared中是三份历史批次 |
| conditions | continual/switch为none/history；shared仅history |
| games_per_sequence | continual/switch 20；shared的probe数量不由此字段决定 |
| memory_games | null；V2不允许静默滚动截断 |
| diagnostics | false；V2禁止额外预测条件 |
| history_lengths | shared必须[5] |
| probe_games | shared每份历史5次 |
| history_bank | shared必须指向已导入的trajectory-bank-v2 |
| collector | 仅V1程序采集时使用；V2不用它替代真实轨迹 |
| schedules | switch四种before/after/at组合；当前at=10 |
| reuse_from | switch每个模型标签对应其完整Experiment-1结果目录 |
| bootstrap_samples | 1,000；只影响离线统计 |
| curve_window | 5；只是展示窗口，不是记忆更新频率 |
| recovery_tolerance | V1兼容字段；V2不作恢复时间结论 |
| max_api_calls | 当前正式配置10,000逻辑请求；不是对局数 |
| max_total_tokens | 当前正式配置10,000,000本地估算预算 |
| max_estimated_usd | 可选，设置时需pricing；tiny为5，正式不自动继承 |

模型spec：provider、model、options、max_output_tokens、timeout_s、transport_retries、base_url、api_key_env、api_version、pricing。provider支持openai Responses、openai_chat兼容接口、anthropic Messages、gemini GenerateContent，以及仅用于本地检查的local。API key环境变量默认依次为OPENAI_API_KEY、OPENAI_API_KEY、ANTHROPIC_API_KEY、GEMINI_API_KEY。base_url仅允许远程HTTPS或本机HTTP；api_version是Anthropic版本头。

候选模型输出预算与推理参数继承自2026-12-03配置，默认超时300秒、自动重试0；实际权限与费率需校准。pricing包含input_per_million、output_per_million，可选cached_input_per_million、as_of、source。缓存费率缺失按普通输入估算。token／美元守卫以输入字节数、输出预算与重试次数保守预留，不是供应商账单硬上限；缺少usage／重试有不确定费用时保留预留值。

来源计划schema为history-source-plan-v2，histories每项只有id/run/model/sequence。sequence使用0起编号、每份不同，model标签与底层provider/model均须不同。输出库含source_plan、source_plan_sha256、每个case的来源哈希、coverage与独立的内容sha256。不要在观察LLM成绩后调整计划。

## 结构

protocol.py负责版本化种子、初始状态ID和可见轨迹；datasets.py负责来源导入与严格复用校验；runner.py调度并记录新局／复用；crossed.py负责交叉配对统计与切换窗口；coverage.py离线检查实际轨迹覆盖；models/和prompts.py保持统一动作接口；games/和opponents.py的规则与策略未变。
