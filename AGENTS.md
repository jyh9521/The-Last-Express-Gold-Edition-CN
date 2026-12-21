# 项目说明

《最后的快车：黄金版》（Steam，Windows）简体中文汉化。遵循汉化基准；本文件记录项目自己的约定，基准规则不在这里重复。

- 不提交任何游戏文件、游戏原文或由游戏文件生成的补丁（`build/` 已忽略）。原文由 `tools/extract.py` 从本地游戏提取到 `build/catalog/`。
- 支持的输入只有 [manifests/steam-windows-input.json](manifests/steam-windows-input.json) 里的版本。新版本要先更新清单和提取结果，再改工具。
- 译文的唯一来源是 `locales/zh-CN/translations/*.json`。改动后运行 `python tools/check.py`，再运行 `python tools/build.py` 重建字体和资源。
- 中文标点规则见 [locales/zh-CN/STYLE.md](locales/zh-CN/STYLE.md)，术语见 [GLOSSARY](locales/zh-CN/GLOSSARY.md)。
- 引擎和格式事实写进 [docs/TECHNICAL.md](docs/TECHNICAL.md) 和 [docs/FILE_FORMATS.md](docs/FILE_FORMATS.md)，测试结果写进 [docs/ACCEPTANCE.md](docs/ACCEPTANCE.md)。
- 不启动游戏做测试；实机检查步骤写在验收记录里，由玩家执行后回填。
