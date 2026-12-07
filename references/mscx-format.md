# MuseScore 3 文件格式要点

本工具只处理 MuseScore 3 的 `.mscx`（XML）与 `.mscz`（zip，内含一个 `.mscx`）。
MuseScore 4 使用不同的 XML 结构，不能直接用本工具；4.x 可以打开 3.x 文件，反之不保证。

## 容器

- `.mscx`：纯 XML，根元素 `<museScore version="3.01">`，`<Score>` 下依次是
  metaTag、Part、Staff（内容谱表）。
- `.mscz`：ZIP，含 `META-INF/container.xml`、一个 `<名字>.mscx`、可选 `Thumbnails/thumbnail.png` 和图片。
  重写时保留其它条目、替换 mscx；缩略图会过期，MuseScore 打开后会自行更新。

## 关键结构

```xml
<Score>
  <Division>480</Division>          <!-- 四分音符 = 480 tick -->
  <Style>...</Style>                <!-- 页面、字体等 -->
  <metaTag name="workTitle">标题</metaTag>
  <Part>
    <Staff id="1">                  <!-- 仅 StaffType 等布局信息 -->
    <trackName>Piano</trackName>
    <Instrument>
      <longName>Piano</longName><shortName>Pno.</shortName>
      <instrumentId>keyboard.piano</instrumentId>
      <transposeChromatic>0</transposeChromatic>   <!-- 移调乐器 -->
    </Instrument>
  </Part>
  <Staff id="1">                    <!-- 内容谱表 -->
    <VBox><height>10</height><Text><style>Title</style><text>…</text></Text></VBox>
    <Measure>
      <voice>
        <KeySig><accidental>-3</accidental></KeySig>
        <TimeSig><sigN>4</sigN><sigD>4</sigD></TimeSig>
        <Tempo><tempo>1.5</tempo><followText>1</followText><text>♩ = 90</text></Tempo>
        <Chord><durationType>quarter</durationType><Note><pitch>60</pitch><tpc>14</tpc></Note></Chord>
        <Rest><durationType>measure</durationType><duration>4/4</duration></Rest>
      </voice>
    </Measure>
  </Staff>
</Score>
```

### 要素顺序与位置

- `VBox`/`HBox`/`TBox` 是 **Staff 的直接子元素**，位于小节之前；标题/作曲文本在其中的 `<Text><style>`。
- `<voice>` 内的元素按时间顺序排列；`KeySig`/`TimeSig`/`Tempo` 都是零时值记号，放在小节开头
  （顺序：KeySig → TimeSig → Tempo → 音符/休止）。
- 休止的整小节写作 `<Rest><durationType>measure</durationType><duration>4/4</duration></Rest>`。
- 弱起小节带 `len="3/8"` 属性；新增小节用当时拍号（不是弱起长度）。
- 连音线/延音线/渐强线是 `<Spanner type="Tie|Slur|HairPin">`，带
  `<next><location><measures>k</measures><fractions>…</fractions></location></next>`；
  跨小节编辑时注意别把它们截断。

## 音高与拼写

- `<pitch>` 是 MIDI 音高（C4 = 60），与调号无关。
- `<tpc>` 是音级拼写（tonal pitch class）：C=14、D=16、E=18、F=13、G=15、A=17、B=19，
  升号 +7、降号 −7（B♭=12、E♭=11、A♭=10、D♭=9、G♭=8、C♭=7；F♯=20、C♯=21）。
  由 pitch 反推音级：`pc = (7*(tpc-14)) mod 12`；由 pc 候选拼写：遍历字母±2 变音，
  取“相对当前调号临时记号最少”的一个。移调时脚本按新调号重算，避免重升/重降。
- 调号 `<KeySig><accidental>f</accidental>`：f 为五度数（正=升号，负=降号，±7 内）。
  升号顺序 F C G D A E B；降号顺序 B E A D G C F。

## 连音线与常见记号

- 连音线（Slur）是**成对**的 `<Spanner type="Slur">`：起始和弦上带
  `<next><location><measures>N</measures><fractions>F</fractions></location></next>`，
  结束和弦上带 `prev` 且数值取反。位置单位为全音符分数（`1/16` = 十六分音符）；
  跨小节用 `measures`，同小节只用 `fractions`。三连音内部的位置需要按比例换算，工具直接拒绝。
- 力度 `<Dynamic><subtype>mf</subtype><velocity>80</velocity></Dynamic>` 插在目标和弦之前（同一 tick）。
- 演奏记号在 Chord 内：`<Articulation><subtype>articStaccatoAbove</subtype></Articulation>`，
  使用 SMuFL 名称（`Above/Below` 后缀控制上下）。
- 排演记号 `<RehearsalMark><text>A</text></RehearsalMark>` 放在小节起点的 voice 中。
- 小节线 `<BarLine><subtype>end-repeat</subtype></BarLine>`：`start-repeat / end-repeat / double / end`。
- 倚音是**独立的 `<Chord>`**，插在目标和弦之前，带 `<acciaccatura/>`（斜线）或 `<appoggiatura/>`（无斜线）子元素，
  不属于小节时值（脚本在 tick 计算时会跳过它们）。和弦序号默认不把倚音算进去。
- 琶音记号是 Chord 内的 `<Arpeggio><subtype>0</subtype></Arpeggio>`：0 = 向上，1 = 向下。
- 滑音是挂在 `<Note>` 上的 `<Spanner type="Glissando">`：内含
  `<Glissando><text>gliss.</text><subtype>1</subtype><diagonal>1</diagonal><anchor>3</anchor></Glissando>`
  与 `next` 位置；终点音上只需对称的 `prev` 位置。
- 和弦符号是 `<Harmony><root>tpc</root><name>质量</name></Harmony>`，放在小节起点的 voice 中；
  `name` 用 MuseScore 的代码（`min`、`7`、`min7`、`maj7`、`dim`…），大调三和弦留空。
- 连音组不是容器：第一个和弦前放 `<Tuplet><normalNotes>2</normalNotes><actualNotes>3</actualNotes><baseNote>eighth</baseNote><Number><style>Tuplet</style><text>3</text></Number></Tuplet>`，
  最后一个和弦后放 `<endTuplet/>`；和弦时值按写成时值不变，tick 计算要乘 `normalNotes/actualNotes`。
- 反复记号是 Measure 的子元素：`<startRepeat/>`、`<endRepeat>2</endRepeat>`；不是 BarLine。
- Volta 是 voice 里的 `<Spanner type="Volta">`（`beginText`/`endings` + `next`），终点小节写 `prev`。
- Segno/Fine 是 Measure 里的 `<Marker>`（`style`、`text`、`label`）；D.C./D.S. 是 `<Jump>`（`jumpTo`/`playUntil`）。
- 换行/分页是 Measure 的子元素 `<LayoutBreak><subtype>line|page</subtype></LayoutBreak>`（不能放进 voice）。
- 弱起小节是 `<Measure>` 上的 `len` 属性 + `<irregular>1</irregular>`；MuseScore 也会按实际内容推断长度。

## 换乐器

`Part` 的直接子元素 `<Instrument>` 保存音色与移调：`longName/shortName`、`instrumentId`
（= `instruments.xml` 的 `musicXMLid`）、`transposeChromatic/Diatonic`、音域、`<Channel><program value>`。
换乐器时整块替换，并从 `instruments.xml` 读取定义；多谱表乐器（`<staves>2</staves>`）
或 `<useDrumset>` 谱表不处理。



## 记号范围与声部

- Spanner 的范围由起点元素的 `<next><location>` 记录：`<measures>N</measures>` 表示跨 N 个小节，
  `<fractions>F</fractions>` 是相对起点 tick 的偏移（全音符分数，可负）。计算式：
  `end = start_tick + N 个小节的实际长度 + F`。连音线/延音线在终点还有对称的
  `<prev><location>`（数值取反）；渐强线、8va 只有起点 `next`。
- 延音线（Tie）挂在 `<Note>` 上，起点 `<next>`、终点 `<prev>`；两端音高必须一致。
- 强度/排练记号/和声/速度是 `<voice>` 里的元素，位置由它前面的 Chord/Rest 时值决定；
  移到别的谱表或声部就是把这些元素搬到对应 `<voice>` 的同一 tick 位置。
- 声部是 `<Measure>` 里的多个 `<voice>`；第 2 声部起需要休止填满未被和弦占用的时间。
  把和弦移到另一声部时：源声部用等长休止替换，目标声部按 tick 重建为“休止 + 和弦 + 休止”，
  目标声部里若还有力度等非音符元素，重建会丢内容，所以工具会直接拒绝。


## 编辑安全规则（脚本已实现）

1. 默认不覆盖原文件；`--in-place` 前先复制 `.bak`。
2. 删除谱尾小节前检查 Spanner 是否跨出新的结尾。
3. 改音高时删除该音的 `<Accidental>`，交给 MuseScore 重算临时记号。
4. `validate` 用 tick 累计核对每声部时值（跳过 Tuplet/grace/整小节休止），并检查谱表小节数一致。
5. 连音线写入后用 `validate --render` 或导出 PDF 复核，再交给用户。

## 已知不支持 / 需人工复核

- 通过 XML 新建 8va/渐强线等 Spanner（MuseScore 3 对 8va 的读取有特殊要求，工具只改已有记号的范围）。
- 新建复杂乐谱（多声部、打击乐谱表、连谱号、分谱）。
- 修改和弦标记（`<Harmony>`）随移调一起变调。
- 修改拍号后自动重排既有音符时值。
- 图形化排版微调（手动换行 `LayoutBreak`、间距、连谱号括号）。
- 从 MuseScore 4 的 v4 文件直接编辑（先用 MuseScore 4 另存为 3.x 或 MusicXML 再转）。
