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
