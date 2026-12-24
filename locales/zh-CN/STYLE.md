# Personal Chinese Translation Style

This is the owner's Chinese-language preference. Apply it to Simplified or Traditional Chinese catalogs selected by the project; keep it out of locale-neutral engine logic.
Other locales define their own punctuation policy.

## Required sentence-ending rule

故事文本、人物对话以外的文本里，只要一句话中间没有逗号和顿号，这个句子的最后就不要加句号。

Operational interpretation:

1. Classify by content, not resource name. `story` and `dialogue` are exempt; `other` follows this rule. Resolve `unknown` before approval.
2. Judge each sentence separately, not an entire record, paragraph or file.
3. A comma means `，` or `,`; an enumeration comma means `、`.
4. If a sentence contains none of these marks, omit its final full stop `。` (and an ASCII `.` when it really functions as a sentence-ending full stop).
5. A comma/enumeration comma permits the normal style decision; it does not require adding a final full stop.
6. Preserve question marks, exclamation marks and ellipses. Keep decimal points, versions, paths, extensions and other non-sentence dots intact.
7. Ignore verified invisible control/formatting tokens when finding the visible sentence ending; preserve the tokens themselves.
8. A closing quote/bracket after a full stop does not hide the full stop from this rule. A colon or semicolon does not count as a comma.

The rule follows logical sentences, not layout lines. A newline or ellipsis alone does not prove that a new sentence begins; preserve both without discarding a comma earlier in the same sentence. Independent messages/ellipsis-ended sentences must be separated into verified spans when context establishes that boundary.
The plain-text checker treats `。！？!?` and clear ASCII sentence-ending periods at the current quote/bracket depth as boundaries. Punctuation in a nested quote does not reset its enclosing sentence. Commas in a completed preceding sentence do not exempt the next one.
Mixed narrative/UI content requires role-specific spans. Ambiguous quotation or dot semantics require contextual review rather than global deletion.

## Examples

| Role | Before | Result |
|---|---|---|
| other | 保存成功。 | 保存成功 |
| other | 请选择一个存档。 | 请选择一个存档 |
| other | 提高攻击力；持续十秒。 | 提高攻击力；持续十秒 |
| other | 保存完成，请继续。 | 保存完成，请继续。 |
| other | 获得药草、铁矿石。 | 获得药草、铁矿石。 |
| other | 保存完成，请继续。按键返回。 | 保存完成，请继续。按键返回 |
| other | 「保存成功。」 | 「保存成功」 |
| other | 是否覆盖？ | 是否覆盖？ |
| other | 正在加载…… | 正在加载…… |
| other | 版本 1.2.3 | 版本 1.2.3 |
| other | 保存完成，〈换行〉请继续。 | 保留句号；换行属于同一句的排版 |
| other | 保存完成，请稍候……然后继续。 | 保留句号；省略号属于同一句 |
| other | 请确认，选择“成功！”按钮。 | 保留末尾句号；内层感叹号不切断外层句子 |
| story | 夜色渐深。 | 夜色渐深。 |
| dialogue | 我马上回来。 | 我马上回来。 |

System/tutorial/item-description text normally uses `other`; a lore passage or spoken tutorial line may instead be story/dialogue according to actual content.
Do not insert unnecessary commas merely to retain a final full stop.

## Reference check and limits

The included catalog validator reports offending full stops in plain display text without changing files.
It reports definite full-stop violations as `zh_sentence_ending`. Ambiguous numeric/ASCII-word terminal dots (including possible abbreviations), unmatched quotes and detected markup-like input produce `zh_style_review`; both are unresolved findings, not a pass. Internal decimal/version/filename dots remain intact.
It does not understand arbitrary game markup or every quotation grammar. Common quote pairs are tracked, but a project adapter must expose verified visible sentences and add fixtures for its own syntax.
Resolve ambiguous cases in context and record the decision in the project adapter/review evidence; do not convert a review finding into an automatic deletion. The reference CLI intentionally has no blanket suppression option.

## Project-specific decisions

本项目的决定（《最后的快车：黄金版》）：

- 文本角色：章节简介、传记正文为 `story`；提示气泡（凯斯的内心独白）和字幕为 `dialogue`；菜单、教程、弹窗、制作人员、图片文字为 `other`。
- 引号用 “” 和 ‘’；省略号用 ……；不用破折号 ——：话被打断或拖长用 ……，插入的说明用逗号或另起一句，报纸启事里分隔条目的破折号改成句号。原文字幕里表示破折号的 `_` 按同样办法处理；连接起止地点的一字线（巴黎—君士坦丁堡）不在此列。
- 数字与中文之间加半角空格，例如“存档 1”“30 秒”。
- 两行文本（提示、教程、字幕）的分行由译者决定，用换行符表示；第一行若是一句完整的话且没有逗号，句末不加句号，靠换行分隔。
- 例外 `ui:Popups-ach`：译文 `"已解锁` 是拼接字符串的后半段，主程序在成就名前补一个英文双引号，引号不成对属预期。
- 保留原文（`keep_source`）且不含中文的条目（人名、公司名、版权行）不适用中文句末规则，其中的点号是缩写或首字母，不是句号。
