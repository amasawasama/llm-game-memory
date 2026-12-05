# V2 候选模型配置

每个claude/gpt/gemini目录包含tiny、smoke、continual、shared、switch。费用与步骤见[根README](../../../README.md)，完整协议见[DESIGN_V2](../../../docs/DESIGN_V2.md)。

模型ID和费用参数继承自2026-12-03的已核对配置；尚需实际账户权限、输出预算和费用校准。不同厂商medium与输出上限不等价，当前不是已冻结的公平算力比较。

- tiny：8局，history-only，单模型技术检查。
- smoke：16局，none/history。
- continual：960新局；默认输出gamebench/runs/{模型标签}_continual_v2。
- shared：120新局；读取gamebench/runs/v2_shared_trajectories.json，三模型共用同一数据集。
- switch：480新局，引用1,440已有记录；完整20局、第11局切换，固定对照来自continual。

共享库来源在gamebench/configs/v2/history_sources.json预先指定：H1=Claude sequence0、H2=GPT sequence1、H3=Gemini sequence2，分别取各游戏／对手／座位的history前五局。来源不全时不运行shared，不回退到随机程序历史。轨迹重复只报告，不按收益换样本。

V1目录three_models_20261203与artifacts/shared_history_5.json保留作旧设计复现，不与V2混用。相同模型各阶段的model、options、输出预算等保持一致；switch的reuse_from和source plan中的run路径与实际结果目录必须一致。
