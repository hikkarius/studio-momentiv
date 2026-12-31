"""Background music for vertical clips («Музика»): the tracks, the clip's music settings and the ffmpeg audio graph.

Tracks: the built-in ones live in assets/music (ids «lib:<file stem>», described in tracks.json); the user's own ones in
web_uploads/music (ids «up:<file name>»). The clean 16:9 clip never gets music, only the 9:16 render.
"""
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional

LIB_DIR = Path(__file__).resolve().parent / "assets" / "music"
USER_DIR = Path("web_uploads") / "music"
AUDIO_EXTS = (".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac")
MAX_UPLOAD = 40 * 1024 * 1024
FADE_IN, FADE_OUT = 0.5, 1.5
DEFAULTS = {"on": False, "track": None, "vol": 25, "speed": 100, "start": 0.0, "duck": True}
_ID = re.compile(r"(lib|up):[^\\/:*?\"<>|\x00-\x1f]{1,120}")


def _num(v: Any, default: float, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


def normalize(raw: Any) -> Optional[Dict[str, Any]]:
    """Cleans a clip's music settings; None when the clip has none (so untouched clips keep their cached renders)."""
    if not isinstance(raw, dict):
        return None
    track = str(raw.get("track") or "")
    if not _ID.fullmatch(track) or ".." in track:
        track = ""
    return {"on": bool(raw.get("on", False)) and bool(track), "track": track or None,
            "vol": int(round(_num(raw.get("vol"), DEFAULTS["vol"], 0, 100))),
            "speed": int(round(_num(raw.get("speed"), 100, 50, 125))),
            "start": round(_num(raw.get("start"), 0.0, 0, 3600), 1),
            "duck": bool(raw.get("duck", True))}


def library() -> List[Dict[str, Any]]:
    """The built-in tracks that are really on disk."""
    try:
        meta = json.loads((LIB_DIR / "tracks.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for item in meta if isinstance(meta, list) else []:
        f = LIB_DIR / str(item.get("file", ""))
        if f.is_file():
            out.append({"id": "lib:" + f.stem, "name": item.get("name", f.stem), "mood": item.get("mood", ""),
                        "seconds": item.get("seconds"), "author": item.get("author", ""), "license": item.get("license", "")})
    return out


def mine(user_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    """The user's own uploaded tracks, newest first."""
    user_dir = Path(user_dir or USER_DIR)
    if not user_dir.is_dir():
        return []
    files = sorted((f for f in user_dir.iterdir() if f.is_file() and f.suffix.lower() in AUDIO_EXTS),
                   key=lambda f: f.stat().st_mtime, reverse=True)
    return [{"id": "up:" + f.name, "name": display_name(f.name)} for f in files]


def display_name(file_name: str) -> str:
    """«a1b2c3d4e5_my song.mp3» → «my song»."""
    stem = Path(file_name).stem
    return re.sub(r"^[0-9a-f]{10}_", "", stem) or stem


def resolve(track_id: Optional[str], user_dir: Optional[Path] = None) -> Optional[Path]:
    """The file of a track id, only when it really sits inside its own folder."""
    if not track_id or not _ID.fullmatch(track_id):
        return None
    kind, _, name = track_id.partition(":")
    if kind == "lib":
        base = LIB_DIR.resolve()
        candidates = [base / (name + ext) for ext in AUDIO_EXTS]
    else:
        base = Path(user_dir or USER_DIR).resolve()
        candidates = [base / name]
    for p in candidates:
        p = p.resolve()
        if p.is_relative_to(base) and p.is_file():
            return p
    return None


def active(m: Optional[Dict[str, Any]]) -> bool:
    return bool(m and m.get("on") and m.get("track"))


def input_args(m: Dict[str, Any], path: Path) -> List[str]:
    """ffmpeg input options of the track: a loop (tracks are shorter than clips), starting at the chosen second."""
    args = ["-stream_loop", "-1"]
    if m.get("start"):
        args += ["-ss", f"{float(m['start']):.1f}"]
    return args + ["-i", str(path)]


def graph(m: Dict[str, Any], music_idx: int, duration: float, speech: Optional[str]) -> str:
    """Audio filter graph ending in [aout]: the track (volume, speed, fades) mixed under the speech label `speech`
    (like "[sp]"; None for a clip without sound). With «duck» the track sinks while someone talks."""
    dur = max(1.0, float(duration))
    fade_out = min(FADE_OUT, dur / 2)
    tempo = int(m.get("speed", 100)) / 100
    chain = [f"[{music_idx}:a]aformat=channel_layouts=stereo"]
    if abs(tempo - 1) > 0.005:
        chain.append(f"atempo={tempo:.3f}")
    chain += [f"volume={int(m.get('vol', 25)) / 100:.3f}", f"afade=t=in:d={FADE_IN}",
              f"afade=t=out:st={max(0.0, dur - fade_out):.2f}:d={fade_out:.2f}", "aresample=48000"]
    g = ",".join(chain) + "[mu]"
    if not speech:
        return g + ";[mu]anull[aout]"
    g += f";{speech}aformat=channel_layouts=stereo,aresample=48000[sp0]"
    if m.get("duck", True):
        g += (";[sp0]asplit=2[sp1][sc];[mu][sc]sidechaincompress=threshold=0.02:ratio=10:attack=20:release=600[mud]"
              ";[sp1][mud]amix=inputs=2:duration=first:dropout_transition=0,volume=2[aout]")
    else:
        g += ";[sp0][mu]amix=inputs=2:duration=first:dropout_transition=0,volume=2[aout]"
    return g
