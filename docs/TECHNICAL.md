# 技术记录

## 分析对象

- 游戏：The Last Express Gold Edition，Steam app 252710，build 911634，Windows
- 引擎：cocos2d-x 2.1.5（`libcocos2d.dll` 内的版本字符串），主程序 `TheLastExpressSteam.exe`
- 输入清单：[manifests/steam-windows-input.json](../manifests/steam-windows-input.json)，记录了构建读取的每个文件的大小和 SHA-256

引擎 DLL 只做身份核对；主程序有少量补丁，见下文“主程序补丁”。

## 资源清单

| 资源 | 内容 | 格式 | 处理方式 |
|---|---|---|---|
| `Localization/tle_strings_en.xml` | 菜单、弹窗、车厢名、成就名 | UTF-8 XML 字符串表 | 按 `name` 替换文本 |
| `res/xml/chapters_en.xml` | 章节标题与简介 | UTF-8 XML 记录 | 按 `<num>` 加标签替换 |
| `res/xml/hints_en.xml` | 提示气泡，每步两行 | 同上 | 两行合成一条翻译，构建时拆回 |
| `res/xml/tutorial_en.xml` | 教程提示，两行 | 同上 | 同上 |
| `res/xml/bio_en.xml` | 人物传记 | 同上 | 按 `<num>` 加标签替换 |
| `res/xml/credits.html` | 制作人员 | 简单 HTML，`<p class/id>` | 按段落顺序替换 |
| `res/menus/**/` 下的同名文件 | 移动版副本 | 同上 | 用同一份译文一并替换 |
| `roms/SBE.zip` 的 `EN/*.SBE` | 外语对白的英文字幕，225 个文件、1036 条 | 见 [文件格式](FILE_FORMATS.md) | 解析后重建，再打回 zip |
| `BMFonts/*.fnt` + `.png` | 界面与字幕用位图字体，原本 190 个字符 | AngelCode BMFont 文本格式 | 保留原字形，补入中文字形 |
| `res/Ringbearer.ttf`、`res/RINGM.ttf` | `CCLabelTTF` 使用的字体（后者由 CCBi 布局引用） | TrueType | 换为中文子集字体 |
| `res/TLEsans.ttf`、`res/TLEsansB.ttf` | 新增，替代原来请求的 Arial | TrueType | 中文黑体子集 |
| `TheLastExpressSteam.exe` | 主程序 | PE | 见“主程序补丁” |
| 标题、按钮 PNG | 图片文字 | PNG | 重新绘制 |
| `roms/BG.zip` 的 `EN/end*.BG` | 结局的手写日记页，15 张 | 16 字节头 + JPEG | 去掉英文手写，用旁白译文重写，只改写 zip 结尾 |
| `roms/BG.zip` 的电报、信件、诗等 | 文件特写，目前 13 张 | 16 字节头 + JPEG | 按 `locales/zh-CN/bg-layout.json` 擦字重排，译文在 `bgtext` 目录 |

尚未处理：`roms/BG.zip` 里其余 155 张含英文的背景图（报纸、丽贝卡的日记、档案、乘客名单、时刻表、书封、标题画面等），`SEQ.zip`、`NIS.zip`、`TGA.zip` 里的画面文字（报纸、信件、地图等），`res/menus/ingame/map-*.jpg` 列车地图。

## 语言选择

字符串表文件名由主程序拼接（`Localization/` + `tle_strings_` + 语言代码 + `.xml`），其他 XML 由 `res/xml/` + 前缀 + 语言代码拼接。没有中文语言代码可选，所以补丁直接替换英文资源。字幕按语音语言目录读取，英语语音对应 `EN/`。

## 换行

`CCLabelBMFont` 设了宽度时只在空白处换行（`setLineBreakWithoutSpace` 默认关闭），中文没有空格就不会换行。

处理方式：构建时在可断行的中文字符之间插入 U+200A（HAIR SPACE），并在所有字体里给 U+200A 一个零宽字形。

- 已核实：`libcocos2d.dll` 文件偏移 0x6B2BA 附近的 `isspace_unicode` 实现比较了 0x2000 与 0x200A 的范围（`b9 00 20 00 00 ... 72 ..`、`b9 0a 20 00 00 ... 76 ..`），所以 U+200A 在引擎里算空白。
- 高可信推断：`updateLabel` 遍历子精灵时假定每个字符都有精灵，所以 U+200A 必须在字体里有字形，否则字符和精灵会错位。字体生成器总会加入这个字形。
- 避头尾：不在 `，。、；：？！）」』》…—` 等标点之前、`（「『《“‘` 之后插入断点，连续的 `……`、`——` 不拆开。
- 字幕的上下两行由 SBE 文件本身决定，不插断点。

## 字体

- 原 BMFont 只有 190 个拉丁字符，单页图集。cocos2d-x 2.1.5 的 `CCBMFontConfiguration` 只读第 0 页，所以生成的字体仍是单页，宽 2048，高度按需取 2 的幂，上限 4096。
- 原字符的字形和度量原样保留；只有 `·` 改用中文字体，让姓名间隔号居中。
- 新字形：CentGothic 系列用 Noto Sans SC（字重 500），Ringbearer 系列用 Noto Serif SC（字重 600）。颜色取原图集中最常见的不透明颜色（CentGothic21 为金色 254,203,50），外加一圈约 1 像素的半透明深色描边，模仿原图集的效果。
- `res/Ringbearer.ttf`：Windows 版 cocos2d-x 用文件名去掉扩展名作为 GDI 字体名，所以把 Noto Serif SC 实例化为字重 600、按用到的字符做子集，再把字体族名改为 `Ringbearer`。哪些界面用了这个 TTF 尚未确认。
- 字符集：所有译文用到的字符，加上 ASCII 和常用中文标点。新增译文后要重新构建字体。

## 图片

- 标题（选择存档、设置、额外内容）：透明底，橙到奶白的竖向渐变字，深色外发光。
- 按钮（继续、菜单、重玩及其禁用态）：先检测按钮内部比背景亮的英文字母像素，扩大几像素后用邻域平均法补背景，再按原字母颜色画中文。

- 结局日记页：墨迹按“比局部纸色暗”检测（灰度闭运算估计纸色），扩一像素后用 Telea 修补，再补一层斜向纹理；中文用龙藏体（Long Cang，OFL）手写，按墨色压暗纸面，聚光灯和纸纹保持原样。文字放在原英文所在的宽度内，优先放进最亮的区域。龙藏体没有间隔号，`·` 画成小墨点。旁白原版没有字幕，页面上的字就是旁白内容，所以直接用旁白的中文译文。

- 文件特写（电报、信件、诗）：版面写在 `locales/zh-CN/bg-layout.json`，每张图分成若干文字块，记录块的范围、各行中线位置、字号、字体和擦字参数，不含原文。英文原文由人工从图上抄录到 `build/bg/transcripts.json`（不提交），`tools/bgtext_catalog.py` 据此生成 `bgtext` 目录，译文 ID 为 `bg:<图名>:<块>`。渲染在 [tools/tlecn/pagetext.py](../tools/tlecn/pagetext.py)：
  - 擦字：块内比局部纸色（灰度闭运算）暗出一定比例的像素算作墨迹；纸条类图片另外只在亮纸面内找（小核闭运算，纸条之间的缝隙不会被填上），再向相邻的暗像素长回几像素，补上压在折痕上的笔画；长横向暗线（纸边、纸条缝、格线）保留。墨迹处用彩色闭运算得到的纸色填回（不会从纸外取色），平整纸面也可用 Telea；修补处按旁边纸面的细节强度补回纸纹。
  - 排字：每行中线取自原文的行位置（单行纸条用墨迹拟合直线，得到中线和倾斜角，中文随纸条倾斜），首行缩进与原文一致；打字稿中文比英文短，可改用固定行距排得更疏。墨色取原墨迹最深的三成像素的平均色或版面指定色，按覆盖度压暗纸面，纸纹和光照透出来。
  - 字体：手写用龙藏体；电报和打字稿用朱雀仿宋（OFL，仿宋接近民国铅字和打字的观感）。
  - 涂改：译文里用 `~~…~~` 标出原稿划掉的词，渲染时画一道略有起伏的笔划线；原稿上跨越整段的划线、勾销记号擦掉后按版面里的折线点（Catmull-Rom 平滑）重画，铅笔线用浅灰。签名（如奥古斯特·施密特）保留原样。

## 用户目录里的传记副本

游戏首次运行时把 `res/xml/bio_en.xml` 复制到 `%LOCALAPPDATA%/TheLastExpressSteam/bio_en.xml`，在副本里记录哪些传记已解锁，之后读副本。所以安装补丁前玩过的存档，解锁提示和传记仍是英文人名（2026-12-21 实机见“Tyler Whitney的人物传记已解锁”）。安装器在安装和卸载后，把副本里每条的 `<name>`、`<body>` 换成当前游戏目录里的版本，保留 `<unlocked>`。

## 未解决的问题

- 字幕的显示宽度上限按每行 24 个全角字估算，没有实测。
- 积分页（`credits.html`）、传记、章节简介在游戏里由哪种标签渲染、宽度多少，尚未实测；换行是否按预期生效要在游戏里确认。
- 成就弹窗的引号：主程序在成就名前拼接一个英文双引号，译文 `"已解锁` 负责补上后引号。

## 高分屏显示

`TheLastExpressSteam.exe` 内嵌的清单只有 `requestedExecutionLevel`，没有 `dpiAware`。程序用 `EnumDisplaySettingsW` 取物理分辨率、`ChangeDisplaySettingsW`/`SetWindowPos` 设定窗口，在缩放高于 100% 时被系统 DPI 虚拟化再放大，窗口超出屏幕。`tools/dpi_fix.py` 写入当前用户的兼容性标志 `HKCU\Software\Microsoft\Windows NT\CurrentVersion\AppCompatFlags\Layers` → `~ HIGHDPIAWARE`，不改可执行文件。2026-12-21 玩家实机确认：打开后全屏正常显示。

## 主程序补丁

实现见 [exepatch.py](../tools/tlecn/exepatch.py)，只针对清单里的 build 911634。2026-12-21 实机测试发现字幕乱码、界面中文粗细不一、删除存档后按钮变回英文，原因都在主程序里：

- 字幕：0x4EF190 处的函数把 SBE 的每个字符只取低 8 位，经 0x6EAC68 的 256 项表（0x4EF0B0 初始化，大部分是原值，少数 DOS 代码页位置换成 Latin-1 字母）转成 Latin-1，再编码为 UTF-8 交给 `CCLabelBMFont`。中文因此变成乱码。补丁替换 0x4EF1AD–0x4EF5D8 的两段转换循环：小于 0x100 的字符仍查表，其他语言不受影响；0x100 以上直接写 UTF-8。每行上限 108 字节（36 个汉字），原程序本身限制每行 59 个字符。构建时汉字以 UTF-16 码元写入 SBE，0x80–0xFF 的字符按同一张表反查（`formats.sbe_codes`）。
- 字体：主程序里有 13 处用 `Arial`、`Arial-bold`、`Arial-BoldMT` 创建 `CCLabelTTF`。这些名字没有中文字形，Windows 会逐字回退到系统字体；日文系统上简体专用字（车、击、动等）和其他字落在不同字体里，粗细不一。补丁把这些 `push` 的字符串地址改为 `res/TLEsans.ttf`（Noto Sans SC 500）和 `res/TLEsansB.ttf`（700）。
- 其他字体名：还有标签用空字符串或 `Helvetica` 当字体（例如屏幕下方的车厢名），同样会回退到系统字体。补丁让所有 `CCLabelTTF::create` 和 `setFontName` 调用先经过 0x4EF400 处的小函数：字体名里没有 `.ttf` 就换成 `res/TLEsans.ttf`。这样不论系统语言，界面文字都只用补丁自带的字体。
- 存档路径缓冲区（原版错误）：启动时把 8 个存档文件路径复制到 malloc 出来的缓冲区，最后一个（0x49B08F）只分配了路径长度，少了结尾零的 1 字节。路径长度为 8 的倍数时会写坏下一个堆块，游戏随后以 0xC0000374 随机退出。补丁改为固定分配 1024 字节。
- 存档按钮：删除存档后按钮文字由主程序直接写入 `Slot N / New Game`，补丁改为指向字符串表里的译文。
- 新字符串放在被替换函数的空余处。新代码含绝对地址，旧代码的重定位项又落在替换范围内，所以清除了 PE 头的 DYNAMIC_BASE 标志，让程序固定加载在 0x400000。
- 离线验证：`verify_payload.py` 确认补丁范围外的字节不变；另用 unicorn 模拟执行新代码，中文、Latin-1 和超长行的输出都符合预期，栈平衡。

TTF 字体都加了 U+200A 和 U+FFFD 两个空字形（U+200A 零宽，U+FFFD 一个字宽，避免只含半个字的标签尺寸为零）：前者是插在汉字之间的换行点，GDI 原先回退到别的字体，显示成明显的空格；后者是章节画面逐字出现时，半个 UTF-8 字符被解码成的替换字符，原先显示成问号方块。

## 字体文件占用

游戏用 AddFontResource 加载 `res/*.ttf`，退出后 Windows 仍以 System 进程持有这些文件，直到注销或重启；停掉字体缓存服务也不会释放。这样的文件不能覆盖或删除，但可以改名。`tools/install.py` 遇到占用时先把旧文件改名为 `<文件名>.tle-old-N`，再写入新文件，并立即删除改名后的旧文件（删不掉就登记为重启时删除）。2026-12-21 在本机对一个已加载的 TTF 验证过改名、替换和删除都能成功。
