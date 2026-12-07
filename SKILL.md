---
name: musescore3-editor
description: 编辑 MuseScore 3 乐谱文件（.mscx/.mscz）：查看结构、改标题/作曲/调号/拍号/速度、整谱或局部移调、增删小节、改单个音符音高、写歌词与乐器名，并调用本机 MuseScore 3 导出 PDF/PNG/SVG/MIDI/MusicXML。用户提出“在 MuseScore 里改谱/移调/改速度/加歌词/批量改谱/导出乐谱预览”时使用。不适用于 MuseScore 4 的原生 .mscx v4 排版功能，也不用于从零录入复杂乐曲。
---

# 编辑 MuseScore 3 乐谱

用 `scripts/ms3.py` 直接读写 MuseScore 3 的 XML（`.mscx`，或解包后的 `.mscz`），再用本机 MuseScore 3 渲染验证。

## 0. 先确认环境

```powershell
python .dsh/skills/musescore3-editor/scripts/ms3.py doctor          # 路径/版本（沙箱即可）
python .dsh/skills/musescore3-editor/scripts/ms3.py doctor --smoke  # 试导出 PDF（需 Full Access）
```

- 基础 `doctor` 返回 `ok: true` 即找到程序；`--smoke` 才会真正渲染一次，确认导出链路。
- 找不到程序时传 `--musescore "<路径>"`，或设置环境变量 `MSCORE3_PATH`。
- `info` 输出 staff/小节数、调号、拍号、速度、音符与歌词数量；加 `--json` 供程序使用。

## 1. 工作流

1. **读**：`info`（必要时 `dump --staff 1 --measures 1-8` 看音高）。
2. **改**：编辑命令默认写到 `<名字>_edited.<扩展名>`，不动原文件；加 `--in-place` 才覆盖，并自动备份 `<名字>.bak.<扩展名>`。
3. **验**：`validate` 检查小节时值、拍号、调号与谱表一致性；加 `--render` 顺带渲染一次，确认 MuseScore 能解析（渲染同样需要 Full Access）。
4. **导出**：`export` 出 PDF/PNG/SVG/MIDI/MusicXML/mscz，或把编辑结果另存为 `.mscz`。
5. **交付**：把最终文件路径给用户，并提醒在 MuseScore 里复核分页、连音线、歌词对位等排版细节。

## 2. 寻址约定（都是 1 起算）

| 项 | 含义 |
| --- | --- |
| `--staff N` | 第 N 个内容谱表（与 `<Staff id>` 的排列顺序一致，不是 id 编号） |
| `--measure N` | 该谱表 XML 中第 N 个 `<Measure>`；弱起小节算第 1 小节 |
| `--voice V` | 小节内第 V 个 `<voice>`，默认 1 |
| `--chord C` | 该声部内第 C 个 `<Chord>`（休止符不计） |
| `--note M` | 和弦内第 M 个 `<Note>` |

改音符前先用 `dump` 确认目标位置，避免改错音。

## 3. 命令速查

```powershell
S=.dsh/skills/musescore3-editor/scripts/ms3.py
python $S new out.mscx --title "练习" --composer "某人" --time 3/4 --key G --measures 8
python $S new out.mscx --title "小提琴旋律" --instrument violin --time 4/4 --key G --measures 8
python $S compose out.mscx --text "G5/4 A5/4 B5/4 C6/4 | D6/2 C6/4 B5/4" --in-place
python $S info in.mscz
python $S dump in.mscx --staff 1 --measures 1-8
python $S metadata in.mscx --set "workTitle=标题" --set "composer=作曲" --in-place
python $S text in.mscx --style Title --value "新标题" --in-place
python $S tempo in.mscx --measure 2 --bpm 96 [--text "Andante"] --in-place
python $S keysig in.mscx --measure 3 --key C --in-place          # 或 --fifths 0
python $S timesig in.mscx --measure 9 --num 3 --den 4 --in-place
python $S measures in.mscx --add 4 --in-place                   # 或 --remove 2 --force
python $S transpose in.mscx --semitones 2 --in-place            # 或 --staff 1 --measures 1-8
python $S lyrics in.mscx --measure 1 --chord 1 --text "春" --verse 1 --in-place
python $S pitch in.mscx --measure 2 --chord 1 --note 1 --value 72 --in-place
python $S slur in.mscx --from-measure 1 --from-chord 1 --to-measure 2 --to-chord 1 --in-place
python $S dynamic in.mscx --measure 1 --chord 1 --type mf --in-place
python $S articulation in.mscx --measure 2 --chord 1 --type staccato --in-place
python $S grace in.mscx --measure 5 --chord 1 --pitch 74 --type acciaccatura --in-place
python $S arpeggio in.mscx --measure 49 --chord 1 --direction up --in-place
python $S glissando in.mscx --from-measure 5 --from-chord 1 --to-measure 6 --to-chord 1 --in-place
python $S harmony in.mscx --measure 1 --symbol Dm --in-place
python $S harmony in.mscx --measure 2 --symbol A7 --in-place
python $S compose in.mscx --voice 1 --text "C5/4 D5/4" --voice 2 --text "E4/4 F4/4" --in-place
python $S duration in.mscx --measure 1 --chord 1 --value eighth --in-place
python $S layout in.mscx --measure 4 --type line --in-place
python $S repeat in.mscx --measure 8 --type end --count 2 --in-place
python $S jump in.mscx --measure 1 --type segno --in-place
python $S jump in.mscx --measure 4 --type dc --in-place
python $S volta in.mscx --measure 7 --length 1 --text "1." --endings 1 --in-place
python $S pickup in.mscx --beats 1/4 --in-place
python $S tuplet in.mscx --measure 2 --first 1 --last 3 --actual 3 --normal 2 --in-place
python $S check in.mscx --instrument piano
python $S rehearsal in.mscx --measure 3 --text "A" --in-place
python $S barline in.mscx --measure 4 --type end-repeat --at end --in-place
python $S instruments --query clarinet                        # 查 instruments.xml
python $S instrument in.mscx --staff 1 --id bb-clarinet --in-place   # 换乐器（含移调）
python $S instrument in.mscx --staff 1 --long-name "双簧管" --short-name "Ob." --in-place
python $S spanner list in.mscx --type Tie                    # 查看延音线/连音线/渐强线范围
python $S spanner retarget in.mscx --type Tie --measure 1 --chord 3 --note 1 --to-measure 9 --to-chord 4
python $S move in.mscx --kind dynamic --staff 1 --measure 1 --index 1 --to-staff 2 --to-voice 1
python $S voice in.mscx --measure 1 --from-voice 1 --to-voice 2 --chord 1
python $S plugins list                                        # 查看本机插件
python $S plugins install myplugin.qml --scope user           # 安装（需 Full Access）
python $S plugins disable notenames                           # 停用/启用
python $S validate in.mscx --render
python $S export in.mscx out.pdf        # .png/.svg/.mid/.musicxml/.mscz 由扩展名决定
```

`--syllabic single|begin|middle|end` 控制歌词连字符；`--transpose` 用于单音增减半音（`pitch`）。
`slur` 两端都用小节/和弦定位，跨小节、跨谱表行均可；不支持跨越三连音区域。
`grace` 在和弦前加倚音（`--type acciaccatura` 斜线、`appoggiatura` 无斜线），不占时值；`arpeggio` 给和弦加琶音记号（`up/down`）；
`glissando` 在起始音与目标和弦之间画滑音线，两端同样用小节/和弦定位。
`harmony` 在小节起点写和弦符号，`--symbol` 接受 Dm、A7、Bb、Fmaj7、C#dim 等写法。
`compose` 可重复 `--voice N --text "..."` 一次写入多个声部；`duration` 改和弦时值并顺延/回收后面的休止符。
`layout` 写系统/分页换行，`repeat`/`jump`/`volta` 写反复、跳转与 1./2. 房，`pickup` 标记弱起小节，`tuplet` 把一段和弦包成连音组。
`check` 做启发式质检：平行五八度、声部交叉、超音域，有问题时返回非零退出码。
`barline --at start|end` 放置反复/终止线；`dynamic` 支持 ppp–ffff、fp、sfz。
`spanner` 支持 `Slur`、`Tie`、`HairPin`、`Ottava`（8va）等已有记号改范围；`--to-chord/--to-note` 指定新终点。
`move` 把力度、排练记号、和声、速度、演奏法、歌词等记号移到别的谱表/声部；`voice` 把和弦或单个音移到别的声部。

## 3.5 记号范围、声部与插件

- **改已有记号范围**：先 `spanner list` 找到类型与起点小节/和弦；再 `spanner retarget` 指定新终点。
  延音线（Tie）要求终点音高相同；8va/渐强线只改终点位置。范围计算按小节长度与相位换算，
  跨拍号时也能给出正确位置。
- **记号换谱表/声部**：`move --kind ... --index N --to-staff S --to-voice V`，保持原节拍位置；
  目标谱表同一拍必须有和弦才能放演奏法/歌词。
- **声部排列**：`voice` 把整和弦或单个 `<Note>` 移到另一声部；源声部用同长度休止补齐，
  目标声部自动补休止。目标声部若已有力度等其它记号会被拒绝，请先在 MuseScore 清空。
  新音符录入仍建议在 MuseScore 完成。
- **插件**：`plugins list/show` 读取系统与用户插件目录（`<安装目录>/plugins`、
  `%LOCALAPPDATA%\MuseScore\MuseScore3\plugins`）；`install` 复制 .qml；
  `enable/disable` 通过改名为 `.qml.disabled` 生效。`plugins run` 仅适合无交互插件，
  多数插件需要 MuseScore 图形界面（会弹对话框）。
- **限制**：`spanner retarget` 目前只改同谱表、同声部的终点（跨谱表连线请在 MuseScore 调整）；
  8va/渐强线只能改已有记号范围，新建请在 MuseScore 界面完成。

## 3.6 作曲与导出格式

- **新建**：`new --instrument violin` 从本机 `instruments.xml` 取音色/音域/移调；单谱表乐器都可用，
  双谱表乐器（piano）会自动生成大谱表；更多谱表的乐器仍请在 MuseScore 里建。`--key` 接受 C/G/D/F/Bb/Dm/Am…
- **写旋律**：`compose --text "G5/4 A5/4 ... | ..."`，`音高/时值` 记法，`|` 分小节；
  `r/4` 休止、`C4+E4+G4/8` 和弦、`/4.` 附点；不足自动补休止，超出报错。
  之后用 `tempo`/`dynamic`/`rehearsal`/`slur` 加表情，`validate --render` 检查。
- **改已有音符**：`pitch`（单音）、`transpose`（整段/整谱）、`lyrics`、`articulation`。
- **导出格式**（`export` 按扩展名）：**PDF、PNG、SVG、MIDI、MP3/WAV/FLAC/OGG、
  MusicXML、MXL、MSCZ**；PNG 可用 `--dpi`，多页自动加 `-1`、`-2` 后缀。

## 4. 硬性约束

- **移调**只改音高、`tpc` 与调号，**不改和弦标记（Harmony）、歌词、速度**；需要时逐条用 `text`/`metadata` 处理。
- **拍号**只插入记号并把整小节休止的时值刷成新拍号，不重排已有音符的时值；跨拍号的小节需自行保证内容合法，`validate` 会报“时值不符”。
- **连音线**用 `<Spanner type="Slur">` 的 `next/prev` 定位；不要落在三连音内部（命令会拒绝）。
- **换乐器**从本机 MuseScore 的 `instruments.xml` 取定义，会同时改音色（Channel program）、音域、移调与显示名；**多谱表乐器**（如钢琴 2 行谱）与打击乐谱表不支持，需在 MuseScore 界面换。
- 换移调乐器后，MuseScore 默认可能仍按“音乐会音高”显示，是否显示移调谱面由 MuseScore 的 Concert Pitch 开关决定。
- **增删小节**只处理谱尾；删除时若与连音线/延音线等 Spanner 冲突会拒绝，确认无碍再加 `--force`。
- 改音高会删除该音上的强制临时记号（`<Accidental>`），交给 MuseScore 按新调性重算。
- 不要改插件的内置模板或数据库；只操作乐谱文件本身。

## 5. 导出需要 Full Access（本机关键）

MuseScore 3 是 GUI 程序，导出时要在内存中建共享段。**在 DSH 的 workspace-write 沙箱下会弹“OpenMem failed. Err=5”并卡死**；脚本已自动加 `-w`（不开 Start Center）并把配置目录指到工作区 `.ms3-cache/config`，但仍需放宽权限。

- 在 DSH 里导出：用 **danger-full-access** 重跑该条命令（会请求用户审批），例如
  `python $S export in.mscx out.pdf`。
- 或者让用户在**普通 PowerShell**（非 DSH 沙箱）里执行同样的命令。
- 若仍超时：`doctor` 看 `smoke_export`，确认没有残留的 `MuseScore3.exe` 进程；导出用 `--timeout 300` 放宽。
- 导出 PNG/SVG 多页时文件名是 `名字-1.png`、`名字-2.png`…；单页会自动改回 `名字.png`。

## 6. 常见配方

**整体移调并出 PDF**
```powershell
python $S transpose 谱.mscx --semitones -2 --out 谱_降2.mscx
python $S validate 谱_降2.mscx --render
python $S export 谱_降2.mscx 谱_降2.pdf
```

**给旋律配歌词（逐音）**
1. `dump 谱.mscx --measures 1-4` 确认每小节和弦顺序；
2. 对每个目标和弦 `lyrics --measure i --chord j --text "字"`（多段用 `--verse 2`）；
3. `validate --render` 检查对位。

**只给一段移调**
```powershell
python $S transpose 谱.mscx --semitones 3 --staff 1 --measures 1-16 --in-place
```

## 7. 交付前检查

- `validate` 无 issues（warnings 可解释）；
- 至少渲染一次 PDF 或 PNG，检查页数、系统断开、歌词是否错位；
- 给用户：源文件、编辑后文件、导出文件三个路径，并说明改了什么。
