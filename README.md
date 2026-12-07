# musescore3-editor

A command-line skill for editing **MuseScore 3** scores (`.mscx` / `.mscz`) from an AI agent or terminal.

It edits the MuseScore 3 XML directly and uses the local MuseScore 3 executable for rendering/export.

## Features

- Inspect scores: `info`, `dump`, `metadata`, `text`
- Create scores: `new` (single staff or piano grand staff), `pickup`
- Notes and rhythm: `compose` (multi-voice at once), `pitch`, `duration`, `transpose`, `lyrics`
- Marks: `tempo`, `keysig`, `timesig`, `dynamic`, `articulation`, `rehearsal`, `barline`
- Ornaments: `grace`, `arpeggio`, `glissando`
- Harmony: `harmony` (chord symbols such as `Dm`, `A7`, `Bb`, `Fmaj7`)
- Structure: `measures`, `layout`, `repeat`, `jump`, `volta`, `tuplet`
- Spanners: `slur`, `spanner list` / `spanner retarget` (slur, tie, hairpin, ottava)
- Voices/staves: `voice`, `move`, `instrument`, `instruments`
- Plugins: `plugins list/show/install/enable/disable/run`
- Quality: `check` (parallel fifths/octaves, voice crossing, range), `validate`
- Export: PDF, PNG, SVG, MIDI, MusicXML, MXL, MSCZ, MP3/WAV/FLAC/OGG via MuseScore

## Requirements

- Python 3.8+ (standard library only)
- MuseScore 3 installed (the tool targets the MuseScore 3 XML format)
- A GUI-capable environment for PDF/audio export (MuseScore runs as a GUI process)

MuseScore path examples:

- Windows: `C:\Program Files (x86)\MuseScore 3\bin\MuseScore3.exe`
- macOS: `/Applications/MuseScore 3.app/Contents/MacOS/mscore`
- Linux: `mscore3`

## Install

```bash
git clone <this-repo>
cd <this-repo>
python scripts/ms3.py doctor
```

If the MuseScore path is not auto-detected, pass `--musescore <path>` to `doctor` / `export`.

## Usage

```bash
# inspect
python scripts/ms3.py info score.mscz
python scripts/ms3.py dump score.mscx --measures 1-8

# create and write
python scripts/ms3.py new out.mscx --title "Demo" --time 4/4 --key C --measures 4
python scripts/ms3.py compose out.mscx --voice 1 --text "C5/4 D5/4 | E5/2" --in-place

# marks / ornaments / harmony
python scripts/ms3.py tempo out.mscx --measure 1 --bpm 120 --in-place
python scripts/ms3.py grace out.mscx --measure 1 --chord 1 --pitch 72 --in-place
python scripts/ms3.py harmony out.mscx --measure 1 --symbol Dm --in-place

# export
python scripts/ms3.py export out.mscx out.pdf
```

See `SKILL.md` and `references/commands.md` for the full command reference.

## Notes

- Works on MuseScore 3 project/XML files; MuseScore 4 uses a different file format.
- On Windows, some sandboxes block the MuseScore GUI process (`OpenMem failed. Err=5`); run exports in an environment that allows GUI processes.
- Output text is forced to UTF-8; on legacy Windows consoles use `chcp 65001` or redirect to a file.

## License

MIT (see `LICENSE`). MuseScore itself is licensed under the GPL; this repository only calls an installed MuseScore executable and does not bundle it.

This project is not affiliated with or endorsed by the MuseScore project.
