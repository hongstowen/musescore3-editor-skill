# ms3.py 命令参考

所有命令：`python .dsh/skills/musescore3-editor/scripts/ms3.py <命令> ...`

全局：`--version`；每个编辑命令接受 `--out` 或 `--in-place`（覆盖前备份为 `<名>.bak.<扩展名>`）。
输出为 UTF-8 JSON（编辑命令一行，validate/doctor 缩进）。

## new

```powershell
ms3.py new out.mscx [--title T] [--composer C] [--time 4/4] [--key C] [--measures 8]
    [--instrument violin] [--musescore 路径]
```

生成单谱表或双谱表空白谱：标题/作曲框、调号、拍号、整小节休止、末小节线。
`--instrument` 从本机 `instruments.xml` 取乐器定义（如 `violin`、`flute`、`clarinet`、`piano`），
会写入音色、音域、移调与显示名；`piano` 这类 `<staves>2</staves>` 乐器会自动生成大谱表
（高音谱表 + 低音谱表并加连谱号），其它多谱表乐器暂不支持。`--key` 支持大调名及 `Dm/Am/Gm` 等小调写法。可导出 `.mscz`。

## compose

```powershell
ms3.py compose in.mscx --text "G5/4 A5/4 B5/4 C6/4 | D6/2 C6/4 B5/4" [--measure 1] [--staff 1] [--voice 1] [--in-place]
```

按小节写旋律：`|` 分隔小节，从 `--measure` 开始；每个 token 为 `音高/时值`。

- 音高：`C4`、`F#5`、`Bb3`，或 MIDI 数字 `60`；`C4+E4+G4` 为和弦；
- 时值：`/1` 全音符、`/2` 二分、`/4` 四分、`/8` 八分、`/16` 十六分、`/32`、`/64`；
  尾部 `.` 为附点（`/4.` 附点四分）；
- `r/4` 为休止；小节时值不足会自动补足休止，超出会报错；
- 目标声部原有音符/休止会被替换，调号/拍号/速度等记号保留。
- 多声部：重复 `--voice N --text "..."` 可在一次调用里写多个声部（按出现顺序配对），例如
  `compose in.mscx --voice 1 --text "C5/4 D5/4" --voice 2 --text "E4/4 F4/4" --in-place`。
- 写完后建议：`tempo`/`dynamic`/`rehearsal`/`slur` 加表情，`validate --render` 检查，再 `export`。

## info / dump

```powershell
ms3.py info in.mscz [--json]
ms3.py dump in.mscx [--staff N] [--measures 1-8,10]
```

`info` 字段：format、title、composer、parts（staffId/longName/instrumentId/transposeChromatic）、
staffCount、measureCounts、timeSignatures、keySignatures、tempos、chordCount、noteCount、lyricCount。
`dump` 逐小节列出第一声部音名与 durationType。

## metadata

```powershell
ms3.py metadata in.mscx                       # 读取全部 metaTag
ms3.py metadata in.mscx --set workTitle=标题 --set composer=作曲 [--in-place]
```

只改文件属性；谱面显示的标题/作曲在文本框里，用 `text`。

## text

```powershell
ms3.py text in.mscx --style Title --value "新标题" [--staff 1] [--in-place]
```

可改 `Title`、`Subtitle`、`Composer`、`Lyricist`、`Copyright`、`Translator` 等 VBox/TBox 文本。
富文本（斜体、字号覆盖）会被覆盖为纯文本。

## tempo

```powershell
ms3.py tempo in.mscx --measure 2 --bpm 96 [--text "Andante"] [--staff 1] [--in-place]
```

在小节起点写入 `<Tempo>`（先删同小节的旧 Tempo）。`tempo` 值 = bpm/60；默认文本 `♩ = bpm`。

## keysig / timesig

```powershell
ms3.py keysig in.mscx --measure 3 --key C        # 或 --fifths 0
ms3.py timesig in.mscx --measure 9 --num 3 --den 4
```

只作用于指定小节起点；默认所有谱表，`--staff N` 只改一个。
`keysig` 的 `--key` 接受 `C G D A E B F# C# F Bb Eb Ab Db Gb Cb`。
`timesig` 会把该小节及之后所有“整小节休止”的 `<duration>` 刷成新拍号，但不会重排已有音符时值；
跨拍号的小节需自行保证内容合法（`validate` 会提示）。

## measures

```powershell
ms3.py measures in.mscx --add 4 [--in-place]
ms3.py measures in.mscx --remove 2 [--force] [--in-place]
```

只处理谱尾，所有谱表同步。新增小节为整小节休止，长度取当时拍号。
删除时若与跨小节的 Spanner（连音线、延音线、渐强线）冲突会拒绝，`--force` 强制。

## transpose

```powershell
ms3.py transpose in.mscx --semitones 2 [--staff N] [--measures 1-16] [--in-place]
```

- 整谱（不带 `--staff`/`--measures`）：改所有 `<Note>` 的 pitch、按新调性重算 tpc、所有 `<KeySig>` 加 `7×semitones` 个五度（规范化到 ±6 以内，如 C 上移半音 → D♭）。
- 局部：只改音符，不动调号。
- 不改 `<Harmony>`（和弦标记）、歌词、速度；改音高时删除该音的强制 `<Accidental>`。
- 跨音域会报错（MIDI 0–127）。

## lyrics

```powershell
ms3.py lyrics in.mscx --measure 1 --chord 1 --text "春" [--verse 1] [--syllabic single] [--voice 1] [--staff 1] [--in-place]
```

向指定和弦写入 `<Lyrics>`；同一和弦多段歌词用 `--verse 2`。`--syllabic` 取 `single/begin/middle/end`。

## pitch

```powershell
ms3.py pitch in.mscx --measure 2 --chord 1 --note 1 --value 72      # MIDI 音高，C4=60
ms3.py pitch in.mscx --measure 2 --chord 1 --note 1 --transpose -1   # 单音降半音
```

## slur

```powershell
ms3.py slur in.mscx --from-measure 1 --from-chord 1 --to-measure 2 --to-chord 1 [--staff 1] [--voice 1] [--up] [--in-place]
```

在两个和弦之间加连音线（`<Spanner type="Slur">` 的 start `next` / end `prev` 成对写入）。
起点/终点用小节 + 和弦序号定位，可跨小节、跨系统；`--up` 强制连音线在上方。
跨越三连音区域会拒绝（请用 MuseScore 界面加）。同一位置重复执行会叠加多条连音线。

## dynamic

```powershell
ms3.py dynamic in.mscx --measure 1 --chord 1 --type mf [--velocity 80] [--staff 1] [--voice 1] [--in-place]
```

在目标和弦的 tick 上插入力度记号（`<Dynamic>`），支持 `pppp ppp pp p mf f ff fff ffff fp sfz`；
`--velocity` 可覆盖播放力度。

## articulation

```powershell
ms3.py articulation in.mscx --measure 2 --chord 1 --type staccato [--staff 1] [--voice 1] [--in-place]
```

支持 `staccato`、`staccatissimo`、`accent`、`tenuto`、`marcato`、`portato` 以及带 `-below` 的下方版本，
写入 SMuFL 名称（如 `articStaccatoAbove`），可对同一和弦重复叠加。

## grace

```powershell
ms3.py grace in.mscx --measure 5 --chord 1 --pitch 74 [--type acciaccatura|appoggiatura] [--duration eighth|16th] [--staff 1] [--voice 1] [--in-place]
```

在目标和弦**前面**插入一个倚音（`<Chord>` + `<acciaccatura/>` 或 `<appoggiatura/>` 标记，不属于小节时值）。
`--pitch` 是 MIDI 音高（C4=60），写法按当前调号拼写；`--type` 默认带斜线的 acciaccatura。
和弦序号按“真实和弦”计数，倚音不会占号；同一位置重复执行会在前面叠加多个倚音。

## arpeggio

```powershell
ms3.py arpeggio in.mscx --measure 49 --chord 1 [--direction up|down] [--staff 1] [--voice 1] [--in-place]
```

给目标和弦加琶音记号（和弦内的 `<Arpeggio>` 元素），`up` 写入 `<subtype>0</subtype>`、`down` 写入 `<subtype>1</subtype>`；
重复执行会替换已有的琶音记号。

## glissando

```powershell
ms3.py glissando in.mscx --from-measure 5 --from-chord 1 --to-measure 6 --to-chord 1 [--note 1] [--staff 1] [--voice 1] [--in-place]
```

在起始和弦的某个音与目标和弦的第一个音之间写滑音（`<Spanner type="Glissando">`，带 `text=gliss.`、`subtype=1`、`diagonal=1`、`anchor=3`），
并在目标和弦上写 `prev` 端；两端用小节/和弦定位，可跨小节和系统。`--note` 指定起始和弦中承载滑音线的音（1 起算）。

## harmony

```powershell
ms3.py harmony in.mscx --measure 1 --symbol Dm [--staff 1] [--voice 1] [--in-place]
```

在小节起点插入和弦符号（`<Harmony><root>tpc</root><name>quality</name></Harmony>`）。
`--symbol` 支持大小写与升降号：`Dm`、`A7`、`Bb`、`Fmaj7`、`C#dim`、`Gm7`、`Esus4` 等；
根音按音级拼写（C=14, D=16, E=18, F=13, G=15, A=17, B=19，升 +7、降 −7），
质量映射到 MuseScore 的 `min/7/min7/maj7/dim/dim7/hdim7/mi7b5/sus4/sus2/aug/6/9`。
符号默认显示为 `Dmin`、`A7` 这套默认样式；同一小节已有和弦符号时不会自动替换。

## duration

```powershell
ms3.py duration in.mscx --measure 1 --chord 1 --value eighth [--dots 0|1|2] [--staff 1] [--voice 1] [--in-place]
```

改一个和弦的时值（`whole/half/quarter/eighth/16th/32nd` + 附点），并保持后面音符位置：
拉长时消费紧随其后的休止，缩短时在它后面补一个等价休止；若拉长会碰到下一个音符则报错。

## layout

```powershell
ms3.py layout in.mscx --measure 4 --type line|page [--staff 1] [--in-place]
```

在该小节末尾写 `<LayoutBreak>`（Measure 的直接子元素，**不是** voice 里的元素），
`line` = 换系统，`page` = 换页；同小节重复执行会替换。

## repeat

```powershell
ms3.py repeat in.mscx --measure 8 --type start|end [--count 2] [--staff 1] [--in-place]
```

在 Measure 上写 `<startRepeat/>` 或 `<endRepeat>count</endRepeat>`；`--count` 是反复次数。

## jump

```powershell
ms3.py jump in.mscx --measure 1 --type segno|fine|dc|ds [--text "D.C."] [--staff 1] [--in-place]
```

写 Segno/Fine 标记或 D.C./D.S. 跳转：`segno` 用 Repeat Text Left + `<sym>segno</sym>`，
`fine` 用 Repeat Text Right，`dc`/`ds` 写 `<Jump>` 并设置 `jumpTo`/`playUntil`。

## volta

```powershell
ms3.py volta in.mscx --measure 7 --length 1 --text "1." --endings 1 [--staff 1] [--voice 1] [--in-place]
```

从 `--measure` 起画一条覆盖 `--length` 小节的 Volta 括号，终点写对称的 `prev` Spanner。

## pickup

```powershell
ms3.py pickup in.mscx --beats 1/4 [--staff 1] [--in-place]
```

把第一小节标成弱起：写 `irregular` 并把首小节 `len` 设为给定长度；
建议先 `pickup` 再用 `compose` 写弱起内容（`compose` 会按新长度补休止）。

## tuplet

```powershell
ms3.py tuplet in.mscx --measure 2 --first 1 --last 3 [--actual 3] [--normal 2] [--base eighth] [--text 3] [--in-place]
```

把该声部第 `first..last` 个和弦包成连音组：在第一个和弦前插 `<Tuplet>`、最后一个和弦后插 `<endTuplet/>`；
和弦本身的写成时值不变（3:2 的八分仍是八分），MuseScore 按连音组缩放播放。
slur/glissando 现在会按连音组比例计算位置，不再拒绝跨三连音。

## check

```powershell
ms3.py check in.mscx [--instrument piano|all]
```

启发式质检，输出 JSON：`range`（超出钢琴 A0–C8 或 MIDI 范围）、`crossing`（上方声部低于下方声部）、
`parallel5` / `parallel8`（相邻和弦同向构成平行五/八度）。有问题时返回退出码 1。
只比较同一谱表的前两个声部，作为快速筛查而非严格对位检查。

## rehearsal

```powershell
ms3.py rehearsal in.mscx --measure 3 --text "A" [--staff 1] [--in-place]
```

在小节起点插入排演记号（`<RehearsalMark>`），`--text` 为显示文本（A、B、副歌…）。

## barline

```powershell
ms3.py barline in.mscx --measure 4 --type end-repeat --at end [--staff 1] [--in-place]
```

`--type`：`start-repeat end-repeat double end dashed dotted`；`--at start|end` 决定插入到小节首或小节尾。
反复记号按小节边界生效（`start-repeat` 放在重复段首小节）。

## spanner

```powershell
ms3.py spanner list in.mscx [--type Tie|Slur|HairPin|Ottava] [--staff 1] [--json]
ms3.py spanner retarget in.mscx --type Tie --measure 1 --chord 3 --note 1 \
    --to-measure 9 --to-chord 4 [--staff 1] [--voice 1] [--in-place]
```

`list` 输出每个 spanner 的类型、谱表、小节、和弦/音符序号与当前终点（小节 + 拍）。
`retarget` 改终点：`--measure/--chord/--note` 定位起点，`--to-measure/--to-chord/--to-note` 指定新终点。
- `Tie`：起点用 `--note` 定位，终点音高必须与起点相同；
- `Slur`：起点/终点用和弦定位，`next/prev` 成对改写；
- `HairPin`、`Ottava`：只有起点 `next`，直接改终点范围。
范围按小节长度与全音符分数换算；跨越三连音区域请用 MuseScore 界面。

## move

```powershell
ms3.py move in.mscx --kind dynamic --staff 1 --measure 3 --index 1 --to-staff 2 --to-voice 1 [--in-place]
```

把记号移到另一个谱表/声部的同一拍位置。`--kind` 支持 `dynamic rehearsal harmony tempo stafftext barline articulation lyrics`；
`--index` 是该小节该声部里第几个同类记号（1 起）。演奏法/歌词需目标声部同一拍存在和弦，否则报错。

## voice

```powershell
ms3.py voice in.mscx --measure 1 --from-voice 1 --to-voice 2 --chord 1 [--note 2] [--force] [--in-place]
```

把第 1 声部的第 1 个和弦（或 `--note 2` 指定的单个音）移到第 2 声部：
源声部用同长度休止补齐，目标声部自动构建休止 + 和弦；目标声部若已有力度等非音符记号会拒绝。
带连音线/延音线的和弦默认拒绝（`--force` 可强行移动，记号可能失效）。新建音符仍在 MuseScore 里录入。

## plugins

```powershell
ms3.py plugins list [--scope all|system|user] [--json]
ms3.py plugins show notenames [--source]
ms3.py plugins install myplugin.qml --scope user|workspace
ms3.py plugins enable|disable notenames
ms3.py plugins run notenames --score in.mscx --out out.pdf
```

- 系统插件目录：`<MuseScore 安装目录>/plugins`；用户插件目录：
  `%LOCALAPPDATA%\MuseScore\MuseScore3\plugins`（Linux 为 `~/.local/share/MuseScore/MuseScore3/plugins`）。
- `install --scope user` 写用户目录，需要 Full Access；`--scope workspace` 写到当前目录 `.ms3-plugins/`。
- `enable/disable` 通过改名 `*.qml` ↔ `*.qml.disabled` 实现，MuseScore 只加载 `.qml`。
- `run` 用 `MuseScore3 -p <name> -o <out> <score>` 无界面运行，只对不弹对话框的插件有效；
  多数插件需要图形界面（MuseScore 中“插件”菜单手动运行）。

## instrument

```powershell
ms3.py instruments --query clarinet        # 先查可用 id
ms3.py instrument in.mscx --staff 1 --id bb-clarinet [--in-place]      # 真换乐器
ms3.py instrument in.mscx --staff 1 --long-name 双簧管 --short-name Ob. [--in-place]  # 只改名
```

`--id` 从本机 MuseScore 的 `instruments.xml` 取定义：同时替换 `<Instrument>`（音色 program、
音域、`transposeChromatic/Diatonic`、`instrumentId`）与 Part 的显示名。
多谱表乐器（如 piano 2 行谱）和打击乐谱表不支持，会报错；请在 MuseScore 界面操作。
只改名时不动音色。

## instruments

```powershell
ms3.py instruments [--query 关键词] [--musescore 路径]
```

列出 `instruments.xml` 中匹配的乐器：显示名 | id | musicXMLid | 移调半音 | 谱表数。

## validate

```powershell
ms3.py validate in.mscx [--render] [--timeout 300]
```

检查：谱表小节数一致、每声部时值与拍号/`len` 一致（跳过含 Tuplet/grace 的小节）、调号 ±7、拍号范围。
`--render` 额外用 MuseScore 渲染 `<名>_render.pdf`，成功即说明 MuseScore 能解析。
有 issue 时退出码 1。

## export

```powershell
ms3.py export in.mscx out.pdf       # 扩展名决定格式
ms3.py export in.mscx out.png --dpi 150
ms3.py export in.mscx out.svg       # 矢量谱面
ms3.py export in.mscx out.mid       # MIDI
ms3.py export in.mscx out.mp3       # 音频（wav/flac/ogg 同样支持）
ms3.py export in.mscx out.musicxml  # 未压缩 MusicXML
ms3.py export in.mscx out.mxl       # 压缩 MusicXML
ms3.py export in.mscx out.mscz      # 保存为 MuseScore 工程
```

内部调用：`MuseScore3.exe -c <工作区>/.ms3-cache/config -w -o <out> <in>`。
支持：**PDF、PNG、SVG、MIDI、MP3/WAV/FLAC/OGG、MusicXML、MXL、MSCZ**。
PNG/SVG 多页输出 `<名>-1.png`…；单页自动改名回 `<名>.png`。
`--timeout` 默认 180 秒；`--musescore` 指定程序路径。

## doctor

```powershell
ms3.py doctor [--smoke] [--musescore 路径] [--timeout 120]
```

基础模式只检查 MuseScore 路径/版本、配置目录；`--smoke` 用内置小谱做一次 PDF 冒烟导出
（DSH 沙箱内会卡在共享内存，需要 danger-full-access）。
`ok: true` 表示对应检查通过；`--smoke` 失败时看 `smoke_export.error`。
