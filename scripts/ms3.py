#!/usr/bin/env python3
"""ms3.py - MuseScore 3 (.mscx/.mscz) score editing toolkit.

Reads MuseScore 3 scores, applies deterministic XML-level edits, and can render
them through the local MuseScore 3 command line (with a workspace-local config
folder so the GUI-subsystem app runs inside the DSH file sandbox).

Run `ms3.py <command> --help` for details on every command.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import shutil
import subprocess
import sys
import time
import zipfile
from fractions import Fraction
from pathlib import Path
import xml.etree.ElementTree as ET

VERSION = "2.0.0"
DEFAULT_TIMEOUT = 180
CONFIG_DIR_NAME = ".ms3-cache"

LETTER_TPC = {"C": 14, "D": 16, "E": 18, "F": 13, "G": 15, "A": 17, "B": 19}
SHARP_ORDER = ["F", "C", "G", "D", "A", "E", "B"]
FLAT_ORDER = ["B", "E", "A", "D", "G", "C", "F"]
KEY_NAMES_MAJOR = {
    0: "C", 1: "G", 2: "D", 3: "A", 4: "E", 5: "B", 6: "F#", 7: "C#",
    -1: "F", -2: "Bb", -3: "Eb", -4: "Ab", -5: "Db", -6: "Gb", -7: "Cb",
}
NAME_TO_FIFTHS = {v: k for k, v in KEY_NAMES_MAJOR.items()}
NAME_TO_FIFTHS.update({
    "C#": 7, "Db": -5, "D#": 9, "Eb": -3, "F#": 6, "Gb": -6, "G#": 8,
    "Ab": -4, "A#": 10, "Bb": -2, "B#": 12, "Cb": -7, "E#": 11, "Fb": -8,
})
MINOR_KEYS = {"Am": 0, "Em": 1, "Bm": 2, "F#m": 3, "C#m": 4, "G#m": 5,
              "D#m": 6, "Dm": -1, "Gm": -2, "Cm": -3, "Fm": -4, "Bbm": -5,
              "Ebm": -6, "Abm": -7}
KEY_INPUT = dict(NAME_TO_FIFTHS)
KEY_INPUT.update(MINOR_KEYS)

DUR_QUARTERS = {
    "longa": 16.0, "breve": 8.0, "whole": 4.0, "half": 2.0, "quarter": 1.0,
    "eighth": 0.5, "16th": 0.25, "32nd": 0.125, "64th": 0.0625,
    "128th": 0.03125, "256th": 0.015625, "512th": 0.0078125,
    "1024th": 0.00390625,
}

WHOLE_FRACTIONS = {
    "longa": Fraction(16), "breve": Fraction(8), "whole": Fraction(1),
    "half": Fraction(1, 2), "quarter": Fraction(1, 4), "eighth": Fraction(1, 8),
    "16th": Fraction(1, 16), "32nd": Fraction(1, 32), "64th": Fraction(1, 64),
    "128th": Fraction(1, 128), "256th": Fraction(1, 256),
    "512th": Fraction(1, 512), "1024th": Fraction(1, 1024),
}

DYNAMIC_VELOCITY = {
    "pppp": 8, "ppp": 16, "pp": 33, "p": 49, "mp": 64, "mf": 80,
    "f": 96, "ff": 112, "fff": 126, "ffff": 127, "fp": 96, "sfz": 112,
}

ARTICULATIONS = {
    "staccato": "articStaccatoAbove",
    "staccatissimo": "articStaccatissimoAbove",
    "accent": "articAccentAbove",
    "tenuto": "articTenutoAbove",
    "marcato": "articMarcatoAbove",
    "portato": "articPortatoAbove",
    "staccato-below": "articStaccatoBelow",
    "accent-below": "articAccentBelow",
    "tenuto-below": "articTenutoBelow",
    "marcato-below": "articMarcatoBelow",
}

BARLINE_TYPES = ("start-repeat", "end-repeat", "double", "end", "dashed", "dotted")


class Ms3Error(Exception):
    pass


def eprint(*args):
    print(*args, file=sys.stderr)


def text_of(el, tag, default=None):
    if el is None:
        return default
    child = el.find(tag)
    if child is None or child.text is None:
        return default
    return child.text


def int_of(el, tag, default=None):
    val = text_of(el, tag)
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def set_text(el, tag, value):
    child = el.find(tag)
    if child is None:
        child = ET.SubElement(el, tag)
    child.text = str(value)
    return child


def remove_children(el, tag):
    for child in list(el):
        if child.tag == tag:
            el.remove(child)


def ensure_parent(el, tag):
    child = el.find(tag)
    if child is None:
        child = ET.SubElement(el, tag)
    return child


class ScoreFile:
    """A parsed MuseScore 3 score, preserving the mscz container when present."""

    def __init__(self, path):
        self.path = Path(path)
        self.kind = "mscz" if self.path.suffix.lower() == ".mscz" else "mscx"
        self.mscx_name = None
        self.entries = []
        if self.kind == "mscz":
            with zipfile.ZipFile(self.path) as zf:
                names = zf.namelist()
                mscx = [n for n in names if n.lower().endswith(".mscx")]
                if not mscx:
                    raise Ms3Error("no .mscx entry inside %s" % self.path)
                self.mscx_name = mscx[0]
                data = zf.read(self.mscx_name)
                for name in names:
                    if name != self.mscx_name and not name.endswith("/"):
                        self.entries.append((name, zf.read(name)))
        else:
            data = self.path.read_bytes()
        self.root = ET.fromstring(data)
        if self.root.tag != "museScore":
            raise Ms3Error("not a MuseScore 3 file (root <%s>)" % self.root.tag)
        self.tree = ET.ElementTree(self.root)

    # -- structure -----------------------------------------------------
    def score(self):
        sc = self.root.find("Score")
        if sc is None:
            raise Ms3Error("missing <Score> element")
        return sc

    def content_staves(self):
        return [s for s in self.score().findall("Staff") if s.find("Measure") is not None]

    def parts(self):
        return self.score().findall("Part")

    def part_of_staff(self, staff_el):
        staff_id = staff_el.get("id")
        for part in self.parts():
            for st in part.findall("Staff"):
                if st.get("id") == staff_id:
                    return part, st
        return None, None

    def staff(self, index):
        staves = self.content_staves()
        if not 1 <= index <= len(staves):
            raise Ms3Error("staff %d out of range 1..%d" % (index, len(staves)))
        return staves[index - 1]

    def measures(self, staff_el):
        return staff_el.findall("Measure")

    def staff_measures(self, index):
        return [m for m in self.measures(self.staff(index)) if m is not None]

    # -- serialization -------------------------------------------------
    def to_bytes(self):
        ET.indent(self.tree, space="  ")
        return ET.tostring(self.root, encoding="utf-8", xml_declaration=True)

    def save(self, out_path):
        out = Path(out_path)
        data = self.to_bytes()
        if out.suffix.lower() == ".mscz":
            name = self.mscx_name or (out.stem + ".mscx")
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
                zf.writestr(name, data)
                for entry_name, payload in self.entries:
                    zf.writestr(entry_name, payload)
        else:
            out.write_bytes(data)


# -- score queries -----------------------------------------------------------

def key_alter(letter, fifths):
    if fifths > 0 and letter in SHARP_ORDER[: max(0, min(7, fifths))]:
        return 1
    if fifths < 0 and letter in FLAT_ORDER[: max(0, min(7, -fifths))]:
        return -1
    return 0


def pc_of_tpc(tpc):
    return (7 * (tpc - 14)) % 12


def spell_tpc(pc, fifths):
    """Pick the tpc whose key-relative accidental count is smallest."""
    best = None
    for letter, base in LETTER_TPC.items():
        for alter in (-2, -1, 0, 1, 2):
            tpc = base + 7 * alter
            if pc_of_tpc(tpc) != pc:
                continue
            shown = alter - key_alter(letter, fifths)
            score = (abs(shown), abs(alter))
            sign_pref = 0
            if shown < 0 and fifths < 0:
                sign_pref = -1
            elif shown > 0 and fifths > 0:
                sign_pref = 1
            if best is None or (score, sign_pref) < best[0]:
                best = ((score, sign_pref), tpc)
    return best[1] if best else 14 + 7 * ((pc * 7) % 12)


def timesig_at(staff_el, idx):
    sig = (4, 4)
    for measure in staff_el.findall("Measure")[: idx + 1]:
        for voice in measure.findall("voice"):
            ts = voice.find("TimeSig")
            if ts is not None:
                sig = (int_of(ts, "sigN", sig[0]) or sig[0], int_of(ts, "sigD", sig[1]) or sig[1])
    return sig


def keysig_at(staff_el, idx):
    val = 0
    for measure in staff_el.findall("Measure")[: idx + 1]:
        for voice in measure.findall("voice"):
            ks = voice.find("KeySig")
            if ks is not None:
                val = int_of(ks, "accidental", 0) or 0
    return val


def measure_quarters(measure, sig):
    length = measure.get("len")
    if length and "/" in length:
        n, d = length.split("/")
        return 4.0 * int(n) / int(d)
    return 4.0 * sig[0] / sig[1]


def element_quarters(el):
    dt = text_of(el, "durationType")
    if dt == "measure":
        duration = text_of(el, "duration")
        if duration and "/" in duration:
            n, d = duration.split("/")
            return 4.0 * int(n) / int(d)
        return None
    base = DUR_QUARTERS.get(dt)
    if base is None:
        return None
    dots = int_of(el, "dots", 0) or 0
    base *= 2.0 - 2.0 ** (-dots)
    return base


def voice_quarters(voice):
    total = 0.0
    for el in voice:
        if el.tag in ("Chord", "Rest") and el.find("grace") is None and not is_grace_chord(el):
            total += element_quarters(el) or 0.0
    return total


def insert_at_measure_start(measure, element, after=("KeySig", "TimeSig", "Tempo"),
                            voice_index=1):
    voices = measure.findall("voice")
    if 1 <= voice_index <= len(voices):
        voice = voices[voice_index - 1]
    else:
        voice = measure.find("voice")
    if voice is None:
        voice = ET.SubElement(measure, "voice")
    pos = 0
    for i, child in enumerate(list(voice)):
        if child.tag in after:
            pos = i + 1
    voice.insert(pos, element)
    return voice


def chord_elements(measure, voice_index=1):
    voices = measure.findall("voice")
    if not 1 <= voice_index <= len(voices):
        raise Ms3Error("voice %d out of range 1..%d" % (voice_index, len(voices)))
    return [el for el in voices[voice_index - 1]
            if el.tag == "Chord" and not is_grace_chord(el)]


GRACE_MARKERS = ("grace", "acciaccatura", "appoggiatura", "grace16", "grace32",
                 "grace8after", "grace16after", "grace32after")


def is_grace_chord(el):
    """True for a zero-time grace chord attached to the following chord."""
    return any(el.find(tag) is not None for tag in GRACE_MARKERS)


def element_whole(el):
    """Duration of a Chord/Rest in whole-note fractions (1 == whole note)."""
    duration_type = text_of(el, "durationType")
    if duration_type == "measure":
        duration = text_of(el, "duration")
        if duration and "/" in duration:
            num, den = duration.split("/")
            return Fraction(int(num), int(den))
        return None
    base = WHOLE_FRACTIONS.get(duration_type)
    if base is None:
        return None
    dots = int_of(el, "dots", 0) or 0
    return base * Fraction(2 ** (dots + 1) - 1, 2 ** dots)


def measure_length_whole(measure, sig):
    length = measure.get("len")
    if length and "/" in length:
        num, den = length.split("/")
        return Fraction(int(num), int(den))
    return Fraction(sig[0], sig[1])


def measure_start_whole(staff_el, idx):
    total = Fraction(0)
    measures = staff_el.findall("Measure")
    for i in range(idx):
        total += measure_length_whole(measures[i], timesig_at(staff_el, i))
    return total


def voice_offset_whole(voice, stop_element=None):
    """Tick of stop_element inside a voice, honouring tuplet scaling."""
    total = Fraction(0)
    stack = []
    for el in voice:
        if el is stop_element:
            break
        if el.tag == "Tuplet":
            normal = int_of(el, "normalNotes", 1) or 1
            actual = int_of(el, "actualNotes", 1) or 1
            stack.append(Fraction(normal, actual))
            continue
        if el.tag == "endTuplet":
            if stack:
                stack.pop()
            continue
        if el.tag in ("Chord", "Rest") and not is_grace_chord(el):
            part = element_whole(el)
            if part is not None:
                factor = Fraction(1)
                for ratio in stack:
                    factor *= ratio
                total += part * factor
    return total


def chord_offset_whole(measure, chord, voice_index=1):
    voices = measure.findall("voice")
    return voice_offset_whole(voices[voice_index - 1], chord)


def append_location(spanner, tag, measures, fractions):
    node = ET.SubElement(spanner, tag)
    location = ET.SubElement(node, "location")
    if measures:
        set_text(location, "measures", measures)
    if fractions:
        set_text(location, "fractions", "%d/%d" % (fractions.numerator,
                                                  fractions.denominator))
    return node


def insert_before_notes(chord, element):
    for i, child in enumerate(list(chord)):
        if child.tag == "Note":
            chord.insert(i, element)
            return
    chord.append(element)


def make_measure_rest(length_text):
    measure = ET.Element("Measure")
    voice = ET.SubElement(measure, "voice")
    rest = ET.SubElement(voice, "Rest")
    set_text(rest, "durationType", "measure")
    set_text(rest, "duration", length_text)
    return measure


# -- MuseScore 3 runner -------------------------------------------------------

def default_config_dir():
    override = os.environ.get("MS3_CONFIG_DIR")
    if override:
        return Path(override)
    return Path.cwd() / CONFIG_DIR_NAME / "config"


def find_musescore(explicit=None):
    candidates = []
    if explicit:
        candidates.append(explicit)
    env = os.environ.get("MSCORE3_PATH")
    if env:
        candidates.append(env)
    candidates.extend([
        r"C:\Program Files (x86)\MuseScore 3\bin\MuseScore3.exe",
        r"C:\Program Files\MuseScore 3\bin\MuseScore3.exe",
        os.path.expandvars(r"%LOCALAPPDATA%\Programs\MuseScore 3\bin\MuseScore3.exe"),
        "/usr/bin/mscore3",
        "/usr/bin/mscore",
        "/Applications/MuseScore 3.app/Contents/MacOS/mscore",
    ])
    for name in ("MuseScore3", "mscore3", "mscore"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for cand in candidates:
        if cand and Path(cand).exists():
            return Path(cand)
    raise Ms3Error("MuseScore 3 executable not found; set MSCORE3_PATH")


def run_musescore(argv, timeout):
    try:
        proc = subprocess.run(argv, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Ms3Error(
            "MuseScore timed out after %ss. It either waits on a modal dialog or the "
            "GUI start is blocked. Check `ms3.py doctor`, and pass -w (done by this tool)."
            % timeout)
    except OSError as exc:
        raise Ms3Error("cannot start MuseScore: %s" % exc)
    if proc.returncode != 0:
        err = (proc.stderr or b"").decode("utf-8", "replace").strip()
        if err:
            eprint(err[-1000:])
    return proc.returncode


def _page_candidates(out):
    stem = out.with_suffix("")
    return sorted(stem.parent.glob(stem.name + "-*" + out.suffix))


def export_score(src, out, fmt=None, dpi=None, timeout=DEFAULT_TIMEOUT,
                 musescore=None, config=None):
    src = Path(src).resolve()
    out = Path(out).resolve()
    fmt = (fmt or out.suffix.lstrip(".")).lower()
    if not src.is_file():
        raise Ms3Error("input not found: %s" % src)
    ms = find_musescore(musescore)
    cfg = Path(config) if config else default_config_dir()
    cfg.mkdir(parents=True, exist_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    for stale in [out] + _page_candidates(out):
        if stale.exists():
            stale.unlink()
    argv = [str(ms), "-c", str(cfg), "-w"]
    if fmt == "png" and dpi:
        argv += ["-r", str(int(dpi))]
    argv += ["-o", str(out), str(src)]
    rc = run_musescore(argv, timeout)
    if rc != 0:
        raise Ms3Error(
            "MuseScore export failed (exit %d). Run `ms3.py doctor` for diagnostics." % rc)
    produced = [out] if out.exists() else _page_candidates(out)
    produced = [p for p in produced if p.exists()]
    if not produced:
        raise Ms3Error("MuseScore exited 0 but produced no %s output (%s)" % (fmt, out))
    if len(produced) == 1 and produced[0] == out.with_suffix("").parent / (
            out.with_suffix("").name + "-1" + out.suffix):
        produced[0].rename(out)
        produced = [out]
    return [str(p) for p in produced]


def normalize_fifths(fifths):
    while fifths > 6:
        fifths -= 12
    while fifths < -6:
        fifths += 12
    return fifths


# -- commands: create / inspect ----------------------------------------------

SMOKE_MSCX = """<?xml version="1.0" encoding="UTF-8"?>
<museScore version="3.01">
  <programVersion>3.6.2</programVersion>
  <programRevision>3224f34</programRevision>
  <Score>
    <LayerTag id="0" tag="default"></LayerTag>
    <currentLayer>0</currentLayer>
    <Division>480</Division>
    <Style></Style>
    <Part>
      <Staff id="1">
        <StaffType group="pitched"><name>stdNormal</name></StaffType>
        <trackName>Piano</trackName>
        <Instrument>
          <longName>Piano</longName>
          <shortName>Pno.</shortName>
          <trackName>Piano</trackName>
          <instrumentId>keyboard.piano</instrumentId>
        </Instrument>
      </Staff>
    </Part>
    <Staff id="1">
      <Measure>
        <voice>
          <KeySig><accidental>0</accidental></KeySig>
          <TimeSig><sigN>4</sigN><sigD>4</sigD></TimeSig>
          <Rest><durationType>measure</durationType><duration>4/4</duration></Rest>
        </voice>
      </Measure>
    </Staff>
  </Score>
</museScore>
"""


def write_score_xml(root, out_path, entries=None, mscx_name=None):
    out = Path(out_path)
    ET.indent(ET.ElementTree(root), space="  ")
    data = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    if out.suffix.lower() == ".mscz":
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr(mscx_name or (out.stem + ".mscx"), data)
            for name, payload in entries or []:
                zf.writestr(name, payload)
    else:
        out.write_bytes(data)


def cmd_new(args):
    if args.key and args.key not in KEY_INPUT:
        raise Ms3Error("unknown key %r (use e.g. C, G, D, F, Bb, Eb, Dm)" % args.key)
    key = KEY_INPUT.get(args.key, 0) if args.key else 0
    if not (1 <= args.measures <= 500):
        raise Ms3Error("--measures must be 1..500")
    if not re.fullmatch(r"\d+/\d+", args.time or ""):
        raise Ms3Error("--time must look like 4/4 or 3/4")
    root = ET.fromstring(SMOKE_MSCX)
    score = root.find("Score")
    title = args.title or ""
    if title:
        meta = ET.Element("metaTag")
        meta.set("name", "workTitle")
        meta.text = title
        style = score.find("Style")
        score.insert(list(score).index(style) + 1, meta)
    if args.composer:
        composer_meta = ET.Element("metaTag")
        composer_meta.set("name", "composer")
        composer_meta.text = args.composer
        style = score.find("Style")
        score.insert(list(score).index(style) + 1, composer_meta)
    content_staff = score.findall("Staff")[0]
    if title:
        box = ET.Element("VBox")
        set_text(box, "height", 10)
        text = ET.SubElement(box, "Text")
        set_text(text, "style", "Title")
        set_text(text, "text", title)
        if args.composer:
            text2 = ET.SubElement(box, "Text")
            set_text(text2, "style", "Composer")
            set_text(text2, "text", args.composer)
        content_staff.insert(0, box)
    first = content_staff.find("Measure")
    voice = first.find("voice")
    voice.find("KeySig").find("accidental").text = str(key)
    sig_n, sig_d = args.time.split("/")
    ts = voice.find("TimeSig")
    ts.find("sigN").text = sig_n
    ts.find("sigD").text = sig_d
    voice.find("Rest").find("duration").text = args.time
    for _ in range(args.measures - 1):
        content_staff.append(make_measure_rest(args.time))
    instrument_label = "keyboard.piano"
    instrument_id = getattr(args, "instrument", None)
    staff_count = 1
    if instrument_id:
        definition = find_instrument_definition(instrument_id,
                                                getattr(args, "musescore", None))
        staff_count = int_of(definition, "staves", 1) or 1
        if staff_count > 2:
            raise Ms3Error("only 1- and 2-staff instruments are supported by `new`")
        instrument_el = build_instrument_element(definition, allow_multi=True)
        part = score.find("Part")
        old = part.find("Instrument")
        if old is not None:
            position = list(part).index(old)
            part.remove(old)
            part.insert(position, instrument_el)
        else:
            part.append(instrument_el)
        instrument_label = text_of(instrument_el, "instrumentId", "")
        name = text_of(instrument_el, "longName", "")
        set_text(part, "trackName", name)
        part_staff = part.find("Staff")
        if part_staff is not None:
            set_text(part_staff, "trackName", name)
    if staff_count > 1:
        part = score.find("Part")
        first_part_staff = part.find("Staff")
        second_part_staff = copy.deepcopy(first_part_staff)
        second_part_staff.set("id", "2")
        default_clef = ET.SubElement(second_part_staff, "defaultClef")
        default_clef.text = "F"
        part.insert(list(part).index(first_part_staff) + 1, second_part_staff)
        bracket = ET.SubElement(first_part_staff, "bracket")
        bracket.set("type", "1")
        bracket.set("span", "2")
        bracket.set("col", "0")
        second_content = ET.Element("Staff", {"id": "2"})
        for measure in content_staff.findall("Measure"):
            second_content.append(copy.deepcopy(measure))
        score.insert(list(score).index(content_staff) + 1, second_content)
    out = Path(args.out)
    write_score_xml(root, out)
    payload = {"file": str(out), "measures": args.measures, "time": args.time,
               "key": args.key or "C", "instrument": instrument_label}
    print(json.dumps(payload, ensure_ascii=False))
    return payload


# -- commands: compose (note entry) ------------------------------------------

DURATION_NAMES = {
    Fraction(1, 1): "whole", Fraction(1, 2): "half", Fraction(1, 4): "quarter",
    Fraction(1, 8): "eighth", Fraction(1, 16): "16th", Fraction(1, 32): "32nd",
    Fraction(1, 64): "64th",
}
PITCH_TOKEN = re.compile(r"^([A-Ga-g])([#b]{0,2})(-?\d+)$")
NOTE_LETTERS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}


def parse_pitch_token(token):
    if token.isdigit():
        return int(token)
    match = PITCH_TOKEN.match(token)
    if not match:
        raise Ms3Error("bad pitch %r (use C4, F#5, Bb3 or a MIDI number)" % token)
    letter, accidental, octave = match.group(1).upper(), match.group(2), int(match.group(3))
    delta = accidental.count("#") - accidental.count("b")
    return 12 * (octave + 1) + NOTE_LETTERS[letter] + delta


def parse_note_duration(token):
    dots = 0
    while token.endswith("."):
        dots += 1
        token = token[:-1]
    if not token.isdigit():
        raise Ms3Error("bad duration %r (use 1/2/4/8/16/32/64 with optional dots)" % token)
    denominator = int(token)
    if denominator not in (1, 2, 4, 8, 16, 32, 64):
        raise Ms3Error("duration denominator %d is not supported" % denominator)
    return Fraction(1, denominator), dots


def make_pitched_chord(pitches, unit, dots, fifths):
    chord = ET.Element("Chord")
    set_text(chord, "durationType", DURATION_NAMES[unit])
    if dots:
        set_text(chord, "dots", dots)
    for pitch in pitches:
        note = ET.SubElement(chord, "Note")
        set_text(note, "pitch", pitch)
        set_text(note, "tpc", spell_tpc(pitch % 12, fifths))
    return chord


def make_rest_with_dots(unit, dots):
    rest = ET.Element("Rest")
    set_text(rest, "durationType", DURATION_NAMES[unit])
    if dots:
        set_text(rest, "dots", dots)
    return rest


def _compose_voice(staff, voice_index, start, text):
    measures = staff.findall("Measure")
    groups = [group.strip() for group in text.split("|")]
    for offset, group in enumerate(groups):
        measure_index = start - 1 + offset
        if measure_index >= len(measures):
            raise Ms3Error("score has only %d measures (writing measure %d)"
                           % (len(measures), measure_index + 1))
        measure = measures[measure_index]
        voices = measure.findall("voice")
        while len(voices) < voice_index:
            ET.SubElement(measure, "voice")
            voices = measure.findall("voice")
        voice = voices[voice_index - 1]
        fifths = keysig_at(staff, measure_index)
        elements = []
        total = Fraction(0)
        for token in group.split():
            if "/" not in token:
                raise Ms3Error("token %r needs a /duration, e.g. C5/4" % token)
            pitch_part, duration_part = token.rsplit("/", 1)
            unit, dots = parse_note_duration(duration_part)
            value = unit * Fraction(2 ** (dots + 1) - 1, 2 ** dots)
            if pitch_part.lower() == "r":
                element = make_rest_with_dots(unit, dots)
            else:
                pitches = [parse_pitch_token(p.strip())
                           for p in pitch_part.split("+")]
                element = make_pitched_chord(pitches, unit, dots, fifths)
            elements.append(element)
            total += value
        measure_length = measure_length_whole(measure, timesig_at(staff, measure_index))
        if total > measure_length:
            raise Ms3Error("measure %d overfull: %s > %s"
                           % (measure_index + 1, total, measure_length))
        if total < measure_length:
            for value in rest_sequence(measure_length - total):
                elements.append(make_rest_element(value))
        keep_start = [c for c in voice if c.tag not in
                      ("Chord", "Rest", "Beam", "Tuplet", "BarLine", "LayoutBreak")]
        keep_end = [c for c in voice if c.tag in ("BarLine", "LayoutBreak")]
        for child in list(voice):
            voice.remove(child)
        for child in keep_start:
            voice.append(child)
        for element in elements:
            voice.append(element)
        for child in keep_end:
            voice.append(child)
    return len(groups)


def cmd_compose(args):
    sf = load_score(args)
    staff = sf.staff(args.staff)
    voices = args.voice if isinstance(args.voice, list) else [1]
    texts = args.text if isinstance(args.text, list) else [args.text]
    if len(voices) == 1 and len(texts) > 1:
        voices = voices * len(texts)
    if len(voices) != len(texts):
        raise Ms3Error("compose needs one --voice per --text (got %d voices, %d texts)"
                       % (len(voices), len(texts)))
    count = 0
    for voice_index, text in zip(voices, texts):
        count = _compose_voice(staff, voice_index, args.measure, text)
    out = finish(sf, args)
    return edit_result(args, out, measures=count, staff=args.staff,
                       voices=voices)


# -- commands: inspect -------------------------------------------------------

PITCH_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def pitch_name(midi):
    if midi is None:
        return "?"
    return "%s%d" % (PITCH_NAMES[midi % 12], midi // 12 - 1)


def score_summary(sf):
    sc = sf.score()
    meta = {}
    for tag in sc.findall("metaTag"):
        meta[tag.get("name")] = tag.text or ""
    parts = []
    for part in sf.parts():
        inst = part.find("Instrument")
        for st in part.findall("Staff"):
            if inst is None:
                inst = st.find("Instrument")
            parts.append({
                "staffId": st.get("id"),
                "longName": text_of(inst, "longName", ""),
                "shortName": text_of(inst, "shortName", ""),
                "trackName": text_of(inst, "trackName", ""),
                "instrumentId": text_of(inst, "instrumentId", ""),
                "transposeChromatic": int_of(inst, "transposeChromatic", 0) or 0,
            })
    staves = sf.content_staves()
    counts = [len(st.findall("Measure")) for st in staves]
    time_sigs, key_sigs, tempos = [], [], []
    if staves:
        first = staves[0]
        measures = first.findall("Measure")
        last_sig = None
        last_key = None
        for mi, m in enumerate(measures, 1):
            for voice in m.findall("voice"):
                ts = voice.find("TimeSig")
                if ts is not None:
                    sig = "%s/%s" % (text_of(ts, "sigN", "?"), text_of(ts, "sigD", "?"))
                    if sig != last_sig:
                        time_sigs.append({"measure": mi, "signature": sig})
                        last_sig = sig
                ks = voice.find("KeySig")
                if ks is not None:
                    fifths = int_of(ks, "accidental", 0) or 0
                    if fifths != last_key:
                        key_sigs.append({"measure": mi, "fifths": fifths,
                                         "name": KEY_NAMES_MAJOR.get(fifths, "?")})
                        last_key = fifths
                for tempo in voice.findall("Tempo"):
                    value = text_of(tempo, "tempo")
                    try:
                        bpm = round(float(value) * 60.0, 3) if value else None
                    except ValueError:
                        bpm = None
                    tempos.append({"measure": mi, "bpm": bpm,
                                   "text": text_of(tempo, "text", "")})
    note_count = 0
    chord_count = 0
    lyric_count = 0
    for st in staves:
        for m in st.findall("Measure"):
            for voice in m.findall("voice"):
                for el in voice:
                    if el.tag == "Chord":
                        chord_count += 1
                        note_count += len(el.findall("Note"))
                        lyric_count += len(el.findall("Lyrics"))
    return {
        "file": str(sf.path),
        "format": sf.kind,
        "mscx_name": sf.mscx_name,
        "museScoreVersion": sf.root.get("version"),
        "programVersion": text_of(sf.root, "programVersion", ""),
        "title": meta.get("workTitle", ""),
        "composer": meta.get("composer", ""),
        "subtitle": meta.get("subtitle", ""),
        "lyricist": meta.get("lyricist", ""),
        "metaTags": meta,
        "parts": parts,
        "staffCount": len(staves),
        "measureCounts": counts,
        "timeSignatures": time_sigs,
        "keySignatures": key_sigs,
        "tempos": tempos,
        "chordCount": chord_count,
        "noteCount": note_count,
        "lyricCount": lyric_count,
    }


def cmd_info(args):
    sf = load_score(args)
    data = score_summary(sf)
    if args.json:
        print(json.dumps(data, ensure_ascii=False, indent=2))
    else:
        print("file        : %s (%s)" % (data["file"], data["format"]))
        print("title       : %s" % data["title"])
        print("composer    : %s  subtitle: %s" % (data["composer"], data["subtitle"]))
        print("staves      : %d   measures: %s" % (data["staffCount"], data["measureCounts"]))
        for part in data["parts"]:
            print("  staff %-2s %-22s %-24s transpose=%s" % (
                part["staffId"], part["longName"], part["instrumentId"],
                part["transposeChromatic"]))
        print("time sigs   : %s" % data["timeSignatures"])
        print("key sigs    : %s" % data["keySignatures"])
        print("tempos      : %s" % data["tempos"])
        print("chords/notes: %d/%d  lyrics=%d" % (
            data["chordCount"], data["noteCount"], data["lyricCount"]))


def parse_measure_range(text, count):
    if not text:
        return set(range(1, count + 1))
    result = set()
    for chunk in text.split(","):
        chunk = chunk.strip()
        if not chunk:
            continue
        if "-" in chunk:
            lo, hi = chunk.split("-", 1)
            lo, hi = int(lo), int(hi)
        else:
            lo = hi = int(chunk)
        if lo < 1 or hi > count or lo > hi:
            raise Ms3Error("measure range %r out of 1..%d" % (text, count))
        result.update(range(lo, hi + 1))
    return result


def cmd_dump(args):
    sf = load_score(args)
    staves = [args.staff] if args.staff else list(range(1, len(sf.content_staves()) + 1))
    lines = []
    for idx in staves:
        st = sf.staff(idx)
        measures = st.findall("Measure")
        wanted = parse_measure_range(args.measures, len(measures))
        lines.append("staff %d: %d measures" % (idx, len(measures)))
        for mi, m in enumerate(measures, 1):
            if mi not in wanted:
                continue
            voices = m.findall("voice")
            tokens = []
            for el in voices[0] if voices else []:
                if el.tag == "Rest":
                    tokens.append("r")
                elif el.tag == "Chord":
                    notes = el.findall("Note")
                    names = [pitch_name(int_of(n, "pitch")) for n in notes]
                    dur = text_of(el, "durationType", "")
                    tokens.append("+".join(names) + (":%s" % dur if dur else ""))
            lines.append("  m%-3d %s" % (mi, " ".join(tokens)))
    print("\n".join(lines))


# -- commands: edit ----------------------------------------------------------

def load_score(args):
    try:
        return ScoreFile(args.file)
    except (zipfile.BadZipFile, ET.ParseError) as exc:
        raise Ms3Error("cannot read %s: %s" % (args.file, exc))


def resolve_out(args):
    src = Path(args.file)
    if getattr(args, "out", None):
        return Path(args.out)
    return src.with_name(src.stem + "_edited" + src.suffix)


def finish(score, args):
    out = resolve_out(args)
    if getattr(args, "in_place", False):
        src = Path(args.file)
        backup = src.with_name(src.stem + ".bak" + src.suffix)
        shutil.copyfile(src, backup)
        out = src
    score.save(out)
    return out


def edit_result(args, out, **extra):
    payload = {"file": str(args.file), "output": str(out)}
    payload.update(extra)
    print(json.dumps(payload, ensure_ascii=False))
    return payload


def cmd_metadata(args):
    sf = load_score(args)
    sc = sf.score()
    tags = {m.get("name"): m for m in sc.findall("metaTag")}
    if args.set:
        changed = {}
        for pair in args.set:
            if "=" not in pair:
                raise Ms3Error("--set expects key=value, got %r" % pair)
            key, value = pair.split("=", 1)
            node = tags.get(key)
            if node is None:
                node = ET.SubElement(sc, "metaTag")
                node.set("name", key)
                tags[key] = node
            node.text = value
            changed[key] = value
        out = finish(sf, args)
        return edit_result(args, out, changed=changed)
    print(json.dumps({m.get("name"): (m.text or "") for m in sc.findall("metaTag")},
                     ensure_ascii=False, indent=2))
    return {}


VBOX_STYLES = ("Title", "Subtitle", "Composer", "Lyricist", "Copyright", "Poet",
               "Translator", "Instrument Name", "movement")


def cmd_text(args):
    if args.style not in VBOX_STYLES:
        raise Ms3Error("--style must be one of %s" % (VBOX_STYLES,))
    sf = load_score(args)
    staves = [args.staff] if args.staff else list(range(1, len(sf.content_staves()) + 1))
    updated = 0
    for idx in staves:
        staff = sf.staff(idx)
        for frame in staff:
            if frame.tag not in ("VBox", "HBox", "TBox"):
                continue
            for text in frame.findall("Text"):
                if text_of(text, "style") == args.style:
                    set_text(text, "text", args.value)
                    updated += 1
    if not updated:
        raise Ms3Error("no text frame with style %r found" % args.style)
    out = finish(sf, args)
    return edit_result(args, out, style=args.style, value=args.value, updated=updated)


def cmd_tempo(args):
    if not 20 <= args.bpm <= 400:
        raise Ms3Error("--bpm must be 20..400")
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    for voice in measure.findall("voice"):
        remove_children(voice, "Tempo")
    tempo = ET.Element("Tempo")
    set_text(tempo, "tempo", round(args.bpm / 60.0, 6))
    set_text(tempo, "followText", 1)
    set_text(tempo, "text", args.text or ("\u2669 = %d" % args.bpm))
    insert_at_measure_start(measure, tempo)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, bpm=args.bpm)


def cmd_keysig(args):
    if args.key:
        if args.key not in KEY_INPUT:
            raise Ms3Error("unknown key %r" % args.key)
        fifths = KEY_INPUT[args.key]
    else:
        fifths = args.fifths
    if not -7 <= fifths <= 7:
        raise Ms3Error("fifths must be -7..7")
    sf = load_score(args)
    staves = [args.staff] if args.staff else list(range(1, len(sf.content_staves()) + 1))
    for idx in staves:
        st = sf.staff(idx)
        measures = sf.measures(st)
        if not 1 <= args.measure <= len(measures):
            raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
        measure = measures[args.measure - 1]
        voice = measure.find("voice")
        if voice is None:
            voice = ET.SubElement(measure, "voice")
        remove_children(voice, "KeySig")
        key = ET.Element("KeySig")
        set_text(key, "accidental", fifths)
        voice.insert(0, key)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, fifths=fifths,
                       name=KEY_NAMES_MAJOR.get(fifths, "?"))


def cmd_timesig(args):
    if not (1 <= args.num <= 32 and 1 <= args.den <= 32):
        raise Ms3Error("time signature out of range")
    sf = load_score(args)
    staves = [args.staff] if args.staff else list(range(1, len(sf.content_staves()) + 1))
    for idx in staves:
        st = sf.staff(idx)
        measures = sf.measures(st)
        if not 1 <= args.measure <= len(measures):
            raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
        measure = measures[args.measure - 1]
        voice = measure.find("voice")
        if voice is None:
            voice = ET.SubElement(measure, "voice")
        remove_children(voice, "TimeSig")
        sig = ET.Element("TimeSig")
        set_text(sig, "sigN", args.num)
        set_text(sig, "sigD", args.den)
        insert_at_measure_start(measure, sig, after=("KeySig",))
        first_index = args.measure - 1
        for later in measures[first_index:]:
            current = timesig_at(st, measures.index(later))
            length = "%d/%d" % current
            for voice in later.findall("voice"):
                for rest in voice.findall("Rest"):
                    if text_of(rest, "durationType") == "measure":
                        set_text(rest, "duration", length)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure,
                       signature="%d/%d" % (args.num, args.den))


def cmd_measures(args):
    if bool(args.add) == bool(args.remove):
        raise Ms3Error("pass exactly one of --add N or --remove N")
    sf = load_score(args)
    staves = sf.content_staves()
    warnings = []
    if args.add:
        for st in staves:
            measures = st.findall("Measure")
            sig = timesig_at(st, len(measures) - 1)
            length = "%d/%d" % sig
            last = measures[-1]
            new_last = None
            for _ in range(args.add):
                new_last = make_measure_rest(length)
                st.append(new_last)
            if last is not None and last.find("BarLine") is not None:
                warnings.append("last measure had an explicit BarLine element; review the ending")
    if args.remove:
        n = args.remove
        for st in staves:
            measures = st.findall("Measure")
            if n >= len(measures):
                raise Ms3Error("cannot remove %d measures from a %d-measure staff"
                               % (n, len(measures)))
        keep = min(len(st.findall("Measure")) for st in staves) - n
        conflicts = spanner_conflicts(sf, keep)
        if conflicts and not args.force:
            raise Ms3Error("removing measures would break %d spanner(s); pass --force "
                           "(e.g. %s)" % (len(conflicts), conflicts[0]))
        for st in staves:
            for measure in st.findall("Measure")[-n:]:
                st.remove(measure)
    out = finish(sf, args)
    return edit_result(args, out, added=args.add, removed=args.remove,
                       warnings=warnings)


def spanner_conflicts(sf, keep):
    conflicts = []
    for st in sf.content_staves():
        for mi, measure in enumerate(st.findall("Measure"), 1):
            if mi > keep:
                continue
            for spanner in measure.iter("Spanner"):
                span = 0
                nxt = spanner.find("next")
                if nxt is not None:
                    loc = nxt.find("location")
                    span = int_of(loc, "measures", 0) or 0
                if mi + span >= keep:
                    conflicts.append("staff %s measure %d (%s)"
                                     % (st.get("id"), mi, spanner.get("type", "")))
    return conflicts


def cmd_transpose(args):
    if args.semitones == 0:
        raise Ms3Error("--semitones must be non-zero")
    if abs(args.semitones) > 48:
        raise Ms3Error("--semitones must be within +/-48")
    sf = load_score(args)
    staves = sf.content_staves()
    targets = [args.staff] if args.staff else list(range(1, len(staves) + 1))
    shift = 7 * args.semitones
    changed = 0
    for idx in targets:
        st = sf.staff(idx)
        measures = st.findall("Measure")
        wanted = parse_measure_range(args.measures, len(measures))
        if args.staff is None and args.measures is None:
            for measure in measures:
                for voice in measure.findall("voice"):
                    for key in voice.findall("KeySig"):
                        fifths = int_of(key, "accidental", 0) or 0
                        set_text(key, "accidental", normalize_fifths(fifths + shift))
        for mi, measure in enumerate(measures, 1):
            if mi not in wanted:
                continue
            fifths = keysig_at(st, mi - 1)
            for note in measure.iter("Note"):
                pitch = int_of(note, "pitch")
                if pitch is None:
                    continue
                new_pitch = pitch + args.semitones
                if not 0 <= new_pitch <= 127:
                    raise Ms3Error("transposition leaves MIDI range at staff %d measure %d"
                                   % (idx, mi))
                set_text(note, "pitch", new_pitch)
                set_text(note, "tpc", spell_tpc(new_pitch % 12, fifths))
                for accidental in note.findall("Accidental"):
                    note.remove(accidental)
                changed += 1
    out = finish(sf, args)
    return edit_result(args, out, semitones=args.semitones, notes=changed)


def cmd_lyrics(args):
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    chords = chord_elements(measures[args.measure - 1], args.voice)
    if not 1 <= args.chord <= len(chords):
        raise Ms3Error("chord %d out of 1..%d in that measure" % (args.chord, len(chords)))
    chord = chords[args.chord - 1]
    verse = args.verse or 1
    target = None
    for lyric in chord.findall("Lyrics"):
        if (int_of(lyric, "no", 1) or 1) == verse:
            target = lyric
    if target is None:
        target = ET.SubElement(chord, "Lyrics")
        set_text(target, "no", verse)
    set_text(target, "text", args.text)
    if args.syllabic:
        set_text(target, "syllabic", args.syllabic)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, chord=args.chord,
                       verse=verse, text=args.text)


def cmd_pitch(args):
    if args.value is None and args.transpose is None:
        raise Ms3Error("pass --value or --transpose")
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    chords = chord_elements(measures[args.measure - 1], args.voice)
    if not 1 <= args.chord <= len(chords):
        raise Ms3Error("chord %d out of 1..%d" % (args.chord, len(chords)))
    notes = chords[args.chord - 1].findall("Note")
    if not 1 <= args.note <= len(notes):
        raise Ms3Error("note %d out of 1..%d" % (args.note, len(notes)))
    note = notes[args.note - 1]
    current = int_of(note, "pitch", 60)
    new_pitch = args.value if args.value is not None else current + args.transpose
    if not 0 <= new_pitch <= 127:
        raise Ms3Error("pitch must be 0..127")
    fifths = keysig_at(st, args.measure - 1)
    set_text(note, "pitch", new_pitch)
    set_text(note, "tpc", spell_tpc(new_pitch % 12, fifths))
    for accidental in note.findall("Accidental"):
        note.remove(accidental)
    out = finish(sf, args)
    return edit_result(args, out, staff=args.staff, measure=args.measure,
                       chord=args.chord, note=args.note, pitch=new_pitch,
                       name=pitch_name(new_pitch))


def instruments_xml_path(musescore=None):
    ms = find_musescore(musescore)
    return Path(ms).resolve().parent.parent / "instruments" / "instruments.xml"


def load_instrument_definitions(musescore=None):
    path = instruments_xml_path(musescore)
    if not path.is_file():
        raise Ms3Error("instruments.xml not found at %s" % path)
    return ET.parse(path).getroot()


def parse_pitch_range(label):
    if not label or "-" not in label:
        return None, None
    low, high = label.split("-", 1)
    try:
        return int(low), int(high)
    except ValueError:
        return None, None


def instrument_label(definition):
    return "%s | id=%s | musicXMLid=%s | transpose=%s | staves=%s" % (
        text_of(definition, "longName", ""), definition.get("id", ""),
        text_of(definition, "musicXMLid", ""),
        text_of(definition, "transposeChromatic", "0") or "0",
        text_of(definition, "staves", "1") or "1")


def find_instrument_definition(query, musescore=None):
    root = load_instrument_definitions(musescore)
    needle = query.strip().lower()
    partial = []
    for definition in root.iter("Instrument"):
        ident = (definition.get("id") or "").lower()
        music_id = (text_of(definition, "musicXMLid", "") or "").lower()
        name = (text_of(definition, "longName", "") or "").lower()
        if needle == ident or needle == music_id:
            return definition
        if needle and (needle in ident or needle in music_id or needle in name):
            partial.append(definition)
    if len(partial) == 1:
        return partial[0]
    if not partial:
        raise Ms3Error("instrument %r not found; see `ms3.py instruments --query %s`"
                       % (query, query))
    raise Ms3Error("instrument %r is ambiguous: %s" % (
        query, "; ".join(instrument_label(d) for d in partial[:8])))


def build_instrument_element(definition, allow_multi=False):
    staff_count = int_of(definition, "staves", 1) or 1
    if staff_count > 1 and not allow_multi:
        raise Ms3Error("instrument %r spans multiple staves; switch it in MuseScore GUI"
                       % (definition.get("id") or "?"))
    if text_of(definition, "useDrumset") not in (None, "", "0"):
        raise Ms3Error("drumset instruments are not supported by this tool")
    element = ET.Element("Instrument")
    set_text(element, "longName", text_of(definition, "longName", ""))
    set_text(element, "shortName", text_of(definition, "shortName", ""))
    set_text(element, "trackName", text_of(definition, "longName", ""))
    prof = parse_pitch_range(text_of(definition, "pPitchRange"))
    amateur = parse_pitch_range(text_of(definition, "aPitchRange"))
    if prof[0] is not None:
        set_text(element, "minPitchP", prof[0])
        set_text(element, "maxPitchP", prof[1])
    if amateur[0] is not None:
        set_text(element, "minPitchA", amateur[0])
        set_text(element, "maxPitchA", amateur[1])
    for field in ("transposeDiatonic", "transposeChromatic", "singleNoteDynamics"):
        value = text_of(definition, field)
        if value is not None:
            set_text(element, field, value)
    set_text(element, "instrumentId",
             text_of(definition, "musicXMLid", "") or definition.get("id", ""))
    if staff_count > 1:
        clefs = [(int(c.get("staff") or 0), (c.text or "").strip())
                 for c in definition.findall("clef")]
        for staff_no in range(2, staff_count + 1):
            clef = next((name for no, name in clefs if no == staff_no), "F")
            clef_el = ET.SubElement(element, "clef")
            clef_el.set("staff", str(staff_no))
            clef_el.text = clef
    for channel in definition.findall("Channel"):
        channel_el = ET.SubElement(element, "Channel")
        if channel.get("name"):
            channel_el.set("name", channel.get("name"))
        program = channel.find("program")
        if program is not None:
            program_el = ET.SubElement(channel_el, "program")
            program_el.set("value", program.get("value", "0"))
        set_text(channel_el, "synti", "Fluid")
    return element


def change_instrument(args, sf, part, inst_staff):
    old = part.find("Instrument")
    if old is None and inst_staff is not None:
        old = inst_staff.find("Instrument")
    definition = find_instrument_definition(args.id, args.musescore)
    new = build_instrument_element(definition)
    children = list(part)
    position = children.index(old) if old in children else len(children)
    if old in children:
        part.remove(old)
    part.insert(position, new)
    name = text_of(definition, "longName", "")
    set_text(part, "trackName", name)
    if inst_staff is not None:
        set_text(inst_staff, "trackName", name)
    return {
        "instrumentId": text_of(new, "instrumentId"),
        "longName": text_of(new, "longName"),
        "shortName": text_of(new, "shortName"),
        "transposeChromatic": int_of(new, "transposeChromatic", 0) or 0,
    }


def cmd_instruments(args):
    root = load_instrument_definitions(args.musescore)
    needle = (args.query or "").lower()
    rows = [instrument_label(d) for d in root.iter("Instrument")
            if needle in (d.get("id", "") + " " + text_of(d, "musicXMLid", "") + " "
                          + text_of(d, "longName", "")).lower()]
    if not rows:
        raise Ms3Error("no instrument matches %r" % (args.query,))
    print("\n".join(rows[:120]))
    return {}


def cmd_instrument(args):
    if not args.id and not any((args.long_name, args.short_name, args.track_name)):
        raise Ms3Error("pass --id, or --long-name/--short-name/--track-name")
    sf = load_score(args)
    st = sf.staff(args.staff)
    part, inst_staff = sf.part_of_staff(st)
    if part is None:
        raise Ms3Error("cannot find the Part for staff %d" % args.staff)
    if args.id:
        changes = change_instrument(args, sf, part, inst_staff)
    else:
        instrument = part.find("Instrument")
        if instrument is None and inst_staff is not None:
            instrument = inst_staff.find("Instrument")
        if instrument is None:
            raise Ms3Error("staff %d has no <Instrument>" % args.staff)
        changes = {}
        for field, value in (("longName", args.long_name),
                             ("shortName", args.short_name),
                             ("trackName", args.track_name)):
            if value is None:
                continue
            set_text(instrument, field, value)
            changes[field] = value
        if args.track_name and inst_staff is not None:
            set_text(inst_staff, "trackName", args.track_name)
    out = finish(sf, args)
    return edit_result(args, out, staff=args.staff, changed=changes)


def cmd_slur(args):
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    for label, value in (("from-measure", args.from_measure),
                         ("to-measure", args.to_measure)):
        if not 1 <= value <= len(measures):
            raise Ms3Error("%s %d out of 1..%d" % (label, value, len(measures)))
    from_measure = measures[args.from_measure - 1]
    to_measure = measures[args.to_measure - 1]
    from_chords = chord_elements(from_measure, args.voice)
    to_chords = chord_elements(to_measure, args.voice)
    if not 1 <= args.from_chord <= len(from_chords):
        raise Ms3Error("from-chord %d out of 1..%d" % (args.from_chord, len(from_chords)))
    if not 1 <= args.to_chord <= len(to_chords):
        raise Ms3Error("to-chord %d out of 1..%d" % (args.to_chord, len(to_chords)))
    start_chord = from_chords[args.from_chord - 1]
    end_chord = to_chords[args.to_chord - 1]
    start_tick = (measure_start_whole(st, args.from_measure - 1)
                  + chord_offset_whole(from_measure, start_chord, args.voice))
    end_tick = (measure_start_whole(st, args.to_measure - 1)
                + chord_offset_whole(to_measure, end_chord, args.voice))
    if end_tick <= start_tick:
        raise Ms3Error("the slur end must come after its start")
    span = sum(measure_length_whole(measures[i], timesig_at(st, i))
               for i in range(args.from_measure - 1, args.to_measure - 1))
    delta_measures = args.to_measure - args.from_measure
    fractions = end_tick - start_tick - span
    start_spanner = ET.Element("Spanner", {"type": "Slur"})
    slur = ET.SubElement(start_spanner, "Slur")
    if args.up:
        set_text(slur, "up", "up")
    append_location(start_spanner, "next", delta_measures, fractions)
    insert_before_notes(start_chord, start_spanner)
    end_spanner = ET.Element("Spanner", {"type": "Slur"})
    ET.SubElement(end_spanner, "Slur")
    append_location(end_spanner, "prev", -delta_measures, -fractions)
    insert_before_notes(end_chord, end_spanner)
    out = finish(sf, args)
    return edit_result(args, out, from_measure=args.from_measure,
                       from_chord=args.from_chord, to_measure=args.to_measure,
                       to_chord=args.to_chord)


def cmd_dynamic(args):
    if args.type not in DYNAMIC_VELOCITY:
        raise Ms3Error("dynamic %r not supported; choose %s"
                       % (args.type, ", ".join(sorted(DYNAMIC_VELOCITY))))
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    chords = chord_elements(measure, args.voice)
    if not 1 <= args.chord <= len(chords):
        raise Ms3Error("chord %d out of 1..%d" % (args.chord, len(chords)))
    voices = measure.findall("voice")
    voice = voices[args.voice - 1]
    element = ET.Element("Dynamic")
    set_text(element, "subtype", args.type)
    set_text(element, "velocity",
             args.velocity if args.velocity is not None else DYNAMIC_VELOCITY[args.type])
    voice.insert(list(voice).index(chords[args.chord - 1]), element)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, chord=args.chord,
                       dynamic=args.type)


def cmd_articulation(args):
    name = ARTICULATIONS.get(args.type, args.type)
    if not re.fullmatch(r"[A-Za-z]+", name):
        raise Ms3Error("articulation %r is not a valid subtype" % args.type)
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    chords = chord_elements(measure, args.voice)
    if not 1 <= args.chord <= len(chords):
        raise Ms3Error("chord %d out of 1..%d" % (args.chord, len(chords)))
    element = ET.Element("Articulation")
    set_text(element, "subtype", name)
    insert_before_notes(chords[args.chord - 1], element)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, chord=args.chord,
                       articulation=name)


GRACE_TYPES = ("acciaccatura", "appoggiatura")


def cmd_grace(args):
    if args.type not in GRACE_TYPES:
        raise Ms3Error("grace type must be one of %s" % (GRACE_TYPES,))
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    chords = chord_elements(measure, args.voice)
    if not 1 <= args.chord <= len(chords):
        raise Ms3Error("chord %d out of 1..%d" % (args.chord, len(chords)))
    if not 0 <= args.pitch <= 127:
        raise Ms3Error("pitch %d out of MIDI range 0..127" % args.pitch)
    fifths = keysig_at(st, args.measure - 1)
    voice = measure.findall("voice")[args.voice - 1]
    target = chords[args.chord - 1]
    grace = ET.Element("Chord")
    set_text(grace, "durationType", args.duration)
    ET.SubElement(grace, args.type)
    note = ET.SubElement(grace, "Note")
    set_text(note, "pitch", args.pitch)
    set_text(note, "tpc", spell_tpc(args.pitch % 12, fifths))
    voice.insert(list(voice).index(target), grace)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, chord=args.chord,
                       grace=args.type, pitch=args.pitch)


def cmd_arpeggio(args):
    if args.direction not in ("up", "down"):
        raise Ms3Error("arpeggio direction must be up or down")
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    chords = chord_elements(measure, args.voice)
    if not 1 <= args.chord <= len(chords):
        raise Ms3Error("chord %d out of 1..%d" % (args.chord, len(chords)))
    chord = chords[args.chord - 1]
    for existing in chord.findall("Arpeggio"):
        chord.remove(existing)
    arp = ET.Element("Arpeggio")
    set_text(arp, "subtype", "0" if args.direction == "up" else "1")
    chord.insert(0, arp)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, chord=args.chord,
                       direction=args.direction)


def cmd_glissando(args):
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    for label, value in (("from-measure", args.from_measure),
                         ("to-measure", args.to_measure)):
        if not 1 <= value <= len(measures):
            raise Ms3Error("%s %d out of 1..%d" % (label, value, len(measures)))
    from_measure = measures[args.from_measure - 1]
    to_measure = measures[args.to_measure - 1]
    from_chords = chord_elements(from_measure, args.voice)
    to_chords = chord_elements(to_measure, args.voice)
    if not 1 <= args.from_chord <= len(from_chords):
        raise Ms3Error("from-chord %d out of 1..%d" % (args.from_chord, len(from_chords)))
    if not 1 <= args.to_chord <= len(to_chords):
        raise Ms3Error("to-chord %d out of 1..%d" % (args.to_chord, len(to_chords)))
    start_chord = from_chords[args.from_chord - 1]
    end_chord = to_chords[args.to_chord - 1]
    start_in = chord_offset_whole(from_measure, start_chord, args.voice)
    end_in = chord_offset_whole(to_measure, end_chord, args.voice)
    delta_measures = args.to_measure - args.from_measure
    fractions = end_in - start_in
    if delta_measures == 0 and fractions <= 0:
        raise Ms3Error("the glissando end must come after its start")
    if delta_measures < 0:
        raise Ms3Error("the glissando end must come after its start")
    start_notes = start_chord.findall("Note")
    end_notes = end_chord.findall("Note")
    if not start_notes or not end_notes:
        raise Ms3Error("chords without notes cannot carry a glissando")
    note = start_notes[min(args.note - 1, len(start_notes) - 1)]
    end_note = end_notes[0]
    spanner = ET.Element("Spanner", {"type": "Glissando"})
    gliss = ET.SubElement(spanner, "Glissando")
    set_text(gliss, "text", "gliss.")
    set_text(gliss, "subtype", "1")
    set_text(gliss, "diagonal", "1")
    set_text(gliss, "anchor", "3")
    append_location(spanner, "next", delta_measures, fractions)
    note.append(spanner)
    back = ET.Element("Spanner", {"type": "Glissando"})
    append_location(back, "prev", -delta_measures, -fractions)
    end_note.append(back)
    out = finish(sf, args)
    return edit_result(args, out, from_measure=args.from_measure,
                       from_chord=args.from_chord, to_measure=args.to_measure,
                       to_chord=args.to_chord)


HARMONY_TPC = {'C': 14, 'D': 16, 'E': 18, 'F': 13, 'G': 15, 'A': 17, 'B': 19}
HARMONY_QUALITIES = {
    '': '',
    'maj': '',
    'min': 'min',
    'm': 'min',
    '7': '7',
    'min7': 'min7',
    'm7': 'min7',
    'maj7': 'maj7',
    'M7': 'maj7',
    'dim': 'dim',
    'dim7': 'dim7',
    'hdim7': 'hdim7',
    'm7b5': 'mi7b5',
    'sus4': 'sus4',
    'sus2': 'sus2',
    'aug': 'aug',
    '6': '6',
    '9': '9',
}
HARMONY_RE = re.compile(r'^([A-G][#b]?)(maj7|m7b5|hdim7|dim7|min7|sus4|sus2|dim|aug|maj|min|m7|m|7|6|9|M7)?$')


def parse_harmony_symbol(symbol):
    token = symbol.strip()
    match = HARMONY_RE.fullmatch(token)
    if not match:
        raise Ms3Error("chord symbol %r not understood; use e.g. Dm, A7, Bb, Fmaj7, C#dim" % symbol)
    root, quality = match.group(1), match.group(2) or ''
    if quality not in HARMONY_QUALITIES:
        raise Ms3Error("chord quality %r not supported" % quality)
    letter = root[0]
    accidental = root[1:]
    tpc = HARMONY_TPC[letter]
    tpc += 7 * accidental.count('#')
    tpc -= 7 * accidental.count('b')
    return tpc, HARMONY_QUALITIES[quality]


def cmd_harmony(args):
    tpc, quality = parse_harmony_symbol(args.symbol)
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    voices = measure.findall("voice")
    if not 1 <= args.voice <= len(voices):
        raise Ms3Error("voice %d out of range 1..%d" % (args.voice, len(voices)))
    harmony = ET.Element("Harmony")
    set_text(harmony, "root", tpc)
    set_text(harmony, "name", quality)
    insert_at_measure_start(measure, harmony,
                            after=("KeySig", "TimeSig", "Tempo", "RehearsalMark"),
                            voice_index=args.voice)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, symbol=args.symbol)


DURATION_VALUE_NAMES = {
    "whole": Fraction(1, 1),
    "half": Fraction(1, 2),
    "quarter": Fraction(1, 4),
    "eighth": Fraction(1, 8),
    "16th": Fraction(1, 16),
    "32nd": Fraction(1, 32),
}


def cmd_duration(args):
    if args.value not in DURATION_VALUE_NAMES:
        raise Ms3Error("duration value must be one of %s"
                       % ", ".join(sorted(DURATION_VALUE_NAMES)))
    unit = DURATION_VALUE_NAMES[args.value]
    dots = args.dots
    if not 0 <= dots <= 2:
        raise Ms3Error("--dots must be 0..2")
    new_value = unit * Fraction(2 ** (dots + 1) - 1, 2 ** dots)
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    chords = chord_elements(measure, args.voice)
    if not 1 <= args.chord <= len(chords):
        raise Ms3Error("chord %d out of 1..%d" % (args.chord, len(chords)))
    chord = chords[args.chord - 1]
    voice = measure.findall("voice")[args.voice - 1]
    old_value = element_whole(chord)
    if old_value is None:
        raise Ms3Error("target chord has no editable duration (grace note?)")
    delta = new_value - old_value
    measure_length = measure_length_whole(measure, timesig_at(st, args.measure - 1))
    children = list(voice)
    position = children.index(chord)
    if delta > 0:
        remaining = delta
        index = position + 1
        while remaining > 0:
            if index >= len(children):
                raise Ms3Error("changing to %s would overflow the measure" % args.value)
            nxt = children[index]
            if nxt.tag != "Rest" or is_grace_chord(nxt):
                raise Ms3Error("cannot lengthen: the next event is a note, not a rest")
            part = element_whole(nxt)
            if part is None:
                raise Ms3Error("next rest has an unreadable duration")
            if part > remaining:
                pieces = rest_sequence(part - remaining)
                position_index = list(voice).index(nxt)
                voice.remove(nxt)
                for offset_piece, piece in enumerate(pieces):
                    voice.insert(position_index + offset_piece, make_rest_element(piece))
                remaining = Fraction(0)
            else:
                voice.remove(nxt)
                remaining -= part
            children = list(voice)
            index = position + 1
    elif delta < 0:
        insert_at = position + 1
        for piece in rest_sequence(-delta):
            voice.insert(insert_at, make_rest_element(piece))
            insert_at += 1
    set_text(chord, "durationType", DURATION_NAMES[unit])
    if dots:
        set_text(chord, "dots", dots)
    elif chord.find("dots") is not None:
        chord.remove(chord.find("dots"))
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, chord=args.chord,
                       duration=args.value, dots=dots)


def cmd_layout(args):
    if args.type not in ("line", "page"):
        raise Ms3Error("layout type must be line or page")
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    for existing in measure.findall("LayoutBreak"):
        measure.remove(existing)
    element = ET.Element("LayoutBreak")
    set_text(element, "subtype", args.type)
    position = 0
    for i, child in enumerate(list(measure)):
        if child.tag == "voice":
            position = i
            break
    measure.insert(position, element)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, layout=args.type)


def cmd_repeat(args):
    if args.type not in ("start", "end"):
        raise Ms3Error("repeat type must be start or end")
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    for tag in ("startRepeat", "endRepeat"):
        for existing in measure.findall(tag):
            measure.remove(existing)
    position = 0
    for i, child in enumerate(list(measure)):
        if child.tag == "voice":
            position = i
            break
    if args.type == "start":
        element = ET.Element("startRepeat")
        measure.insert(position, element)
    else:
        element = ET.Element("endRepeat")
        element.text = str(args.count)
        measure.insert(position, element)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, repeat=args.type,
                       count=args.count if args.type == "end" else None)


def cmd_jump(args):
    if args.type not in ("dc", "ds", "fine", "segno"):
        raise Ms3Error("jump type must be dc, ds, fine or segno")
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    position = 0
    for i, child in enumerate(list(measure)):
        if child.tag == "voice":
            position = i
            break
    if args.type == "segno":
        marker = ET.Element("Marker")
        set_text(marker, "style", "Repeat Text Left")
        text = ET.SubElement(marker, "text")
        sym = ET.SubElement(text, "sym")
        sym.text = "segno"
        set_text(marker, "label", "segno")
        measure.insert(position, marker)
    elif args.type == "fine":
        marker = ET.Element("Marker")
        set_text(marker, "style", "Repeat Text Right")
        set_text(marker, "text", args.text or "Fine")
        set_text(marker, "label", "fine")
        measure.insert(position, marker)
    else:
        jump = ET.Element("Jump")
        set_text(jump, "style", "Repeat Text Right")
        set_text(jump, "text", args.text or ("D.C." if args.type == "dc" else "D.S."))
        if args.type == "dc":
            set_text(jump, "jumpTo", "start")
            set_text(jump, "playUntil", "end")
        else:
            set_text(jump, "jumpTo", "segno")
            set_text(jump, "playUntil", "fine")
        ET.SubElement(jump, "continueAt")
        measure.insert(position, jump)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, jump=args.type)


def cmd_volta(args):
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    end_measure = args.measure + args.length
    if end_measure > len(measures):
        raise Ms3Error("volta would end after the last measure")
    measure = measures[args.measure - 1]
    voice = measure.find("voice")
    if voice is None:
        voice = ET.SubElement(measure, "voice")
    first = len(measures[args.measure - 1].findall("voice")[args.voice - 1])
    start = ET.Element("Spanner", {"type": "Volta"})
    volta = ET.SubElement(start, "Volta")
    set_text(volta, "beginText", args.text)
    set_text(volta, "endings", args.endings)
    next_node = ET.SubElement(start, "next")
    location = ET.SubElement(next_node, "location")
    set_text(location, "measures", args.length)
    span = Fraction(0)
    for i in range(args.measure - 1, end_measure - 1):
        span += measure_length_whole(measures[i], timesig_at(st, i))
    if span:
        set_text(location, "fractions", "%d/%d" % (span.numerator, span.denominator))
    insert_at = 0
    for i, child in enumerate(list(voice)):
        if child.tag in ("KeySig", "TimeSig", "Tempo", "RehearsalMark"):
            insert_at = i + 1
    voice.insert(insert_at, start)
    end = measures[end_measure - 1]
    end_voice = end.find("voice")
    if end_voice is not None:
        back = ET.Element("Spanner", {"type": "Volta"})
        prev_node = ET.SubElement(back, "prev")
        loc = ET.SubElement(prev_node, "location")
        set_text(loc, "measures", -args.length)
        if span:
            set_text(loc, "fractions", "-%d/%d" % (span.numerator, span.denominator))
        end_voice.insert(0, back)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, length=args.length,
                       text=args.text)


def cmd_pickup(args):
    try:
        value = Fraction(args.beats)
    except (ValueError, ZeroDivisionError):
        raise Ms3Error("--beats must look like 1/4 or 3/8")
    if not 0 < value < 1:
        raise Ms3Error("pickup length must be shorter than a whole note")
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    measure = measures[0]
    measure.set("len", "%d/%d" % (value.numerator, value.denominator))
    for existing in measure.findall("irregular"):
        measure.remove(existing)
    measure.insert(0, ET.Element("irregular"))
    out = finish(sf, args)
    return edit_result(args, out, measure=1,
                       length="%d/%d" % (value.numerator, value.denominator))


def cmd_tuplet(args):
    if args.actual < 1 or args.normal < 1:
        raise Ms3Error("tuplet ratio must be positive")
    if args.base not in set(DURATION_NAMES.values()):
        raise Ms3Error("--base must be a note value such as eighth or 16th")
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    chords = chord_elements(measure, args.voice)
    if not 1 <= args.first <= args.last <= len(chords):
        raise Ms3Error("chord range %d..%d out of 1..%d"
                       % (args.first, args.last, len(chords)))
    voice = measure.findall("voice")[args.voice - 1]
    first_chord = chords[args.first - 1]
    last_chord = chords[args.last - 1]
    start = ET.Element("Tuplet")
    set_text(start, "normalNotes", args.normal)
    set_text(start, "actualNotes", args.actual)
    set_text(start, "baseNote", args.base)
    number = ET.SubElement(start, "Number")
    set_text(number, "style", "Tuplet")
    set_text(number, "text", args.text or str(args.actual))
    voice.insert(list(voice).index(first_chord), start)
    voice.insert(list(voice).index(last_chord) + 1, ET.Element("endTuplet"))
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure,
                       chords="%d-%d" % (args.first, args.last),
                       ratio="%d:%d" % (args.actual, args.normal))


def cmd_check(args):
    sf = load_score(args)
    staves = sf.content_staves()
    issues = []
    LOW, HIGH = (21, 108) if args.instrument == "piano" else (0, 127)
    for si, st in enumerate(staves):
        measures = st.findall("Measure")
        for mi, measure in enumerate(measures, 1):
            voices = measure.findall("voice")
            if not voices:
                continue
            chords_by_voice = []
            for voice in voices:
                chords = [c for c in voice.findall("Chord") if not is_grace_chord(c)]
                chords_by_voice.append(chords)
            for pitches in [c.findall("Note") for c in chords_by_voice[0]]:
                for note in pitches:
                    pitch = int(note.findtext("pitch") or 0)
                    if not LOW <= pitch <= HIGH:
                        issues.append({"measure": mi, "type": "range", "detail": pitch})
            if len(chords_by_voice) >= 2:
                upper = chords_by_voice[0]
                lower = chords_by_voice[1]
                for k in range(min(len(upper), len(lower))):
                    up = [int(n.findtext("pitch")) for n in upper[k].findall("Note")]
                    lo = [int(n.findtext("pitch")) for n in lower[k].findall("Note")]
                    if up and lo and max(lo) > min(up):
                        issues.append({"measure": mi, "type": "crossing",
                                       "detail": "upper voice below lower voice"})
                    if k + 1 < min(len(upper), len(lower)):
                        up2 = [int(n.findtext("pitch")) for n in upper[k + 1].findall("Note")]
                        lo2 = [int(n.findtext("pitch")) for n in lower[k + 1].findall("Note")]
                        if up and lo and up2 and lo2:
                            i1 = (min(up) - max(lo)) % 12
                            i2 = (min(up2) - max(lo2)) % 12
                            du = min(up2) - min(up)
                            dl = max(lo2) - max(lo)
                            if i1 == 7 and i2 == 7 and du and dl and (du > 0) == (dl > 0):
                                issues.append({"measure": mi, "type": "parallel5",
                                               "detail": "parallel fifths"})
                            if i1 == 0 and i2 == 0 and du and dl and (du > 0) == (dl > 0):
                                issues.append({"measure": mi, "type": "parallel8",
                                               "detail": "parallel octaves"})
    print(json.dumps({"issues": issues, "count": len(issues)}, ensure_ascii=False))
    return 0 if not issues else 1


def cmd_rehearsal(args):
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    element = ET.Element("RehearsalMark")
    set_text(element, "text", args.text)
    insert_at_measure_start(measures[args.measure - 1], element,
                            after=("KeySig", "TimeSig", "Tempo", "RehearsalMark"))
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, text=args.text)


def cmd_barline(args):
    if args.type not in BARLINE_TYPES:
        raise Ms3Error("barline type must be one of %s" % (BARLINE_TYPES,))
    sf = load_score(args)
    st = sf.staff(args.staff)
    measures = sf.measures(st)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    voice = measure.find("voice")
    if voice is None:
        voice = ET.SubElement(measure, "voice")
    element = ET.Element("BarLine")
    set_text(element, "subtype", args.type)
    if args.at == "start":
        voice.insert(0, element)
    else:
        voice.append(element)
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, type=args.type,
                       at=args.at)


# -- spanner range editing ----------------------------------------------------

def parse_fraction_text(raw):
    if not raw:
        return Fraction(0)
    raw = raw.strip()
    if "/" in raw:
        num, den = raw.split("/")
        return Fraction(int(num), int(den))
    return Fraction(int(raw))


def location_values(spanner, tag):
    node = spanner.find("%s/location" % tag)
    if node is None:
        return None
    return (int_of(node, "measures", 0) or 0,
            parse_fraction_text(text_of(node, "fractions")))


def set_location(spanner, tag, measures, fractions):
    node = spanner.find(tag)
    if node is None:
        node = ET.SubElement(spanner, tag)
    for child in list(node):
        node.remove(child)
    location = ET.SubElement(node, "location")
    if measures:
        set_text(location, "measures", measures)
    if fractions:
        set_text(location, "fractions", "%d/%d" % (fractions.numerator,
                                                  fractions.denominator))


def span_length(staff_el, start_index, count):
    measures = staff_el.findall("Measure")
    total = Fraction(0)
    for i in range(start_index, start_index + count):
        if 0 <= i < len(measures):
            total += measure_length_whole(measures[i], timesig_at(staff_el, i))
    return total


def decode_spanner_end(staff_el, start_index, start_tick, values):
    measures, fractions = values
    return start_tick + span_length(staff_el, start_index, measures) + fractions


def tick_position(staff_el, tick):
    measures = staff_el.findall("Measure")
    total = Fraction(0)
    for i, measure in enumerate(measures):
        length = measure_length_whole(measure, timesig_at(staff_el, i))
        if tick < total + length:
            return i, tick - total
        total += length
    return len(measures) - 1, total - measure_length_whole(
        measures[-1], timesig_at(staff_el, len(measures) - 1))


def element_start_tick(staff_el, measure_index, measure, element, voice_index):
    base = measure_start_whole(staff_el, measure_index)
    voices = measure.findall("voice")
    offset = Fraction(0)
    for el in voices[voice_index - 1]:
        if el is element:
            break
        if el.tag in ("Chord", "Rest") and el.find("grace") is None and not is_grace_chord(el):
            part = element_whole(el)
            if part is not None:
                offset += part
    return base + offset


def iter_spanners(sf):
    for staff_index, staff in enumerate(sf.content_staves(), 1):
        for measure_index, measure in enumerate(staff.findall("Measure")):
            for voice_index, voice in enumerate(measure.findall("voice"), 1):
                chord_index = 0
                offset = Fraction(0)
                for el in voice:
                    if el.tag == "Spanner" and el.find("next") is not None:
                        yield {
                            "type": el.get("type"), "staff": staff_index,
                            "measure": measure_index + 1, "voice": voice_index,
                            "chord": chord_index + 1, "note": None,
                            "kind": "voice", "element": el,
                            "start_tick": measure_start_whole(staff, measure_index) + offset,
                            "measure_index": measure_index,
                        }
                    if el.tag == "Chord":
                        chord_index += 1
                        for spanner in el.findall("Spanner"):
                            if spanner.find("next") is not None:
                                yield {
                                    "type": spanner.get("type"), "staff": staff_index,
                                    "measure": measure_index + 1, "voice": voice_index,
                                    "chord": chord_index, "note": None,
                                    "kind": "chord", "element": spanner,
                                    "start_tick": measure_start_whole(staff, measure_index) + offset,
                                    "measure_index": measure_index,
                                }
                        for note_index, note in enumerate(el.findall("Note"), 1):
                            for spanner in note.findall("Spanner"):
                                if spanner.find("next") is not None:
                                    yield {
                                        "type": spanner.get("type"), "staff": staff_index,
                                        "measure": measure_index + 1, "voice": voice_index,
                                        "chord": chord_index, "note": note_index,
                                        "kind": "note", "element": spanner,
                                        "start_tick": measure_start_whole(staff, measure_index) + offset,
                                        "measure_index": measure_index,
                                    }
                    if el.tag in ("Chord", "Rest") and el.find("grace") is None and not is_grace_chord(el):
                        part = element_whole(el)
                        if part is not None:
                            offset += part


def cmd_spanner_list(args):
    sf = load_score(args)
    rows = []
    for item in iter_spanners(sf):
        if args.type and item["type"] != args.type:
            continue
        if args.staff and item["staff"] != args.staff:
            continue
        values = location_values(item["element"], "next")
        end_tick = decode_spanner_end(sf.staff(item["staff"]), item["measure_index"],
                                      item["start_tick"], values)
        end_measure, end_offset = tick_position(sf.staff(item["staff"]), end_tick)
        rows.append({
            "type": item["type"], "staff": item["staff"], "voice": item["voice"],
            "measure": item["measure"], "chord": item["chord"],
            "note": item["note"], "kind": item["kind"],
            "start_tick": float(item["start_tick"]),
            "end_measure": end_measure + 1,
            "end_offset": float(end_offset),
            "end_tick": float(end_tick),
        })
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
    else:
        for row in rows:
            print("%-8s staff %d m%-3d c%-2s v%d  ->  m%d (beat %.2f)" % (
                row["type"], row["staff"], row["measure"],
                row["chord"] if row["kind"] != "note" else "-",
                row["voice"], row["end_measure"], float(row["end_offset"]) * 4))
    return rows


def find_spanner(sf, args):
    staff = sf.staff(args.staff)
    measures = staff.findall("Measure")
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    voices = measure.findall("voice")
    if not 1 <= args.voice <= len(voices):
        raise Ms3Error("voice %d out of 1..%d" % (args.voice, len(voices)))
    voice = voices[args.voice - 1]
    if args.type == "Tie":
        chords = [el for el in voice if el.tag == "Chord"]
        if not 1 <= args.chord <= len(chords):
            raise Ms3Error("chord %d out of 1..%d" % (args.chord, len(chords)))
        notes = chords[args.chord - 1].findall("Note")
        if not 1 <= args.note <= len(notes):
            raise Ms3Error("note %d out of 1..%d" % (args.note, len(notes)))
        note = notes[args.note - 1]
        spanner = None
        for candidate in note.findall("Spanner"):
            if candidate.get("type") == "Tie" and candidate.find("next") is not None:
                spanner = candidate
        if spanner is None:
            raise Ms3Error("no tie starting at that note")
        start_tick = (measure_start_whole(staff, args.measure - 1)
                      + chord_offset_whole(measure, chords[args.chord - 1], args.voice))
        return spanner, "note", note, start_tick, staff

    chords = [el for el in voice if el.tag == "Chord"]
    if not 1 <= args.chord <= len(chords):
        raise Ms3Error("chord %d out of 1..%d" % (args.chord, len(chords)))
    chord = chords[args.chord - 1]
    tick = (measure_start_whole(staff, args.measure - 1)
            + chord_offset_whole(measure, chord, args.voice))
    if args.type == "Slur":
        for spanner in chord.findall("Spanner"):
            if spanner.get("type") == "Slur" and spanner.find("next") is not None:
                return spanner, "chord", chord, tick, staff
        raise Ms3Error("no slur starting at that chord")
    for el in voice:
        if el.tag == "Spanner" and el.get("type") == args.type \
                and el.find("next") is not None:
            own_tick = element_start_tick(staff, args.measure - 1, measure, el, args.voice)
            if own_tick == tick:
                return el, "voice", measure, tick, staff
    raise Ms3Error("no %s spanner starting at that position" % args.type)


def chord_at_offset(measure, offset, voice_index=1):
    voices = measure.findall("voice")
    if not 1 <= voice_index <= len(voices):
        return None
    total = Fraction(0)
    for el in voices[voice_index - 1]:
        if el.tag == "Chord" and total == offset:
            return el
        if el.tag in ("Chord", "Rest") and el.find("grace") is None and not is_grace_chord(el):
            part = element_whole(el)
            if part is not None:
                total += part
    return None


def remove_end_marker(staff, measure_index, voice_index, element_type, marker_tag):
    measures = staff.findall("Measure")
    target = measures[measure_index]
    if element_type == "note":
        for voice in target.findall("voice"):
            for chord in voice.findall("Chord"):
                for note in chord.findall("Note"):
                    for candidate in list(note.findall("Spanner")):
                        if candidate.get("type") == "Tie" and candidate.find(marker_tag) is not None:
                            note.remove(candidate)
    else:
        for chord in target.findall("voice")[voice_index - 1].findall("Chord") \
                if len(target.findall("voice")) >= voice_index else []:
            for candidate in list(chord.findall("Spanner")):
                if candidate.get("type") == "Slur" and candidate.find(marker_tag) is not None:
                    chord.remove(candidate)


def cmd_spanner_retarget(args):
    sf = load_score(args)
    spanner, kind, owner, start_tick, staff = find_spanner(sf, args)
    measures = staff.findall("Measure")
    if not 1 <= args.to_measure <= len(measures):
        raise Ms3Error("to-measure %d out of 1..%d" % (args.to_measure, len(measures)))
    target_measure = measures[args.to_measure - 1]
    voices = target_measure.findall("voice")
    if not 1 <= args.voice <= len(voices):
        raise Ms3Error("voice %d out of 1..%d" % (args.voice, len(voices)))
    target_chords = [el for el in voices[args.voice - 1] if el.tag == "Chord"]
    if not 1 <= args.to_chord <= len(target_chords):
        raise Ms3Error("to-chord %d out of 1..%d" % (args.to_chord, len(target_chords)))
    target_chord = target_chords[args.to_chord - 1]
    target_tick = (measure_start_whole(staff, args.to_measure - 1)
                   + chord_offset_whole(target_measure, target_chord, args.voice))
    if target_tick <= start_tick:
        raise Ms3Error("the new end must come after the spanner start")
    from_index = args.measure - 1
    count = args.to_measure - args.measure
    span = span_length(staff, from_index, count)
    fractions = target_tick - start_tick - span
    old_values = location_values(spanner, "next")
    old_end = decode_spanner_end(staff, from_index, start_tick, old_values)
    old_measure, old_offset = tick_position(staff, old_end)

    if args.type == "Tie":
        notes = target_chord.findall("Note")
        if not 1 <= args.to_note <= len(notes):
            raise Ms3Error("to-note %d out of 1..%d" % (args.to_note, len(notes)))
        target_note = notes[args.to_note - 1]
        if int_of(target_note, "pitch") != int_of(owner, "pitch"):
            raise Ms3Error("tie target must have the same pitch (%s -> %s)"
                           % (pitch_name(int_of(owner, "pitch")),
                              pitch_name(int_of(target_note, "pitch"))))
        old_chord = chord_at_offset(measures[old_measure], old_offset, args.voice)
        if old_chord is not None:
            for note in old_chord.findall("Note"):
                for candidate in list(note.findall("Spanner")):
                    if candidate.get("type") == "Tie" and candidate.find("prev") is not None:
                        note.remove(candidate)
        set_location(spanner, "next", count, fractions)
        prev = ET.Element("Spanner", {"type": "Tie"})
        ET.SubElement(prev, "Tie")
        set_location(prev, "prev", -count, -fractions)
        insert_before_notes(target_note, prev)
    elif kind == "chord":
        old_chord = chord_at_offset(measures[old_measure], old_offset, args.voice)
        if old_chord is not None:
            for candidate in list(old_chord.findall("Spanner")):
                if candidate.get("type") == "Slur" and candidate.find("prev") is not None:
                    old_chord.remove(candidate)
        set_location(spanner, "next", count, fractions)
        prev = ET.Element("Spanner", {"type": "Slur"})
        ET.SubElement(prev, "Slur")
        set_location(prev, "prev", -count, -fractions)
        insert_before_notes(target_chord, prev)
    else:
        set_location(spanner, "next", count, fractions)
    out = finish(sf, args)
    return edit_result(args, out, type=args.type, measure=args.measure,
                       to_measure=args.to_measure, to_chord=args.to_chord)


# -- move marks between staves / voices ---------------------------------------

MOVE_KINDS = {
    "dynamic": "Dynamic",
    "rehearsal": "RehearsalMark",
    "harmony": "Harmony",
    "tempo": "Tempo",
    "stafftext": "StaffText",
    "barline": "BarLine",
    "articulation": "Articulation",
    "lyrics": "Lyrics",
}


def insert_voice_element(voice, measure, element, tick_offset):
    position = 0
    total = Fraction(0)
    for index, child in enumerate(list(voice)):
        if total >= tick_offset:
            position = index
            break
        position = index + 1
        if child.tag in ("Chord", "Rest") and child.find("grace") is None:
            part = element_whole(child)
            if part is not None:
                total += part
    voice.insert(position, element)


def cmd_move(args):
    tag = MOVE_KINDS[args.kind]
    sf = load_score(args)
    staff = sf.staff(args.staff)
    measures = sf.measures(staff)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    voices = measure.findall("voice")
    if not 1 <= args.voice <= len(voices):
        raise Ms3Error("voice %d out of 1..%d" % (args.voice, len(voices)))
    voice = voices[args.voice - 1]

    if args.kind in ("articulation", "lyrics"):
        chords = chord_elements(measure, args.voice)
        if not 1 <= args.chord <= len(chords):
            raise Ms3Error("chord %d out of 1..%d" % (args.chord, len(chords)))
        attached = chords[args.chord - 1]
        candidates = attached.findall(tag)
        tick = (measure_start_whole(staff, args.measure - 1)
                + chord_offset_whole(measure, attached, args.voice))
    else:
        candidates = [el for el in voice if el.tag == tag]
        attached = None
        tick = None
    if not 1 <= args.index <= len(candidates):
        raise Ms3Error("%s #%d not found in that measure/voice (found %d)"
                       % (args.kind, args.index, len(candidates)))
    element = candidates[args.index - 1]
    if attached is None:
        tick = element_start_tick(staff, args.measure - 1, measure, element, args.voice)

    target_staff = sf.staff(args.to_staff)
    target_measures = sf.measures(target_staff)
    if not 1 <= args.measure <= len(target_measures):
        raise Ms3Error("target staff has no measure %d" % args.measure)
    target_measure = target_measures[args.measure - 1]
    target_voices = target_measure.findall("voice")
    if args.to_voice > len(target_voices):
        target_voice = ET.SubElement(target_measure, "voice")
    else:
        target_voice = target_voices[args.to_voice - 1]
    if attached is not None:
        target_offset = tick - measure_start_whole(target_staff, args.measure - 1)
        target_chord = chord_at_offset(target_measure, target_offset, args.to_voice)
        if target_chord is None:
            raise Ms3Error("target voice has no chord at the same beat")
        source_start = measure_start_whole(staff, args.measure - 1)
        if tick < source_start:
            raise Ms3Error("cannot determine the element position")
        attached.remove(element)
        insert_before_notes(target_chord, element)
    else:
        voice.remove(element)
        insert_voice_element(target_voice, target_measure, element,
                             tick - measure_start_whole(target_staff, args.measure - 1))
    out = finish(sf, args)
    return edit_result(args, out, kind=args.kind, measure=args.measure,
                       to_staff=args.to_staff, to_voice=args.to_voice)


# -- notes in other voices ----------------------------------------------------

REST_STEPS = [Fraction(1), Fraction(3, 4), Fraction(1, 2), Fraction(3, 8),
              Fraction(1, 4), Fraction(3, 16), Fraction(1, 8), Fraction(1, 16),
              Fraction(1, 32), Fraction(1, 64)]
REST_TYPES = {Fraction(1): "whole", Fraction(1, 2): "half", Fraction(1, 4): "quarter",
              Fraction(1, 8): "eighth", Fraction(1, 16): "16th",
              Fraction(1, 32): "32nd", Fraction(1, 64): "64th"}


def make_rest_element(value):
    for base_value, name in REST_TYPES.items():
        if value == base_value:
            rest = ET.Element("Rest")
            set_text(rest, "durationType", name)
            return rest
        if value == base_value * Fraction(3, 2):
            rest = ET.Element("Rest")
            set_text(rest, "durationType", name)
            set_text(rest, "dots", 1)
            return rest
    rest = ET.Element("Rest")
    set_text(rest, "durationType", "quarter")
    return rest


def rest_sequence(total):
    """Split a whole-note duration into standard rest values."""
    values = []
    remaining = total
    for step in REST_STEPS:
        while remaining >= step:
            values.append(step)
            remaining -= step
    if remaining > 0:
        raise Ms3Error("cannot fill a gap of %s" % total)
    return values


def rebuild_voice(voice, measure_length, chords):
    """Rewrite a voice as rests plus the given (offset, chord) pairs."""
    for child in list(voice):
        voice.remove(child)
    position = Fraction(0)
    for offset, chord in sorted(chords, key=lambda item: item[0]):
        if offset > position:
            for value in rest_sequence(offset - position):
                voice.append(make_rest_element(value))
        voice.append(chord)
        position = offset + (element_whole(chord) or Fraction(0))
    if position < measure_length:
        for value in rest_sequence(measure_length - position):
            voice.append(make_rest_element(value))


def clone_chord_for_note(chord, note):
    clone = ET.Element("Chord")
    for child in chord:
        if child.tag in ("dots", "durationType", "grace"):
            clone.append(ET.fromstring(ET.tostring(child, encoding="unicode")))
    clone.append(ET.fromstring(ET.tostring(note, encoding="unicode")))
    return clone


def cmd_voice_move(args):
    if args.from_voice == args.to_voice:
        raise Ms3Error("from-voice and to-voice must differ")
    sf = load_score(args)
    staff = sf.staff(args.staff)
    measures = sf.measures(staff)
    if not 1 <= args.measure <= len(measures):
        raise Ms3Error("measure %d out of 1..%d" % (args.measure, len(measures)))
    measure = measures[args.measure - 1]
    voices = measure.findall("voice")
    if not 1 <= args.from_voice <= len(voices):
        raise Ms3Error("from-voice %d out of 1..%d" % (args.from_voice, len(voices)))
    source_voice = voices[args.from_voice - 1]
    chords = [el for el in source_voice if el.tag == "Chord"]
    if not 1 <= args.chord <= len(chords):
        raise Ms3Error("chord %d out of 1..%d" % (args.chord, len(chords)))
    chord = chords[args.chord - 1]
    measure_length = measure_length_whole(measure, timesig_at(staff, args.measure - 1))
    offset = chord_offset_whole(measure, chord, args.from_voice)
    duration = element_whole(chord)
    if duration is None:
        raise Ms3Error("cannot determine the duration of that chord")

    carries_spanner = bool(chord.findall("Spanner")) or any(
        note.findall("Spanner") for note in chord.findall("Note"))
    if carries_spanner and not args.force:
        raise Ms3Error("the chord carries slur/tie spanners; run with --force to move it anyway")

    if args.note:
        notes = chord.findall("Note")
        if not 1 <= args.note <= len(notes):
            raise Ms3Error("note %d out of 1..%d" % (args.note, len(notes)))
        moved = clone_chord_for_note(chord, notes[args.note - 1])
        chord.remove(notes[args.note - 1])
        if not chord.findall("Note"):
            replacement = ET.Element("Rest")
            for child in chord:
                if child.tag in ("durationType", "dots"):
                    replacement.append(ET.fromstring(ET.tostring(child, encoding="unicode")))
            if replacement.find("durationType") is None:
                set_text(replacement, "durationType", "quarter")
            index = list(source_voice).index(chord)
            source_voice.remove(chord)
            source_voice.insert(index, replacement)
    else:
        moved = chord
        replacement = ET.Element("Rest")
        for child in chord:
            if child.tag in ("durationType", "dots"):
                replacement.append(ET.fromstring(ET.tostring(child, encoding="unicode")))
        if replacement.find("durationType") is None:
            set_text(replacement, "durationType", "quarter")
        index = list(source_voice).index(chord)
        source_voice.remove(chord)
        source_voice.insert(index, replacement)
    for beam in moved.findall("Beam"):
        moved.remove(beam)

    if args.to_voice <= len(voices):
        target_voice = voices[args.to_voice - 1]
        if target_voice is source_voice:
            raise Ms3Error("target voice is the source voice")
        allowed = {"Rest", "Chord"}
        blocked = [child.tag for child in target_voice if child.tag not in allowed]
        if blocked:
            raise Ms3Error("target voice already has %s; choose an empty voice "
                           "or clear it in MuseScore first" % sorted(set(blocked)))
        timeline = []
        total = Fraction(0)
        for child in target_voice:
            if child.tag == "Chord":
                timeline.append((total, child))
            part = element_whole(child) if child.tag in ("Chord", "Rest") else None
            if part is not None:
                total += part
        timeline.append((offset, moved))
        rebuild_voice(target_voice, measure_length, timeline)
    else:
        target_voice = ET.SubElement(measure, "voice")
        rebuild_voice(target_voice, measure_length, [(offset, moved)])
    out = finish(sf, args)
    return edit_result(args, out, measure=args.measure, from_voice=args.from_voice,
                       to_voice=args.to_voice, note=args.note)


def cmd_export(args):
    files = export_score(args.file, args.out, dpi=args.dpi, timeout=args.timeout,
                         musescore=args.musescore)
    payload = {"input": str(Path(args.file).resolve()), "outputs": files}
    print(json.dumps(payload, ensure_ascii=False))
    return payload


def cmd_validate(args):
    sf = load_score(args)
    issues, warnings = [], []
    staves = sf.content_staves()
    if not staves:
        issues.append("no content staff found")
    counts = [len(st.findall("Measure")) for st in staves]
    if len(set(counts)) > 1:
        issues.append("staff measure counts differ: %s" % counts)
    for idx, st in enumerate(staves, 1):
        measures = st.findall("Measure")
        for mi, measure in enumerate(measures):
            sig = timesig_at(st, mi)
            expected = measure_quarters(measure, sig)
            if not 1 <= sig[0] <= 32 or not 1 <= sig[1] <= 32:
                issues.append("staff %d measure %d: bad time signature %s" % (idx, mi + 1, sig))
            for vi, voice in enumerate(measure.findall("voice"), 1):
                beat_elements = [el for el in voice if el.tag in ("Chord", "Rest")]
                if not beat_elements:
                    continue
                if any(el.find("grace") is not None for el in beat_elements):
                    continue
                if any(el.tag == "Tuplet" or el.find("Tuplet") is not None
                       for el in voice):
                    continue
                if any(text_of(el, "durationType") == "measure" for el in beat_elements):
                    continue
                total = voice_quarters(voice)
                if abs(total - expected) > 1e-6:
                    issues.append(
                        "staff %d measure %d voice %d: %.4f quarters != %.4f expected"
                        % (idx, mi + 1, vi, total, expected))
            fifths = keysig_at(st, mi)
            if not -7 <= fifths <= 7:
                issues.append("staff %d measure %d: key signature %d fifths"
                              % (idx, mi + 1, fifths))
    if args.render:
        target = Path(args.file).with_name(Path(args.file).stem + "_render.pdf")
        files = export_score(args.file, target, timeout=args.timeout,
                             musescore=args.musescore)
        warnings.append("render ok: %s" % ", ".join(files))
    payload = {"file": str(args.file), "ok": not issues, "issues": issues,
               "warnings": warnings}
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    return 1 if issues else 0


def cmd_doctor(args):
    report = {}
    try:
        ms = find_musescore(args.musescore)
        report["musescore"] = str(ms)
    except Ms3Error as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 2
    try:
        proc = subprocess.run([str(ms), "--version"], capture_output=True, timeout=10)
        raw = (proc.stdout or b"") + (proc.stderr or b"")
        lines = [ln for ln in raw.decode("utf-8", "replace").splitlines() if ln.strip()]
        report["version"] = lines[0].strip() if lines else "unknown"
    except subprocess.TimeoutExpired:
        report["version"] = "unknown (version probe timed out; run under Full Access)"
    except Exception as exc:  # noqa: BLE001 - diagnostic output only
        report["version"] = "error: %s" % exc
    cfg = default_config_dir()
    cfg.mkdir(parents=True, exist_ok=True)
    report["config_dir"] = str(cfg)
    if not getattr(args, "smoke", False):
        report["smoke_export"] = "skipped (pass --smoke to test rendering; needs Full Access)"
        report["ok"] = True
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    smoke = cfg / "smoke.mscx"
    smoke.write_text(SMOKE_MSCX, encoding="utf-8")
    try:
        files = export_score(smoke, cfg / "smoke.pdf", timeout=args.timeout,
                             musescore=str(ms), config=cfg)
        report["smoke_export"] = {"ok": True, "files": files}
    except Ms3Error as exc:
        report["smoke_export"] = {"ok": False, "error": str(exc)}
    report["ok"] = bool(report["smoke_export"].get("ok"))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["ok"] else 1


# -- plugins -----------------------------------------------------------------

def plugin_dirs(musescore=None):
    ms = find_musescore(musescore)
    system = Path(ms).resolve().parent.parent / "plugins"
    if os.name == "nt":
        user = Path(os.environ.get("LOCALAPPDATA", "")) / "MuseScore" / "MuseScore3" / "plugins"
    else:
        user = Path.home() / ".local" / "share" / "MuseScore" / "MuseScore3" / "plugins"
    return [("system", system), ("user", user)]


def plugin_metadata(path):
    text = path.read_text(encoding="utf-8", errors="replace")
    meta = {}
    for key in ("title", "description", "version", "menuPath", "pluginType"):
        match = re.search(r'\b%s\s*:\s*"([^"]*)"' % key, text)
        if match:
            meta[key] = match.group(1)
    title = meta.get("title") or meta.get("menuPath", "").split(".")[-1]
    return meta, title or path.stem


def collect_plugins(musescore=None):
    rows = []
    for scope, base in plugin_dirs(musescore):
        if not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            if entry.name.endswith(".qml.disabled"):
                meta, title = plugin_metadata(entry)
                rows.append({"name": entry.stem, "title": title, "scope": scope,
                             "path": str(entry), "enabled": False,
                             "version": meta.get("version", ""),
                             "description": meta.get("description", "")})
                continue
            candidates = []
            if entry.is_dir():
                candidates = sorted(entry.glob("*.qml"))
            elif entry.name.endswith(".qml"):
                candidates = [entry]
            for candidate in candidates[:1]:
                meta, title = plugin_metadata(candidate)
                rows.append({"name": candidate.stem, "title": title, "scope": scope,
                             "path": str(candidate), "enabled": True,
                             "version": meta.get("version", ""),
                             "description": meta.get("description", ""),
                             "pluginType": meta.get("pluginType", "")})
    return rows


def find_plugin(rows, name, scope=None):
    matches = [row for row in rows if row["name"] == name and
               (scope in (None, "all") or row["scope"] == scope)]
    if not matches:
        raise Ms3Error("plugin %r not found (see `ms3.py plugins list`)" % name)
    return matches[0]


def cmd_plugins_list(args):
    rows = collect_plugins(args.musescore)
    if args.scope != "all":
        rows = [row for row in rows if row["scope"] == args.scope]
    if args.json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return rows
    for row in rows:
        print("%-8s %-22s %-10s %s" % (row["scope"], row["name"],
                                       "enabled" if row["enabled"] else "disabled",
                                       row["title"]))
    return rows


def cmd_plugins_show(args):
    row = find_plugin(collect_plugins(args.musescore), args.name, args.scope)
    print(json.dumps(row, ensure_ascii=False, indent=2))
    if args.source:
        print("\n--- source ---")
        print(Path(row["path"]).read_text(encoding="utf-8", errors="replace"))
    return row


def cmd_plugins_install(args):
    source = Path(args.file)
    if not source.exists():
        raise Ms3Error("file not found: %s" % source)
    if args.scope == "workspace":
        target_dir = Path.cwd() / ".ms3-plugins"
    else:
        target_dir = plugin_dirs(args.musescore)[1][1]
    target_dir.mkdir(parents=True, exist_ok=True)
    if source.is_dir():
        target = target_dir / source.name
        if target.exists():
            shutil.rmtree(target)
        shutil.copytree(source, target)
    else:
        target = target_dir / source.name
        shutil.copyfile(source, target)
    print(json.dumps({"installed": str(target), "scope": args.scope},
                     ensure_ascii=False))
    return {"installed": str(target)}


def cmd_plugins_toggle(args):
    row = find_plugin(collect_plugins(args.musescore), args.name)
    path = Path(row["path"])
    if args.enable:
        if row["enabled"]:
            print(json.dumps({"plugin": args.name, "state": "already enabled"},
                             ensure_ascii=False))
            return row
        target = path.with_name(path.name[:-len(".disabled")])
        path.rename(target)
    else:
        if not row["enabled"]:
            print(json.dumps({"plugin": args.name, "state": "already disabled"},
                             ensure_ascii=False))
            return row
        target = path.with_name(path.name + ".disabled")
        path.rename(target)
    print(json.dumps({"plugin": args.name, "path": str(target),
                      "enabled": args.enable}, ensure_ascii=False))
    return {"plugin": args.name, "enabled": args.enable}


def cmd_plugins_run(args):
    if not args.out:
        raise Ms3Error("--out is required (MuseScore must save the result)")
    row = find_plugin(collect_plugins(args.musescore), args.name)
    ms = find_musescore(args.musescore)
    cfg = default_config_dir()
    cfg.mkdir(parents=True, exist_ok=True)
    out = Path(args.out).resolve()
    if out.exists():
        out.unlink()
    argv = [str(ms), "-c", str(cfg), "-w", "-p", row["name"], "-o", str(out),
            str(Path(args.score).resolve())]
    rc = run_musescore(argv, args.timeout)
    payload = {"plugin": row["name"], "exit": rc, "output": str(out),
               "exists": out.exists(),
               "note": "CLI plugin execution only works for non-interactive plugins; "
                       "most plugins need the MuseScore GUI."}
    print(json.dumps(payload, ensure_ascii=False))
    return payload


def cmd_plugins(args):
    if args.plugin_command == "list":
        return cmd_plugins_list(args)
    if args.plugin_command == "show":
        return cmd_plugins_show(args)
    if args.plugin_command == "install":
        return cmd_plugins_install(args)
    if args.plugin_command in ("enable", "disable"):
        return cmd_plugins_toggle(args)
    if args.plugin_command == "run":
        return cmd_plugins_run(args)
    raise Ms3Error("unknown plugins subcommand")


# -- argparse ----------------------------------------------------------------

def add_edit_args(parser):
    parser.add_argument("file", help="input .mscx or .mscz")
    parser.add_argument("--out", help="output path (default: <name>_edited.<ext>)")
    parser.add_argument("--in-place", action="store_true",
                        help="overwrite the input file, keeping a .bak copy")


def build_parser():
    parser = argparse.ArgumentParser(
        prog="ms3.py",
        description="MuseScore 3 score editor: inspect, edit and render .mscx/.mscz files.")
    parser.add_argument("--version", action="version", version="ms3.py " + VERSION)
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("new", help="create a blank single-staff score")
    p.add_argument("out")
    p.add_argument("--title", default="")
    p.add_argument("--composer", default="")
    p.add_argument("--time", default="4/4")
    p.add_argument("--key", default=None)
    p.add_argument("--measures", type=int, default=8)
    p.add_argument("--instrument", default=None,
                   help="instrument id from instruments.xml, e.g. violin / flute / piano")
    p.add_argument("--musescore")

    p = sub.add_parser("compose", help="write melody/voices into measures from text notation")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, action="append", metavar="VOICE",
                   help="voice number; repeat together with --text for several voices")
    p.add_argument("--measure", type=int, default=1)
    p.add_argument("--text", action="append", required=True,
                   help="melody tokens per measure, e.g. \"G5/4 A5/4 B5/4 C6/4 | D6/2 C6/4 B5/4\"; "
                        "r/4 = rest, C4+E4+G4/8 = chord, trailing dot = dotted; "
                        "repeat with --voice to write several voices at once")

    p = sub.add_parser("info", help="summarize a score (JSON with --json)")
    p.add_argument("file")
    p.add_argument("--json", action="store_true")

    p = sub.add_parser("dump", help="list note pitches measure by measure")
    p.add_argument("file")
    p.add_argument("--staff", type=int)
    p.add_argument("--measures", help="e.g. 1-8 or 3,5,9")

    p = sub.add_parser("metadata", help="read or set metaTag values")
    add_edit_args(p)
    p.add_argument("--set", action="append", metavar="KEY=VALUE")

    p = sub.add_parser("text", help="edit title/composer style texts in the first VBox")
    add_edit_args(p)
    p.add_argument("--style", required=True)
    p.add_argument("--value", required=True)
    p.add_argument("--staff", type=int)

    p = sub.add_parser("tempo", help="set the tempo marking of one measure")
    add_edit_args(p)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--bpm", type=int, required=True)
    p.add_argument("--text", help="marking text, default 'quarter-note = BPM'")
    p.add_argument("--staff", type=int, default=1)

    p = sub.add_parser("keysig", help="insert a key signature at a measure start")
    add_edit_args(p)
    p.add_argument("--measure", type=int, required=True)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--key", help="e.g. C, G, F, Bb, Eb, F#")
    group.add_argument("--fifths", type=int)
    p.add_argument("--staff", type=int)

    p = sub.add_parser("timesig", help="insert a time signature at a measure start")
    add_edit_args(p)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--num", type=int, required=True)
    p.add_argument("--den", type=int, required=True)
    p.add_argument("--staff", type=int)

    p = sub.add_parser("measures", help="append or drop trailing measures")
    add_edit_args(p)
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--add", type=int)
    group.add_argument("--remove", type=int)
    p.add_argument("--force", action="store_true")

    p = sub.add_parser("transpose", help="transpose notes and key signatures")
    add_edit_args(p)
    p.add_argument("--semitones", type=int, required=True)
    p.add_argument("--staff", type=int)
    p.add_argument("--measures", help="limit to measures, e.g. 1-8")

    p = sub.add_parser("lyrics", help="set the lyric syllable of one chord")
    add_edit_args(p)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--chord", type=int, default=1)
    p.add_argument("--verse", type=int, default=1)
    p.add_argument("--text", required=True)
    p.add_argument("--syllabic", default="single",
                   choices=["single", "begin", "middle", "end"])

    p = sub.add_parser("pitch", help="set or shift one note pitch")
    add_edit_args(p)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--chord", type=int, default=1)
    p.add_argument("--note", type=int, default=1)
    group = p.add_mutually_exclusive_group()
    group.add_argument("--value", type=int)
    group.add_argument("--transpose", type=int)

    p = sub.add_parser("slur", help="add a slur between two chords")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--from-measure", type=int, required=True)
    p.add_argument("--from-chord", type=int, default=1)
    p.add_argument("--to-measure", type=int, required=True)
    p.add_argument("--to-chord", type=int, default=1)
    p.add_argument("--up", action="store_true", help="force the slur above the notes")

    p = sub.add_parser("dynamic", help="insert a dynamic marking at a chord")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--chord", type=int, default=1)
    p.add_argument("--type", required=True,
                   choices=sorted(DYNAMIC_VELOCITY))
    p.add_argument("--velocity", type=int)

    p = sub.add_parser("articulation", help="insert an articulation on a chord")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--chord", type=int, default=1)
    p.add_argument("--type", required=True, choices=sorted(ARTICULATIONS),
                   help="shorthand (staccato/accent/tenuto/marcato/... or -below variant)")

    p = sub.add_parser("grace", help="insert a grace note before a chord")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--chord", type=int, default=1)
    p.add_argument("--pitch", type=int, required=True, help="MIDI pitch, C4=60")
    p.add_argument("--type", choices=GRACE_TYPES, default="acciaccatura")
    p.add_argument("--duration", choices=("eighth", "16th"), default="eighth")

    p = sub.add_parser("arpeggio", help="add an arpeggio sign to a chord")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--chord", type=int, default=1)
    p.add_argument("--direction", choices=("up", "down"), default="up")

    p = sub.add_parser("glissando", help="add a glissando/slide between two chords")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--from-measure", type=int, required=True)
    p.add_argument("--from-chord", type=int, default=1)
    p.add_argument("--to-measure", type=int, required=True)
    p.add_argument("--to-chord", type=int, default=1)
    p.add_argument("--note", type=int, default=1,
                   help="which note of the start chord carries the line")

    p = sub.add_parser("harmony", help="insert a chord symbol at a measure start")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--symbol", required=True,
                   help="chord symbol such as Dm, A7, Bb, Fmaj7, C#dim")

    p = sub.add_parser("duration", help="change a chord duration and reflow following rests")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--chord", type=int, default=1)
    p.add_argument("--value", required=True, choices=sorted(DURATION_VALUE_NAMES))
    p.add_argument("--dots", type=int, default=0, choices=(0, 1, 2))

    p = sub.add_parser("layout", help="insert a system or page break after a measure")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--type", choices=("line", "page"), default="line")

    p = sub.add_parser("repeat", help="write a repeat sign on a measure")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--type", choices=("start", "end"), default="end")
    p.add_argument("--count", type=int, default=2,
                   help="play count for --type end")

    p = sub.add_parser("jump", help="insert segno/fine/D.C./D.S. navigation marks")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--type", choices=("dc", "ds", "fine", "segno"), required=True)
    p.add_argument("--text")

    p = sub.add_parser("volta", help="add a volta bracket (1./2. ending)")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--length", type=int, default=1)
    p.add_argument("--text", default="1.")
    p.add_argument("--endings", default="1")

    p = sub.add_parser("pickup", help="mark the first measure as a pickup (anacrusis)")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--beats", required=True, help="pickup length, e.g. 1/4 or 3/8")

    p = sub.add_parser("tuplet", help="wrap a range of chords into a tuplet")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--first", type=int, default=1)
    p.add_argument("--last", type=int, default=3)
    p.add_argument("--actual", type=int, default=3)
    p.add_argument("--normal", type=int, default=2)
    p.add_argument("--base", default="eighth")
    p.add_argument("--text")

    p = sub.add_parser("check", help="report parallel fifths/octaves, voice crossing, range")
    p.add_argument("file")
    p.add_argument("--instrument", choices=("piano", "all"), default="all")

    p = sub.add_parser("rehearsal", help="insert a rehearsal mark at a measure start")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--text", required=True)

    p = sub.add_parser("barline", help="insert a barline at a measure start or end")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--type", required=True, choices=list(BARLINE_TYPES))
    p.add_argument("--at", choices=("start", "end"), default="end")

    p = sub.add_parser("instrument", help="change or rename the instrument of a staff")
    add_edit_args(p)
    p.add_argument("--staff", type=int, required=True)
    p.add_argument("--id", help="instrument id or musicXMLid, e.g. flute / wind.flutes.flute")
    p.add_argument("--long-name")
    p.add_argument("--short-name")
    p.add_argument("--track-name")
    p.add_argument("--musescore")

    p = sub.add_parser("instruments", help="search instruments.xml")
    p.add_argument("--query", default="")
    p.add_argument("--musescore")

    p = sub.add_parser("spanner", help="list or retarget spanner ranges (slur/tie/hairpin/ottava)")
    sp = p.add_subparsers(dest="spanner_command", required=True)
    q = sp.add_parser("list", help="list spanners with their current range")
    q.add_argument("file")
    q.add_argument("--type")
    q.add_argument("--staff", type=int)
    q.add_argument("--json", action="store_true")
    q = sp.add_parser("retarget", help="move the end of an existing spanner")
    add_edit_args(q)
    q.add_argument("--type", required=True)
    q.add_argument("--staff", type=int, default=1)
    q.add_argument("--voice", type=int, default=1)
    q.add_argument("--measure", type=int, required=True)
    q.add_argument("--chord", type=int, default=1)
    q.add_argument("--note", type=int, default=1)
    q.add_argument("--to-measure", type=int, required=True)
    q.add_argument("--to-chord", type=int, default=1)
    q.add_argument("--to-note", type=int, default=1)

    p = sub.add_parser("move", help="move a mark to another staff or voice")
    add_edit_args(p)
    p.add_argument("--kind", required=True, choices=sorted(MOVE_KINDS))
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--voice", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--chord", type=int, default=1)
    p.add_argument("--index", type=int, default=1)
    p.add_argument("--to-staff", type=int, required=True)
    p.add_argument("--to-voice", type=int, default=1)

    p = sub.add_parser("voice", help="move a chord or note into another voice")
    add_edit_args(p)
    p.add_argument("--staff", type=int, default=1)
    p.add_argument("--measure", type=int, required=True)
    p.add_argument("--from-voice", type=int, default=1)
    p.add_argument("--to-voice", type=int, required=True)
    p.add_argument("--chord", type=int, default=1)
    p.add_argument("--note", type=int)
    p.add_argument("--force", action="store_true")

    p = sub.add_parser("plugins", help="list, inspect, install, enable or run MuseScore 3 plugins")
    sub2 = p.add_subparsers(dest="plugin_command", required=True)
    q = sub2.add_parser("list", help="list installed plugins")
    q.add_argument("--scope", choices=("all", "system", "user"), default="all")
    q.add_argument("--json", action="store_true")
    q.add_argument("--musescore")
    q = sub2.add_parser("show", help="show plugin metadata (and source with --source)")
    q.add_argument("name")
    q.add_argument("--scope", choices=("all", "system", "user"), default="all")
    q.add_argument("--source", action="store_true")
    q.add_argument("--musescore")
    q = sub2.add_parser("install", help="copy a .qml plugin into the user or workspace plugin folder")
    q.add_argument("file")
    q.add_argument("--scope", choices=("user", "workspace"), default="user")
    q.add_argument("--musescore")
    for action in ("enable", "disable"):
        q = sub2.add_parser(action, help="%s a plugin by renaming its .qml file" % action)
        q.add_argument("name")
        q.add_argument("--musescore")
    q = sub2.add_parser("run", help="run a plugin headlessly (non-interactive plugins only)")
    q.add_argument("name")
    q.add_argument("--score", required=True)
    q.add_argument("--out", required=True)
    q.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    q.add_argument("--musescore")

    p = sub.add_parser("export", help="render with MuseScore 3 (pdf/png/svg/mscz/musicxml/midi)")
    p.add_argument("file")
    p.add_argument("out")
    p.add_argument("--dpi", type=int, default=120)
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    p.add_argument("--musescore")

    p = sub.add_parser("validate", help="check score structure, optionally render it")
    p.add_argument("file")
    p.add_argument("--render", action="store_true")
    p.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)
    p.add_argument("--musescore")

    p = sub.add_parser("doctor", help="check the MuseScore 3 installation and export path")
    p.add_argument("--smoke", action="store_true",
                   help="also run a PDF export smoke test (needs Full Access in DSH)")
    p.add_argument("--timeout", type=int, default=120)
    p.add_argument("--musescore")
    return parser


def cmd_spanner(args):
    if args.spanner_command == "list":
        return cmd_spanner_list(args)
    if args.spanner_command == "retarget":
        return cmd_spanner_retarget(args)
    raise Ms3Error("unknown spanner subcommand")


def main(argv=None):
    try:
        sys.stdout.reconfigure(encoding="utf-8")
        sys.stderr.reconfigure(encoding="utf-8")
    except Exception:  # noqa: BLE001 - best effort on older consoles
        pass
    parser = build_parser()
    args = parser.parse_args(argv)
    dispatch = {
        "new": cmd_new,
        "compose": cmd_compose,
        "info": cmd_info,
        "dump": cmd_dump,
        "metadata": cmd_metadata,
        "text": cmd_text,
        "tempo": cmd_tempo,
        "keysig": cmd_keysig,
        "timesig": cmd_timesig,
        "measures": cmd_measures,
        "transpose": cmd_transpose,
        "lyrics": cmd_lyrics,
        "pitch": cmd_pitch,
        "instrument": cmd_instrument,
        "instruments": cmd_instruments,
        "slur": cmd_slur,
        "dynamic": cmd_dynamic,
        "articulation": cmd_articulation,
        "grace": cmd_grace,
        "arpeggio": cmd_arpeggio,
        "glissando": cmd_glissando,
        "harmony": cmd_harmony,
        "duration": cmd_duration,
        "layout": cmd_layout,
        "repeat": cmd_repeat,
        "jump": cmd_jump,
        "volta": cmd_volta,
        "pickup": cmd_pickup,
        "tuplet": cmd_tuplet,
        "check": cmd_check,
        "rehearsal": cmd_rehearsal,
        "barline": cmd_barline,
        "spanner": cmd_spanner,
        "move": cmd_move,
        "voice": cmd_voice_move,
        "plugins": cmd_plugins,
        "export": cmd_export,
        "validate": cmd_validate,
        "doctor": cmd_doctor,
    }
    try:
        result = dispatch[args.command](args)
        if args.command in ("validate", "doctor", "check") and isinstance(result, int):
            return result
        return 0
    except Ms3Error as exc:
        eprint("error: %s" % exc)
        return 2
    except FileNotFoundError as exc:
        eprint("error: file not found: %s" % exc)
        return 2


if __name__ == "__main__":
    sys.exit(main())
