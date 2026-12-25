# 《最后的快车：黄金版》简体中文汉化

这是 Steam 版 *The Last Express Gold Edition*（Windows）的简体中文汉化工程。仓库里只有工具、翻译数据和文档，不含任何游戏文件。

**当前状态：测试版（未经实机验收）。** 文本、字体和图片都能离线生成并通过数据校验，但还没有在游戏里逐项看过显示效果。已知限制见下文“覆盖范围”。

## 安装包

玩家请到 [Releases](https://github.com/jyh9521/The-Last-Express-Gold-Edition-CN/releases) 下载，运行后点“安装汉化”。

`tools/build_installer.py` 把生成好的补丁打成一个带界面的安装程序，玩家不需要 Python，也不需要另装运行库。安装程序会自己找 Steam 里的游戏目录，可以安装、更新、修复和恢复原版，还可以顺手打开下文“全屏显示不全”的修正。它和 `tools/install.py` 用同一个备份目录，互相能识别。

构建需要 MSVC 的 x86 生成工具，先运行过 `fetch_fonts.py` 和 `build.py`：

```powershell
python tools/build_installer.py --version 0.1.2
```

结果在 `dist/`。标题写在 `tools/build_installer.py` 的 `TITLE`，界面图片由 `tools/draw_installer.py` 画出，图上的标题在它的 `TITLE` 和 `SUBTITLE`。`python tests/test_installer.py` 用虚构的小文件测试安装、更新、冲突和中断恢复。

## 从源码构建

需要：

- Steam 版 The Last Express Gold Edition（app 252710，build 911634），未改动过的原始文件
- Python 3.10 或更新版本
- 能访问 GitHub 和 Hugging Face（第一次构建时下载字体和报纸地图用的图像修复模型）
- 另装一个 Python 3.12（onnxruntime 还不支持更新的版本），只给报纸地图擦字用

在仓库根目录执行：

```powershell
python -m pip install -r requirements.txt
python tools/fetch_fonts.py
py -3.12 -m venv build\venv-lama
build\venv-lama\Scripts\python -m pip install onnxruntime numpy opencv-python-headless
python tools/extract.py --game "C:\Program Files (x86)\Steam\steamapps\common\LastExpress"
python tools/build.py --game "C:\Program Files (x86)\Steam\steamapps\common\LastExpress"
```

`extract.py` 从游戏里提取原文并与仓库里的译文合并，`build.py` 生成补丁。两者都会先核对输入文件的 SHA-256，和 [输入清单](manifests/steam-windows-input.json) 不一致就不会写出任何东西。成功后补丁文件在 `build/payload/`，清单在 `build/payload-manifest.json`。

安装前先关闭游戏，然后执行：

```powershell
python tools/install.py install --game "C:\Program Files (x86)\Steam\steamapps\common\LastExpress"
```

安装程序只接受“原版文件”或“本补丁已安装”这两种状态，遇到其他改动会整体放弃，不写任何文件。被替换的原文件备份在游戏目录的 `_tle_zh_cn_backup/`。游戏目录在 Program Files 下，如果提示没有写入权限，请用管理员身份打开终端。

卸载：

```powershell
python tools/install.py uninstall --game "C:\Program Files (x86)\Steam\steamapps\common\LastExpress"
```

也可以在 Steam 里“验证游戏文件完整性”恢复原版，然后手动删除 `_tle_zh_cn_backup/`。

更新补丁时先用旧补丁卸载，再安装新补丁。补丁已安装时 `build.py` 会自动从备份目录读取原版文件，不用先卸载再构建。

补丁会修改主程序 `TheLastExpressSteam.exe`（字幕文字、界面字体、存档按钮文字），说明见 [技术记录](docs/TECHNICAL.md#主程序补丁)。

游戏里请保持“游戏语音语言”为英语。补丁替换的是英文资源，其他语音语言仍显示原文。

### 全屏显示不全

这是原版的问题，和汉化无关：游戏没有声明支持高分屏缩放，在缩放比例高于 100% 的屏幕上，它按物理分辨率开窗口，Windows 又把窗口再放大一次，于是全屏或大窗口会超出屏幕。打开下面的开关即可（只改当前用户的兼容性设置，不改游戏文件）：

```powershell
python tools/dpi_fix.py on --game "C:\Program Files (x86)\Steam\steamapps\common\LastExpress"
```

效果等同于在 `TheLastExpressSteam.exe` 的“属性 → 兼容性 → 更改高 DPI 设置”里勾选“替代高 DPI 缩放行为”，缩放执行选“应用程序”。关闭用 `off`，查看用 `status`。

## 覆盖范围

| 内容 | 状态 |
|---|---|
| 菜单、设置、弹窗、成就名（`tle_strings_en.xml`） | 已翻译 108 条 |
| 章节标题与简介 | 已翻译 18 条 |
| 提示气泡 | 已翻译 150 组 |
| 教程提示 | 已翻译 44 组 |
| 人物传记 | 已翻译 20 人 |
| 制作人员 | 职务已翻译，人名和公司名保留原文 |
| 外语对白的英文字幕（`SBE.zip` 中的 `EN/`） | 已翻译 1036 条 |
| 原版无字幕的对白（英语，以及法语、阿拉伯语、塞尔维亚语、俄语、德语，听写后新增中文字幕） | 已翻译 2745 条，共 856 个声音（其中 37 个是原版只给外语部分配了字幕的声音，补上了其中的英语部分） |
| 标题与按钮图片 | 已重绘 9 张；列车地图标题 2 张 |
| 结局的手写日记页（`BG.zip`） | 已重写 15 张，文字取自旁白译文 |
| 电报、信件、诗、侦探报告、时刻表、旅客名单、剪报、《欧洲病夫》书页和封面、档案盒、丽贝卡的日记、警铃牌、标题画面（`BG.zip`） | 已重写 61 张，擦掉英文后按原版面写中文，划掉的字照样划掉；弯曲的书页和斜放的封面、档案按原来的透视贴字 |
| 《纪事报》第 2 版，7 月 24 日和 25 日（`BG.zip`） | 已重写 91 张：十二栏全文翻译，按报纸版式排宋体；逐栏特写、半版和整版远景用同一份排版，远景按透视缩小贴上；“从维也纳到贝尔格莱德”地图上的 70 个地名换成中文，只擦字母，穿过地名的道路和河流保留 |
| 《纪事报》头版，7 月 24 日和 25 日（`BG.zip`） | 已重写 14 张：第 3 栏“个人启事” 49 则分类广告全文翻译，首字下沉照原样；日期行换成中文；整版远景里的报头“The Chronicle”改为毛笔楷书“纪事 报”（马善政体），版数、期号、价格和六个栏目名换成中文。25 日那则密码广告是暗语，保留原样 |
| 字体 | 7 套 BMFont 补入中文字形，`res/Ringbearer.ttf` 换为中文子集字体 |

还没做的部分：

- 英语对白原版没有字幕。本补丁用语音识别听写后翻译，再给这些声音新增字幕文件。听写有错漏，个别听不清的句子留空，时间轴也是自动生成的，需要实机校对。法语、阿拉伯语、塞尔维亚语、俄语和德语对白原版不加字幕；中文玩家听不懂，所以这里也按各自语言听写并翻译成中文字幕，声音清单在 `locales/zh-CN/voice-foreign.json`。唱歌和听不清的片段留空。
- 游戏画面里的其余文字（菜单彩蛋上的地图城市名、列车地图等，`BG.zip` 里还有 6 张：菜单彩蛋 `shield*` 地图）还没有处理。
- `BG.zip` 约 845 MB，安装器不复制它，只改写文件末尾的一小段（新图片和新目录），卸载时写回原来的末尾。
- 所有译文目前都是初稿（`draft`），尚未经过校对和实机核对。

## 参与翻译

译文在 `locales/zh-CN/translations/*.json`。仓库不含游戏原文，先运行 `python tools/extract.py --game <游戏目录>` 生成带原文的对照目录 `build/catalog/`，字段含义见 [数据格式说明](docs/DATA_FORMAT.md)。改完后运行：

```powershell
python tools/check.py
```

构建后可以再运行 `python tools/verify_payload.py`，把生成的补丁读回来，和原文件、译文逐项比对。

安装后运行 `python tools/review_page.py --game "游戏目录"`，会在 `build/review/index.html` 生成一张对照页：补丁改过的每张图片左边原版、右边汉化版，每张可以点“通过”“不通过”并写意见，结果存在浏览器里，可导出为 `tle-review.json`。 加 `--round 2` 之类的轮次参数，页面上的通过、不通过记录从空白开始，导出的文件名也带轮次。

`check.py` 会检查数据格式、中文句末标点规则（见 [中文风格](locales/zh-CN/STYLE.md)）、两行文本的行数和行宽。游戏版本更新后，用 `python tools/extract.py` 重新提取原文，已有译文按 ID 保留，原文变动的条目会标记为待复核。

## 技术文档

- [技术记录](docs/TECHNICAL.md)：引擎、资源、换行和字体方案
- [文件格式](docs/FILE_FORMATS.md)：SBE 字幕、BMFont、XML 文本表
- [术语表](locales/zh-CN/GLOSSARY.md)
- [验收记录](docs/ACCEPTANCE.md)

## 许可

- 工具代码和文档：[MIT](LICENSE)
- 原创译文：[CC BY-SA 4.0](LICENSE-translations.md)
- 构建时下载的 LaMa 图像修复模型（ONNX 版）使用 Apache License 2.0，只在本机构建时运行，不进补丁
- 构建时下载的 Noto Sans SC、Noto Serif SC、龙藏体、朱雀仿宋、马善政楷书使用 SIL Open Font License 1.1，生成的字体文件同样受该许可约束
- 游戏原文、图片和其他资源的权利属于原权利人，不在上述许可范围内
