# Gamebench 实验模块

**完整运行说明与实验设计已集中到 [仓库根 README](../README.md)**，包括一个模型从 key 设置、小测试、正式实验、续跑到结果导出的全部步骤，以及所有实验参数。

其他入口：

- [快速运行指南](QUICKSTART.md)
- [Claude／GPT／Gemini 三模型配置](run_configs/three_models_20261203/README.md)
- [英文冻结协议](PROTOCOL.md)

所有命令从仓库根目录执行。当前模块只需 Python 3.11+ 标准库，macOS/Linux 或 Windows WSL；不需要部署原平台。

```bash
python3 -m gamebench --help
python3 -m unittest discover -s gamebench/tests -q
```
