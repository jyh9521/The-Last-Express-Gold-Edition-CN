# 翻译数据格式

翻译数据分两处：

- `locales/zh-CN/translations/*.json`：提交到仓库的译文，每个资源一个文件。它和汉化基准的参考数据契约（schema 1）字段相同，只是去掉了 `source`（游戏原文），用 `source_sha256` 绑定原文。
- `build/catalog/*.json`：完整的契约格式目录，含原文，由 `python tools/extract.py` 从你的游戏里提取原文后与上面的译文合并生成，不提交。`check.py`、`set_targets.py`、`build.py` 都读写这里，`set_targets.py` 会同时更新 `translations/`。

仓库不收录游戏原文，一是游戏文本的权利属于原权利人，二是每个人都能从自己的游戏里重新提取。

| 文件 | 内容 | ID 形式 |
|---|---|---|
| `ui.json` | 字符串表 | `ui:<name>` |
| `chapters.json` | 章节 | `chapters:<num>:<title/subT/body>` |
| `hints.json` | 提示 | `hints:<num>:step1..3` |
| `tutorial.json` | 教程 | `tutorial:<num>:text` |
| `bio.json` | 传记 | `bio:<num>:<name/body>` |
| `credits.json` | 制作人员 | `credits:<段落序号>` |
| `subtitles.json` | 字幕 | `sbe:<声音名>:<条目序号>` |
| `voice.json` | 英语对白新增字幕 | `voice:<声音名>:<条目序号>` |
| `images.json` | 图片文字 | `image:<图片路径>` |

每条记录的字段：

- `source`：提取出的原文，`source_sha256` 是它的 UTF-8 SHA-256
- `target`：译文；`\n` 表示分行（提示、教程、字幕的上下两行）
- `disposition`：`translated`、`keep_source`（保留原文，须写 `reason`）、`intentional_empty`、`untranslated`
- `review`：`draft`（初稿）、`needs_review`、`reviewed`、`in_game_verified`
- `text_role`：`story`（章节简介、传记正文）、`dialogue`（提示、字幕）、`other`（界面）。句末标点规则按这个字段区分，见 [中文风格](../locales/zh-CN/STYLE.md)

改译文可以直接编辑 JSON，也可以把 `{ID: 译文}` 写进一个 JSON 文件后执行：

```powershell
python tools/set_targets.py subtitles my-updates.json
```

`set_targets.py` 会把改动过的条目设回 `draft`。

## 英语对白字幕

英语对白原版没有字幕，原文来自语音识别，不来自游戏文件，所以流程和其他目录不同：

1. `python tools/voice_extract.py` 导出没有字幕的英语声音到 `build/voice/audio/`。SND 是 Ogg，过场动画取 NIS 里的英语音轨转成 WAV。
2. `tools/voice_asr.py` 用 faster-whisper 听写，结果在 `build/voice/asr.json`。需要单独的 Python 3.12 环境，安装方法写在脚本开头；`--beam 1 --pause 3` 可降低负载。
3. `python tools/voice_catalog.py` 把听写切成字幕条。时间轴写进 [voice-cues.json](../locales/zh-CN/voice-cues.json)（提交，不含文字，单位 1/30 秒），英文原文只放在 `build/catalog/voice.json`。已有时间轴文件时不会覆盖，要重新切分用 `--rebuild-cues`。
4. 译文在 `locales/zh-CN/translations/voice.json`。`intentional_empty` 是听写出的杂音或听不清的句子，不生成字幕。
5. `build.py` 按时间轴和译文生成 `EN/<声音名>.SBE`，插在 `SBE.zip` 的 `EN/` 条目之后。

没有听写结果也能构建：`build.py` 只读时间轴和译文。`check.py` 在缺少 `build/catalog/voice.json` 时跳过这一项。
