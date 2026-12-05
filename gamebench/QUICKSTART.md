# V2 快速检查

真实模型的完整运行流程见[根README](../README.md)，参数与机制见[DESIGN_V2](../docs/DESIGN_V2.md)。以下全部使用程序基线，不调用API。

```bash
python3 -m unittest discover -s gamebench/tests -q

# 三种本地模型标签仅用于验收，不代表LLM实验
python3 -m gamebench run --config gamebench/configs/v2/local_continual_fixture.json --out gamebench/runs/v2_fixture_continual

python3 -m gamebench histories-from-runs \
  --config gamebench/configs/v2/local_shared_fixture.json \
  --sources gamebench/configs/v2/local_history_sources.json \
  --out gamebench/runs/v2_fixture_bank.json --allow-local-fixtures

python3 -m gamebench run --config gamebench/configs/v2/local_shared_fixture.json --out gamebench/runs/v2_fixture_shared
python3 -m gamebench run --config gamebench/configs/v2/local_switch_fixture.json --out gamebench/runs/v2_fixture_switch
```

输出目录／库路径须为新路径，已有同配置运行中断时用--resume。完整程序验收三个模型共：实验一2,880新局、实验二360新局、实验三1,440新局＋4,320复用记录。仅为管道验收，不是模型能力结论。

真实模型必须使用API配置和真实轨迹库，不可用这个source_kind=local_fixture库代替。V1已冻结程序历史仍在artifacts下，不用于V2 shared。

新模型配置生成：

```bash
python3 -m gamebench prepare --provider openai --model ACTUAL_MODEL_ID --name candidate --out gamebench/run_configs/candidate_v2
```

生成器只写配置，不联网、不调用API，也不会伪造来源。自定义模型名称／结果目录需同步修改history-source-plan和reuse_from。正式shared要等预定来源齐备；switch只依赖相同模型自己的实验一结果。
