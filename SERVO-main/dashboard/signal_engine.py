"""Turn (almost) any file into motion for the 4 servos.

Supported inputs (auto-detected, every loader falls back to the next one):
  * Tables:  CSV / TSV / TXT / DAT / LOG (any delimiter, OpenBCI '%' headers,
             Muse/Mind-Monitor, time columns, comment lines), Excel (xlsx/xls/ods)
  * EEG:     EDF / BDF (European Data Format), NPY / NPZ, MATLAB .mat (v5)
  * JSON:    arrays, arrays of rows/objects, {"data": ..., "fs": ...}
  * Audio:   WAV  -> loudness / bass / treble / brightness
  * Images:  PNG / JPG / BMP / GIF / TIFF / WEBP -> scanned left-to-right
  * Text:    prose, PDF (PyMuPDF), DOCX -> letter / word length / vowels / pauses
  * Anything else: raw bytes -> byte value / entropy / printable / zero runs

Each dataset is a list of channels (1-D float arrays with their own sample
rate). A *mapping* picks a channel + feature for each servo. compute_motion()
turns that into a (frames x 4) array of angles.
"""

from __future__ import annotations

import csv
import io
import json
import math
import re
import warnings
import zipfile
from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from config import SERVOS

MODES = ["raw", "envelope", "delta", "theta", "alpha", "beta", "gamma", "focus", "relax"]
BANDS = {"delta": (1.0, 4.0), "theta": (4.0, 8.0), "alpha": (8.0, 13.0), "beta": (13.0, 30.0), "gamma": (30.0, 45.0)}
MAX_FRAMES = 20000
MIN_DT = 0.05            # motion frame period (20 frames/s at 1x)
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp", ".ico"}
EXCEL_EXT = {".xlsx", ".xlsm", ".xls", ".ods"}
EDF_EXT = {".edf", ".bdf", ".rec"}


# ============================================================================
# Data containers
# ============================================================================
@dataclass
class Dataset:
    name: str
    kind: str
    channels: list
    data: list                    # list[np.ndarray]
    fs: list                      # list[float]
    fs_known: bool = True
    info: dict = field(default_factory=dict)
    suggested: list | None = None  # loader-specific mapping suggestion

    @property
    def duration(self) -> float:
        if not self.data:
            return 0.0
        return max(len(d) / f for d, f in zip(self.data, self.fs))

    def summary(self) -> dict:
        n0 = len(self.data[0]) if self.data else 0
        return {
            "name": self.name,
            "kind": self.kind,
            "channels": [str(c) for c in self.channels[:512]],
            "n_channels": len(self.channels),
            "samples": int(n0),
            "fs": round(float(self.fs[0]), 4) if self.fs else 0,
            "fs_known": self.fs_known,
            "duration": round(self.duration, 3),
            "info": {k: str(v) for k, v in self.info.items()},
        }


@dataclass
class Motion:
    dt: float
    angles: np.ndarray            # (N, 4) degrees
    norm: np.ndarray              # (N, 4) 0..1 control signal

    @property
    def duration(self) -> float:
        return len(self.angles) * self.dt


def _mk(name, kind, chans, arrays, fs, fs_known=True, info=None, suggested=None) -> Dataset:
    arrays = [np.nan_to_num(np.asarray(a, dtype=np.float64)) for a in arrays]
    if not isinstance(fs, (list, tuple)):
        fs = [float(fs)] * len(arrays)
    return Dataset(name, kind, list(chans), arrays, [float(f) for f in fs], fs_known, info or {}, suggested)


def _m(ch, mode="raw", invert=False, binary=False, servo=0):
    s = SERVOS[servo]
    return {"channel": int(ch), "mode": mode, "invert": bool(invert), "binary": bool(binary), "min": s["min"], "max": s["max"]}


# ============================================================================
# Entry point
# ============================================================================
def load_file(name: str, raw: bytes) -> Dataset:
    ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
    notes = []

    def attempt(fn, *a):
        try:
            return fn(*a)
        except Exception as exc:  # noqa: BLE001 - every loader may fail, fall through
            notes.append(f"{fn.__name__}: {exc.__class__.__name__}: {exc}")
            return None

    ds = None
    if ext in EDF_EXT or raw[:8] in (b"0       ", b"\xffBIOSEMI"):
        ds = attempt(_load_edf, name, raw)
    if ds is None and (ext in (".npy", ".npz") or raw[:6] == b"\x93NUMPY"):
        ds = attempt(_load_npy, name, raw)
    if ds is None and ext == ".mat":
        ds = attempt(_load_mat, name, raw)
    if ds is None and (ext == ".wav" or (raw[:4] == b"RIFF" and raw[8:12] == b"WAVE")):
        ds = attempt(_load_wav, name, raw)
    if ds is None and ext in EXCEL_EXT:
        ds = attempt(_load_excel, name, raw)
    if ds is None and (ext == ".pdf" or raw[:5] == b"%PDF-"):
        ds = attempt(_load_pdf, name, raw)
    if ds is None and ext == ".docx":
        ds = attempt(_load_docx, name, raw)
    if ds is None and ext in IMAGE_EXT:
        ds = attempt(_load_image, name, raw)

    if ds is None:
        text = _as_text(raw)
        if text is not None:
            if ext == ".json" or text.lstrip()[:1] in ("{", "["):
                ds = attempt(_load_json, name, text)
            if ds is None:
                ds = attempt(_load_table_text, name, text)
            if ds is None:
                ds = attempt(_load_text, name, text, "text")
    if ds is None and ext not in IMAGE_EXT:
        ds = attempt(_load_image, name, raw)       # images with odd extensions
    if ds is None:
        ds = _load_bytes(name, raw)

    if notes:
        ds.info.setdefault("fallbacks", " | ".join(notes)[:400])
    ds.info.setdefault("size", f"{len(raw):,} bytes")
    return ds


def _as_text(raw: bytes) -> str | None:
    head = raw[:65536]
    if b"\x00" in head:
        # UTF-16 text files contain NULs, try BOM first
        if head[:2] in (b"\xff\xfe", b"\xfe\xff"):
            try:
                return raw.decode("utf-16")
            except UnicodeDecodeError:
                return None
        return None
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    sample = text[:20000]
    if not sample:
        return None
    ctrl = sum(1 for ch in sample if ord(ch) < 32 and ch not in "\r\n\t\f")
    return text if ctrl / len(sample) < 0.02 else None


# ============================================================================
# Tables (CSV/TSV/TXT/Excel/JSON-as-table)
# ============================================================================
_TIME_RE = re.compile(r"(^t$|^time|timestamp|^sec|seconds|^ms$|millis|elapsed|^epoch|_time$|time_)", re.I)
_INDEX_RE = re.compile(r"(index|^sample|counter|packet|^id$|^n$|^no\.?$|^#$)", re.I)
_FS_RE = re.compile(r"(?:sample|sampling)[\s_-]*(?:rate|freq\w*)\s*[=:]?\s*([\d.]+)|\bfs\s*[=:]\s*([\d.]+)|\bsrate\s*[=:]\s*([\d.]+)", re.I)


def _detect_delim(lines):
    best, best_score = None, 0
    for d in [",", ";", "\t", "|"]:
        counts = [ln.count(d) for ln in lines]
        if not counts or min(counts) == 0:
            continue
        mode = max(set(counts), key=counts.count)
        score = counts.count(mode) * mode
        if score > best_score:
            best, best_score = d, score
    return best or r"\s+"


def _num_frac(series) -> float:
    s = series.dropna()
    s = s[s.astype(str).str.strip() != ""]
    if len(s) == 0:
        return 0.0
    return float(pd.to_numeric(s.astype(str).str.strip(), errors="coerce").notna().mean())


def _load_table_text(name, text, kind="table"):
    lines = text.splitlines()
    comment_prefix = ("%", "#", "//", ";")
    comments = [ln for ln in lines[:300] if ln.lstrip().startswith(comment_prefix)]
    body = [ln for ln in lines if ln.strip() and not ln.lstrip().startswith(comment_prefix)]
    if len(body) < 3:
        return None

    delim = _detect_delim(body[1:40] or body[:40])
    read_kw = dict(sep=delim, header=None, dtype=str, skipinitialspace=True, on_bad_lines="skip")
    if delim not in (r"\s+",):
        read_kw["engine"] = "c"
    df = pd.read_csv(io.StringIO("\n".join(body)), **read_kw)
    if df.shape[0] < 3:
        return None

    # Header row?
    first = df.iloc[0].astype(str).str.strip()
    numeric_first = pd.to_numeric(first, errors="coerce").notna().mean()
    if numeric_first < 0.5:
        names = [c if c and c.lower() != "nan" else f"col{i}" for i, c in enumerate(first)]
        df = df.iloc[1:].reset_index(drop=True)
    else:
        names = [f"ch{i}" for i in range(df.shape[1])]
    df.columns = _dedupe(names)

    time_s = None
    time_col = None
    numeric = {}
    for col in df.columns:
        s = df[col]
        frac = _num_frac(s)
        if frac >= 0.8:
            numeric[col] = pd.to_numeric(s.astype(str).str.strip(), errors="coerce")
        elif time_s is None and (_TIME_RE.search(col) or frac < 0.2):
            with warnings.catch_warnings():
                warnings.simplefilter("ignore")
                dt = pd.to_datetime(s, errors="coerce", format="mixed")
            if dt.notna().mean() >= 0.8:
                time_s = (dt - dt.dropna().iloc[0]).dt.total_seconds().to_numpy()
                time_col = col

    if not numeric:
        return None

    # Time & index columns are not motion channels
    index_cols = []
    for col, s in numeric.items():
        if time_s is None and _TIME_RE.search(col):
            time_col, time_s = col, _time_to_seconds(col, s.to_numpy(dtype=float))
            continue
        v = s.dropna().to_numpy()
        if _INDEX_RE.search(col) and len(v) > 2:
            index_cols.append(col)
    chans = [c for c in numeric if c != time_col and c not in index_cols]
    if not chans:
        chans = [c for c in numeric if c != time_col] or list(numeric)

    fs, fs_known, fs_src = None, False, ""
    if time_s is not None:
        d = np.diff(time_s[np.isfinite(time_s)])
        d = d[d > 0]
        if len(d):
            fs = 1.0 / float(np.median(d))
            fs_known, fs_src = True, f"time column '{time_col}'"
    for ln in comments:
        mt = _FS_RE.search(ln)
        if mt:
            fs = float(next(g for g in mt.groups() if g))
            fs_known, fs_src = True, "file header"
            break
    n = len(df)
    if not fs or not math.isfinite(fs) or fs <= 0:
        fs = 250.0 if n >= 2000 else float(min(50.0, max(1.0, n / 30.0)))
        fs_known, fs_src = False, "guessed (edit Sample rate)"

    arrays = [numeric[c].ffill().bfill().fillna(0).to_numpy(dtype=float) for c in chans]
    info = {"loader": "table", "delimiter": repr(delim), "rows": n, "fs_source": fs_src}
    if time_col:
        info["time_column"] = time_col
    if index_cols:
        info["ignored_columns"] = ", ".join(index_cols)
    return _mk(name, kind, chans, arrays, fs, fs_known, info)


def _time_to_seconds(col, v):
    v = v.astype(float)
    name = col.lower()
    med = np.nanmedian(np.abs(v)) if len(v) else 0
    if "us" in name or "micro" in name:
        return v / 1e6
    if "ms" in name or "milli" in name or med > 1e11:
        return v / 1e3
    return v


def _dedupe(names):
    seen, out = {}, []
    for n in names:
        n = str(n).strip() or "col"
        if n in seen:
            seen[n] += 1
            n = f"{n}_{seen[n]}"
        else:
            seen[n] = 0
        out.append(n)
    return out


def _load_excel(name, raw):
    df = pd.read_excel(io.BytesIO(raw), header=None, dtype=str)
    text = df.to_csv(index=False, header=False)
    ds = _load_table_text(name, text, "excel")
    if ds:
        ds.info["loader"] = "excel (first sheet)"
    return ds


def _load_json(name, text):
    obj = json.loads(text)
    fs = _find_fs(obj)
    df = _json_frame(obj)
    if df is None or df.empty:
        return None
    csv_text = df.to_csv(index=False)
    if fs:
        csv_text = f"% sampling rate = {fs}\n" + csv_text
    ds = _load_table_text(name, csv_text, "json")
    if ds:
        ds.info["loader"] = "json"
    return ds


def _find_fs(obj, depth=0):
    if depth > 4:
        return None
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in ("fs", "sfreq", "srate", "sampling_rate", "sample_rate", "samplerate", "sampling_frequency", "hz") and isinstance(v, (int, float)):
                return float(v)
        for v in obj.values():
            r = _find_fs(v, depth + 1)
            if r:
                return r
    return None


def _is_num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _json_frame(obj, depth=0):
    if depth > 6:
        return None
    if isinstance(obj, dict):
        for k in ("data", "samples", "signals", "values", "eeg", "channels", "records", "readings", "series"):
            if k in obj:
                r = _json_frame(obj[k], depth + 1)
                if r is not None:
                    return r
        cols = {k: v for k, v in obj.items() if isinstance(v, list) and len(v) > 1 and all(_is_num(x) for x in v[:50])}
        if cols:
            return pd.DataFrame({k: pd.Series(v, dtype=float) for k, v in cols.items()})
        for v in obj.values():
            r = _json_frame(v, depth + 1)
            if r is not None:
                return r
        return None
    if isinstance(obj, list) and obj:
        if all(_is_num(x) for x in obj[:200]):
            return pd.DataFrame({"value": obj})
        if all(isinstance(r, list) for r in obj[:50]) and all(_is_num(x) for x in obj[0][:50]):
            arr = pd.DataFrame(obj)
            if arr.shape[0] < arr.shape[1] and arr.shape[0] <= 64:
                arr = arr.T  # channel-major -> sample-major
            arr.columns = [f"ch{i}" for i in range(arr.shape[1])]
            return arr
        if all(isinstance(r, dict) for r in obj[:50]):
            return pd.json_normalize(obj)
    return None


# ============================================================================
# EEG / scientific formats
# ============================================================================
def _load_edf(name, raw):
    hdr = raw[:256].decode("latin-1")
    is_bdf = raw[0] == 0xFF
    header_bytes = int(hdr[184:192])
    n_rec = int(hdr[236:244])
    rec_dur = float(hdr[244:252]) or 1.0
    ns = int(hdr[252:256])
    pos = 256

    def fields(width, conv=str):
        nonlocal pos
        out = [raw[pos + i * width: pos + (i + 1) * width].decode("latin-1").strip() for i in range(ns)]
        pos += width * ns
        return [conv(x) if x else conv("0") for x in out]

    labels = fields(16)
    fields(80)                         # transducer
    units = fields(8)
    pmin, pmax = fields(8, float), fields(8, float)
    dmin, dmax = fields(8, float), fields(8, float)
    fields(80)                         # prefilter
    nsamp = fields(8, int)
    bps = 3 if is_bdf else 2
    rec_size = sum(nsamp) * bps
    body = raw[header_bytes:]
    avail = len(body) // rec_size
    n_rec = avail if n_rec <= 0 else min(n_rec, avail)
    body = body[: n_rec * rec_size]
    total = sum(nsamp)
    if is_bdf:
        b = np.frombuffer(body, np.uint8).reshape(n_rec, total, 3).astype(np.int32)
        vals = b[..., 0] | (b[..., 1] << 8) | (b[..., 2] << 16)
        vals = np.where(vals >= 1 << 23, vals - (1 << 24), vals)
    else:
        vals = np.frombuffer(body, "<i2").reshape(n_rec, total).astype(np.int32)

    chans, arrays, fss = [], [], []
    off = 0
    for i in range(ns):
        seg = vals[:, off: off + nsamp[i]].reshape(-1).astype(np.float64)
        off += nsamp[i]
        if "annotation" in labels[i].lower():
            continue
        scale = (pmax[i] - pmin[i]) / ((dmax[i] - dmin[i]) or 1.0)
        arrays.append((seg - dmin[i]) * scale + pmin[i])
        chans.append(labels[i] or f"ch{i}")
        fss.append(nsamp[i] / rec_dur)
    if not arrays:
        return None
    info = {"loader": "BDF" if is_bdf else "EDF", "records": n_rec, "record_s": rec_dur,
            "units": ", ".join(sorted(set(u for u in units if u)))}
    return _mk(name, "eeg", chans, arrays, fss, True, info)


def _array_to_dataset(name, arr, kind, info, fs=None):
    arr = np.asarray(arr)
    if arr.dtype == object or arr.size == 0 or not np.issubdtype(arr.dtype, np.number):
        return None
    arr = arr.astype(np.float64)
    if arr.ndim == 1:
        arr = arr[None, :]
    elif arr.ndim > 2:
        arr = arr.reshape(-1, arr.shape[-1])
    if arr.shape[0] > arr.shape[1]:
        arr = arr.T                       # (samples, ch) -> (ch, samples)
    arr = arr[:256]
    n = arr.shape[1]
    fs_known = bool(fs)
    if not fs:
        fs = 250.0 if n >= 2000 else float(min(50.0, max(1.0, n / 30.0)))
    info = dict(info, shape=str(arr.shape), fs_source="file" if fs_known else "guessed (edit Sample rate)")
    return _mk(name, kind, [f"ch{i}" for i in range(arr.shape[0])], list(arr), fs, fs_known, info)


def _load_npy(name, raw):
    obj = np.load(io.BytesIO(raw), allow_pickle=False)
    fs = None
    if isinstance(obj, np.lib.npyio.NpzFile):
        arrays = {k: obj[k] for k in obj.files}
        for k, v in arrays.items():
            if k.lower() in ("fs", "sfreq", "srate", "sampling_rate") and v.size == 1:
                fs = float(v)
        cands = [v for v in arrays.values() if v.size > 1 and np.issubdtype(v.dtype, np.number)]
        if not cands:
            return None
        obj = max(cands, key=lambda v: v.size)
    return _array_to_dataset(name, obj, "array", {"loader": "numpy"}, fs)


def _load_mat(name, raw):
    from scipy.io import loadmat
    mat = loadmat(io.BytesIO(raw), squeeze_me=True, struct_as_record=False)
    fs, best = None, None
    flat = {}
    for k, v in mat.items():
        if k.startswith("__"):
            continue
        if hasattr(v, "_fieldnames"):     # MATLAB struct (e.g. EEGLAB EEG.data / EEG.srate)
            for f in v._fieldnames:
                flat[f"{k}.{f}"] = getattr(v, f)
        else:
            flat[k] = v
    for k, v in flat.items():
        key = k.split(".")[-1].lower()
        if key in ("fs", "srate", "sfreq", "sampling_rate", "samplerate") and np.size(v) == 1:
            try:
                fs = float(v)
            except (TypeError, ValueError):
                pass
        if isinstance(v, np.ndarray) and v.size > 1 and np.issubdtype(v.dtype, np.number):
            if best is None or v.size > best[1].size:
                best = (k, v)
    if best is None:
        return None
    return _array_to_dataset(name, best[1], "matlab", {"loader": f"matlab variable '{best[0]}'"}, fs)


# ============================================================================
# Audio
# ============================================================================
def _load_wav(name, raw):
    from scipy.io import wavfile
    sr, data = wavfile.read(io.BytesIO(raw))
    x = data.astype(np.float64)
    if x.ndim > 1:
        x = x.mean(axis=1)
    if np.issubdtype(data.dtype, np.integer):
        x /= float(np.iinfo(data.dtype).max)
    rate = 50.0
    hop = max(1, int(sr / rate))
    win = 2 * hop
    nfr = max(1, (len(x) - win) // hop)
    freqs = np.fft.rfftfreq(win, 1.0 / sr)
    loud, bass, treb, cent = (np.empty(nfr) for _ in range(4))
    w = np.hanning(win)
    for i0 in range(0, nfr, 1024):
        idx = np.arange(i0, min(nfr, i0 + 1024))
        seg = x[(idx * hop)[:, None] + np.arange(win)]
        loud[idx] = np.sqrt((seg ** 2).mean(1))
        P = np.abs(np.fft.rfft(seg * w, axis=1)) ** 2
        tot = P.sum(1) + 1e-12
        bass[idx] = P[:, freqs < 250].sum(1) / tot
        treb[idx] = P[:, freqs > 2000].sum(1) / tot
        cent[idx] = (P * freqs).sum(1) / tot
    info = {"loader": "wav", "audio_rate": sr, "audio_seconds": round(len(x) / sr, 2)}
    sugg = [_m(3, servo=0), _m(0, servo=1), _m(2, servo=2), _m(1, binary=True, invert=True, servo=3)]
    return _mk(name, "audio", ["loudness", "bass", "treble", "brightness"], [loud, bass, treb, cent], rate, True, info, sugg)


# ============================================================================
# Images
# ============================================================================
def _load_image(name, raw):
    from PIL import Image
    img = Image.open(io.BytesIO(raw))
    img.load()
    w0, h0 = img.size
    img = img.convert("RGB")
    scale = min(1.0, 400.0 / img.width, 300.0 / img.height)
    if scale < 1.0:
        img = img.resize((max(2, int(img.width * scale)), max(2, int(img.height * scale))))
    a = np.asarray(img, dtype=np.float64) / 255.0       # (H, W, 3)
    gray = a.mean(axis=2)
    gy, gx = np.gradient(gray)
    edges = np.hypot(gx, gy).mean(axis=0)
    dark = 1.0 - gray
    rows = np.arange(gray.shape[0])[:, None]
    weight = dark.sum(axis=0) + 1e-9
    silhouette = 1.0 - (dark * rows).sum(axis=0) / weight / max(1, gray.shape[0] - 1)  # 1 = top of image
    W = gray.shape[1]
    chans = ["scan_x", "silhouette", "brightness", "red", "green", "blue", "edges"]
    arrays = [np.linspace(0, 1, W), silhouette, gray.mean(0), a[..., 0].mean(0), a[..., 1].mean(0), a[..., 2].mean(0), edges]
    fs = W / 20.0                     # whole image scanned in ~20 s at 1x
    info = {"loader": "image", "image_size": f"{w0}x{h0}", "scan": "left to right, 1 column per sample"}
    sugg = [_m(0, servo=0), _m(1, servo=1), _m(2, invert=True, servo=2), _m(6, binary=True, invert=True, servo=3)]
    return _mk(name, "image", chans, arrays, fs, True, info, sugg)


# ============================================================================
# Text / documents
# ============================================================================
def _load_text(name, text, kind="text"):
    tokens = re.findall(r"[^\W\d_]+|\d+|[.!?;:,]", text)
    words, pauses = [], []
    for tok in tokens:
        if tok in ".!?":
            if pauses:
                pauses[-1] = 1.0
        elif tok in ";:,":
            if pauses:
                pauses[-1] = max(pauses[-1], 0.5)
        else:
            words.append(tok)
            pauses.append(0.0)
    if len(words) < 2:
        return None
    stride = max(1, len(words) // MAX_FRAMES)
    words, pauses = words[::stride], pauses[::stride]
    letter, length, vowels, upper = [], [], [], []
    for wd in words:
        low = wd.lower()
        alpha = [c for c in low if "a" <= c <= "z"]
        letter.append(np.mean([ord(c) - 97 for c in alpha]) / 25.0 if alpha else (ord(low[0]) % 26) / 25.0)
        length.append(min(len(wd), 15))
        vowels.append(sum(c in "aeiouy" for c in low) / len(wd))
        upper.append(sum(c.isupper() for c in wd) / len(wd))
    info = {"loader": kind, "words": len(words), "rate": "4 words / s"}
    sugg = [_m(0, servo=0), _m(1, servo=1), _m(2, servo=2), _m(4, binary=True, invert=True, servo=3)]
    return _mk(name, kind, ["letter", "word_length", "vowels", "uppercase", "pause"],
               [letter, length, vowels, upper, pauses], 4.0, True, info, sugg)


def _load_pdf(name, raw):
    import fitz  # PyMuPDF
    doc = fitz.open(stream=raw, filetype="pdf")
    text = "\n".join(doc[i].get_text() for i in range(min(len(doc), 300)))
    if len(text.strip()) > 20:
        ds = _load_text(name, text, "pdf")
        if ds:
            ds.info["pages"] = len(doc)
            return ds
    png = doc[0].get_pixmap(dpi=72).tobytes("png")   # scanned PDF -> treat page 1 as image
    ds = _load_image(name, png)
    ds.kind = "pdf-image"
    return ds


def _load_docx(name, raw):
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        xml = z.read("word/document.xml").decode("utf-8", "replace")
    text = re.sub(r"<[^>]+>", " ", xml.replace("</w:p>", "\n"))
    return _load_text(name, text, "docx")


# ============================================================================
# Anything else: raw bytes
# ============================================================================
def _load_bytes(name, raw):
    b = np.frombuffer(raw, np.uint8)
    if len(b) < 8:
        b = np.concatenate([b, np.zeros(8 - len(b), np.uint8)])
    nb = int(min(3000, max(8, len(b) // 16)))
    bs = max(1, len(b) // nb)
    blocks = b[: nb * bs].reshape(nb, bs)
    mean = blocks.mean(1) / 255.0
    zeros = (blocks == 0).mean(1)
    printable = ((blocks >= 32) & (blocks < 127)).mean(1)
    ent = np.empty(nb)
    for i in range(nb):
        p = np.bincount(blocks[i], minlength=256) / bs
        p = p[p > 0]
        ent[i] = -(p * np.log2(p)).sum() / 8.0
    info = {"loader": "raw bytes", "block_size": bs}
    sugg = [_m(0, servo=0), _m(1, servo=1), _m(2, servo=2), _m(3, binary=True, servo=3)]
    return _mk(name, "binary", ["byte_value", "entropy", "printable", "zeros"], [mean, ent, printable, zeros], 20.0, True, info, sugg)


# ============================================================================
# Mapping + motion
# ============================================================================
def auto_map(ds: Dataset) -> list:
    if ds.suggested:
        out = []
        for j, m in enumerate(ds.suggested):
            m = dict(m)
            m["channel"] = min(m["channel"], len(ds.channels) - 1)
            out.append(m)
        return out
    n = len(ds.channels)
    fs0 = ds.fs[0]
    eeg_like = 100 <= fs0 <= 5000 and ds.duration >= 4 and len(ds.data[0]) >= 400
    if eeg_like:
        modes = ["alpha", "beta", "theta", "focus"]
        return [_m(j % n, modes[j], binary=(j == 3), servo=j) for j in range(4)]
    if n == 1:
        return [_m(0, "raw", servo=0), _m(0, "raw", invert=True, servo=1), _m(0, "envelope", servo=2), _m(0, "raw", binary=True, servo=3)]
    return [_m(j % n, "raw", binary=(j == 3), servo=j) for j in range(4)]


def set_fs(ds: Dataset, fs: float):
    fs = float(fs)
    if fs <= 0:
        return
    ratio = fs / ds.fs[0]
    ds.fs = [f * ratio for f in ds.fs]
    ds.fs_known = True
    ds.info["fs_source"] = "set by user"


def _sample_raw(x, fs, t, dt):
    n = len(x)
    if n == 1:
        return np.full(len(t), x[0])
    if fs * dt >= 2:
        cs = np.concatenate([[0.0], np.cumsum(x)])
        a = np.clip((t * fs).astype(np.int64), 0, n - 1)
        b = np.clip(a + max(1, int(fs * dt)), 1, n)
        a = np.minimum(a, b - 1)
        return (cs[b] - cs[a]) / (b - a)
    return np.interp(t, np.arange(n) / fs, x)


def _envelope(x, fs, t):
    n = len(x)
    if n < 3:
        return np.zeros(len(t))
    w = int(min(n, max(3, round(0.25 * fs))))
    cs = np.concatenate([[0.0], np.cumsum(x)])
    cs2 = np.concatenate([[0.0], np.cumsum(x * x)])
    c = np.clip((t * fs).astype(np.int64), 0, n - 1)
    a = np.clip(c - w // 2, 0, n - w)
    b = a + w
    mean = (cs[b] - cs[a]) / w
    var = (cs2[b] - cs2[a]) / w - mean ** 2
    return np.sqrt(np.maximum(var, 0))


def _band_powers(x, fs, t):
    if fs > 512:
        q = int(fs // 256)
        m = len(x) // q
        x = x[: m * q].reshape(m, q).mean(1)
        fs = fs / q
    N = int(min(1024, 1 << int(math.ceil(math.log2(max(16.0, fs))))))
    if len(x) < N:
        x = np.pad(x, (0, N - len(x)), mode="edge")
    n = len(x)
    win = np.hanning(N)
    freqs = np.fft.rfftfreq(N, 1.0 / fs)
    starts = np.clip((t * fs).astype(np.int64) - N // 2, 0, n - N)
    out = {b: np.zeros(len(t)) for b in BANDS}
    ar = np.arange(N)
    for i0 in range(0, len(t), 2048):
        s = starts[i0:i0 + 2048]
        seg = x[s[:, None] + ar]
        seg = seg - seg.mean(1, keepdims=True)
        P = np.abs(np.fft.rfft(seg * win, axis=1)) ** 2
        for band, (lo, hi) in BANDS.items():
            mask = (freqs >= lo) & (freqs < hi)
            if mask.any():
                out[band][i0:i0 + len(s)] = P[:, mask].sum(1)
    return out


def _feature(ds, ch, mode, t, dt, cache):
    x, fs = ds.data[ch], ds.fs[ch]
    if mode == "raw":
        return _sample_raw(x, fs, t, dt)
    if mode == "envelope":
        return _envelope(x, fs, t)
    key = ("bands", ch)
    if key not in cache:
        cache[key] = _band_powers(x, fs, t)
    bp = cache[key]
    eps = 1e-12
    if mode in BANDS:
        return np.log10(bp[mode] + eps)
    if mode == "focus":
        return np.log10((bp["beta"] + eps) / (bp["alpha"] + bp["theta"] + eps))
    if mode == "relax":
        return np.log10((bp["alpha"] + eps) / (bp["beta"] + eps))
    return _sample_raw(x, fs, t, dt)


def _robust_norm(v):
    v = np.nan_to_num(v.astype(np.float64))
    lo, hi = np.percentile(v, [5, 95])
    if hi - lo < 1e-12:
        lo, hi = v.min(), v.max()
        if hi - lo < 1e-12:
            return np.full_like(v, 0.5)
    return np.clip((v - lo) / (hi - lo), 0.0, 1.0)


def _smooth(v, s):
    if s <= 0 or len(v) < 2:
        return v
    from scipy.signal import lfilter
    s = min(float(s), 0.98)
    y, _ = lfilter([1 - s], [1, -s], v, zi=[s * v[0]])
    return y


def _hysteresis(v, lo=0.4, hi=0.6):
    out = np.empty_like(v)
    state = 1.0 if v[0] >= 0.5 else 0.0
    for i, x in enumerate(v):
        if state == 0.0 and x > hi:
            state = 1.0
        elif state == 1.0 and x < lo:
            state = 0.0
        out[i] = state
    return out


def compute_motion(ds: Dataset, mappings: list, smoothing: float = 0.6) -> Motion:
    dur = max(ds.duration, MIN_DT * 2)
    dt = max(MIN_DT, dur / MAX_FRAMES)
    n = max(2, int(math.ceil(dur / dt)))
    t = np.arange(n) * dt
    cache = {}
    norm = np.zeros((n, 4))
    angles = np.zeros((n, 4))
    for j in range(4):
        m = mappings[j] if j < len(mappings) else _m(0, servo=j)
        ch = int(min(max(0, int(m.get("channel", 0))), len(ds.channels) - 1))
        mode = m.get("mode", "raw") if m.get("mode") in MODES else "raw"
        v = _robust_norm(_feature(ds, ch, mode, t, dt, cache))
        v = _smooth(v, smoothing)
        if m.get("binary"):
            v = _hysteresis(v)
        if m.get("invert"):
            v = 1.0 - v
        lim = SERVOS[j]
        lo = float(np.clip(float(m.get("min", lim["min"])), lim["min"], lim["max"]))
        hi = float(np.clip(float(m.get("max", lim["max"])), lim["min"], lim["max"]))
        norm[:, j] = v
        angles[:, j] = lo + v * (hi - lo)
    return Motion(dt, angles, norm)


# ============================================================================
# Previews for the UI
# ============================================================================
def _decimate(v, max_points):
    v = np.asarray(v, dtype=np.float64)
    if len(v) <= max_points:
        return v
    k = len(v) // max_points
    return v[: k * max_points].reshape(max_points, k).mean(1)


def preview(ds: Dataset, max_points=800, max_channels=16):
    out = []
    for i in range(min(len(ds.data), max_channels)):
        v = _decimate(ds.data[i], max_points)
        out.append({"name": str(ds.channels[i]), "values": np.round(v, 6).tolist(),
                    "min": float(np.min(v)), "max": float(np.max(v))})
    return out


def motion_preview(m: Motion, max_points=1000):
    idx = np.linspace(0, len(m.angles) - 1, min(len(m.angles), max_points)).astype(int)
    return {"dt": m.dt, "duration": m.duration, "t": np.round(idx * m.dt, 3).tolist(),
            "angles": np.round(m.angles[idx], 1).T.tolist()}


# ============================================================================
# Synthetic EEG for demos / tests
# ============================================================================
def make_demo_eeg(seconds=60, fs=250, n_ch=8, seed=1):
    rng = np.random.default_rng(seed)
    t = np.arange(int(seconds * fs)) / fs
    chans, data = [], []
    names = ["Fp1", "Fp2", "C3", "C4", "P3", "P4", "O1", "O2", "F7", "F8", "T3", "T4"]
    for c in range(n_ch):
        alpha_env = 0.5 + 0.5 * np.sin(2 * np.pi * t / (12 + 3 * c) + c)          # slow alpha waxing/waning
        beta_env = 0.5 + 0.5 * np.sin(2 * np.pi * t / (17 + 2 * c) + 2 * c) ** 3
        theta_env = 0.5 + 0.5 * np.cos(2 * np.pi * t / (9 + c))
        sig = (30 * alpha_env * np.sin(2 * np.pi * 10 * t + rng.uniform(0, 6))
               + 12 * beta_env * np.sin(2 * np.pi * 20 * t + rng.uniform(0, 6))
               + 20 * theta_env * np.sin(2 * np.pi * 6 * t + rng.uniform(0, 6))
               + 8 * rng.standard_normal(len(t)))
        data.append(sig)
        chans.append(names[c % len(names)])
    return t, chans, data


def demo_dataset(seconds=60, fs=250):
    _, chans, data = make_demo_eeg(seconds, fs)
    return _mk("demo_eeg (synthetic)", "eeg", chans, data, fs, True, {"loader": "synthetic EEG", "note": "alpha/beta/theta bursts"})


__all__ = ["Dataset", "Motion", "MODES", "load_file", "auto_map", "compute_motion", "set_fs",
           "preview", "motion_preview", "demo_dataset", "make_demo_eeg", "csv"]
