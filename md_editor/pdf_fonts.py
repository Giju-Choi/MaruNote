"""PDF font matching, span style inspection, background sampling, and rotation-safe AP builders."""

from __future__ import annotations

import html
import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Optional

import pymupdf
from PySide6.QtGui import QColor

MARU_META_PREFIX = "maru_pdf_v1:"

_SUBSET_PREFIX_RE = re.compile(r"^[A-Z]{6}\+")
_STYLE_SPLIT_RE = re.compile(r"[-_,/\s]+")
_NORM_RE = re.compile(r"[^a-z0-9가-힣]+")
_STYLE_TOKENS = {
    "regular",
    "normal",
    "roman",
    "book",
    "medium",
    "med",
    "semibold",
    "semibd",
    "demibold",
    "demi",
    "bold",
    "bd",
    "extrabold",
    "ultrabold",
    "black",
    "heavy",
    "light",
    "lt",
    "thin",
    "extralight",
    "ultralight",
    "italic",
    "ital",
    "it",
    "oblique",
    "obl",
    "bolditalic",
    "boldoblique",
    "bi",
    "ps",
    "psmt",
    "mt",
    "std",
    "pro",
}

_BOLD_TOKENS = ("bold", "semibold", "demibold", "demi", "heavy", "black", "extrabold", "ultrabold")
_ITALIC_TOKENS = ("italic", "oblique", "ital")
_MONO_TOKENS = ("mono", "consol", "cour", "courier", "d2coding", "menlo", "fira", "hack", "inconsolata", "typewriter")
_SERIF_TOKENS = ("serif", "times", "batang", "myeongjo", "georgia", "cambria", "garamond", "palatino", "바탕", "명조", "궁서")

# Cross-platform font family aliases (normalized keys)
_FONT_ALIAS_MAP: dict[str, tuple[str, ...]] = {
    "helvetica": ("helvetica", "arial", "liberationsans", "dejavusans", "notosans", "malgungothic"),
    "helveticaneue": ("helveticaneue", "arial", "liberationsans", "dejavusans", "notosans"),
    "arial": ("arial", "liberationsans", "dejavusans", "helvetica", "notosans"),
    "calibri": ("calibri", "carlito", "liberationsans", "dejavusans", "notosans"),
    "segoeui": ("segoeui", "liberationsans", "dejavusans", "notosans"),
    "verdana": ("verdana", "dejavusans", "liberationsans"),
    "tahoma": ("tahoma", "dejavusans", "liberationsans"),
    "opensans": ("opensans", "notosans", "liberationsans", "dejavusans"),
    "roboto": ("roboto", "notosans", "liberationsans", "dejavusans"),
    "lato": ("lato", "notosans", "liberationsans", "dejavusans"),
    "inter": ("inter", "notosans", "liberationsans", "dejavusans"),
    "pretendard": ("pretendard", "notosanskr", "notosanscjkkr", "malgungothic", "nanumgothic"),
    "times": ("timesnewroman", "times", "liberationserif", "dejavuserif", "notoserif"),
    "timesnewroman": ("timesnewroman", "times", "liberationserif", "dejavuserif", "notoserif"),
    "cambria": ("cambria", "caladea", "liberationserif", "dejavuserif"),
    "georgia": ("georgia", "liberationserif", "dejavuserif"),
    "courier": ("couriernew", "courier", "consolas", "liberationmono", "dejavusansmono"),
    "couriernew": ("couriernew", "courier", "consolas", "liberationmono", "dejavusansmono"),
    "consolas": ("consolas", "dejavusansmono", "liberationmono", "couriernew"),
    "malgungothic": ("malgungothic", "맑은고딕", "notosanskr", "notosanscjkkr", "nanumgothic", "gulim", "dotum"),
    "맑은고딕": ("맑은고딕", "malgungothic", "notosanskr", "notosanscjkkr", "nanumgothic"),
    "gulim": ("gulim", "굴림", "malgungothic", "notosanscjkkr", "dotum"),
    "굴림": ("굴림", "gulim", "malgungothic", "notosanscjkkr"),
    "dotum": ("dotum", "돋움", "malgungothic", "notosanscjkkr"),
    "돋움": ("돋움", "dotum", "malgungothic", "notosanscjkkr"),
    "batang": ("batang", "바탕", "nanummyeongjo", "notoserifcjkkr", "dejavuserif", "liberationserif"),
    "바탕": ("바탕", "batang", "nanummyeongjo", "notoserifcjkkr"),
    "nanumgothic": ("nanumgothic", "나눔고딕", "malgungothic", "notosanskr", "notosanscjkkr"),
    "나눔고딕": ("나눔고딕", "nanumgothic", "malgungothic", "notosanskr", "notosanscjkkr"),
    "notosanskr": ("notosanskr", "notosanscjkkr", "notosanscjks", "malgungothic", "nanumgothic"),
    "notosanscjkkr": ("notosanscjkkr", "notosanskr", "malgungothic", "nanumgothic"),
    "notosans": ("notosans", "liberationsans", "dejavusans", "arial"),
    "notoserif": ("notoserif", "liberationserif", "dejavuserif", "timesnewroman"),
    "dejavusans": ("dejavusans", "liberationsans", "arial"),
    "dejavuserif": ("dejavuserif", "liberationserif", "timesnewroman"),
    "dejavusansmono": ("dejavusansmono", "liberationmono", "couriernew"),
    "liberationsans": ("liberationsans", "arial", "dejavusans"),
    "liberationserif": ("liberationserif", "timesnewroman", "dejavuserif"),
    "liberationmono": ("liberationmono", "couriernew", "dejavusansmono"),
}

_PREFERRED_FAMILY_ORDER: tuple[str, ...] = (
    "Malgun Gothic",
    "맑은 고딕",
    "NanumGothic",
    "나눔고딕",
    "Batang",
    "바탕",
    "Gulim",
    "Dotum",
    "Noto Sans KR",
    "Noto Sans CJK KR",
    "Calibri",
    "Arial",
    "Segoe UI",
    "Times New Roman",
    "Georgia",
    "Verdana",
    "Tahoma",
    "Cambria",
    "Consolas",
    "Courier New",
    "Liberation Sans",
    "Liberation Serif",
    "Liberation Mono",
    "DejaVu Sans",
    "DejaVu Serif",
    "DejaVu Sans Mono",
)


def _norm_key(text: str) -> str:
    return _NORM_RE.sub("", (text or "").lower())


def hex_to_rgb01(hex_color: str, fallback: tuple[float, float, float] = (0.07, 0.09, 0.15)) -> tuple[float, float, float]:
    c = QColor(hex_color)
    if not c.isValid():
        return fallback
    return (float(c.redF()), float(c.greenF()), float(c.blueF()))


def int_color_to_hex(color_int: int) -> str:
    val = int(color_int) & 0xFFFFFF
    return f"#{val:06X}"


def _contains_non_ascii_cjk(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if (
            0x1100 <= code <= 0x11FF
            or 0x2E80 <= code <= 0x9FFF
            or 0xAC00 <= code <= 0xD7AF
            or 0xF900 <= code <= 0xFAFF
            or 0xFF00 <= code <= 0xFFEF
        ):
            return True
    return False


@dataclass
class PdfTextStyle:
    """Persistent styling metadata for Maru Note FreeText PDF annotations."""

    raw_pdf_font: str = ""
    font_family: str = ""
    fontsize: float = 12.0
    bold: bool = False
    italic: bool = False
    text_color_hex: str = "#111827"
    bg_mode: str = "transparent"  # "transparent" | "white" | "note" | "custom"
    bg_color_hex: str = "#FFFFFF"
    border: bool = False
    border_color_hex: str = "#D1B84D"
    align: str = "left"  # "left" | "center" | "right"
    source_note: str = ""

    def normalized(self) -> "PdfTextStyle":
        bg_mode = self.bg_mode if self.bg_mode in ("transparent", "white", "note", "custom") else "transparent"
        align = self.align if self.align in ("left", "center", "right") else "left"
        tc = self.text_color_hex if QColor(self.text_color_hex).isValid() else "#111827"
        bc = self.bg_color_hex if QColor(self.bg_color_hex).isValid() else "#FFFFFF"
        bdr = self.border_color_hex if QColor(self.border_color_hex).isValid() else "#D1B84D"
        fs = max(6.0, min(72.0, float(self.fontsize or 12.0)))
        return PdfTextStyle(
            raw_pdf_font=str(self.raw_pdf_font or "").strip(),
            font_family=str(self.font_family or "").strip(),
            fontsize=round(fs, 1),
            bold=bool(self.bold),
            italic=bool(self.italic),
            text_color_hex=tc.upper(),
            bg_mode=bg_mode,
            bg_color_hex=bc.upper(),
            border=bool(self.border),
            border_color_hex=bdr.upper(),
            align=align,
            source_note=str(self.source_note or "").strip(),
        )

    def to_subject(self, kind: str = "freetext") -> str:
        payload = asdict(self.normalized())
        payload["maru_kind"] = kind
        return MARU_META_PREFIX + json.dumps(payload, ensure_ascii=False)

    @classmethod
    def from_subject(cls, raw: str) -> Optional["PdfTextStyle"]:
        s = (raw or "").strip()
        if not s.startswith(MARU_META_PREFIX):
            return None
        try:
            data = json.loads(s[len(MARU_META_PREFIX):])
        except Exception:
            return None
        if not isinstance(data, dict) or data.get("maru_kind", "freetext") != "freetext":
            return None
        try:
            return cls(
                raw_pdf_font=str(data.get("raw_pdf_font") or ""),
                font_family=str(data.get("font_family") or ""),
                fontsize=float(data.get("fontsize") or 12.0),
                bold=bool(data.get("bold", False)),
                italic=bool(data.get("italic", False)),
                text_color_hex=str(data.get("text_color_hex") or "#111827"),
                bg_mode=str(data.get("bg_mode") or "transparent"),
                bg_color_hex=str(data.get("bg_color_hex") or "#FFFFFF"),
                border=bool(data.get("border", False)),
                border_color_hex=str(data.get("border_color_hex") or "#D1B84D"),
                align=str(data.get("align") or "left"),
                source_note=str(data.get("source_note") or ""),
            ).normalized()
        except Exception:
            return None


@dataclass
class FontMatchResult:
    """Resolved font source for rendering custom PDF FreeText appearance streams."""

    family_display: str
    font_path: Optional[Path]
    embedded_bytes: Optional[bytes]
    embedded_ext: str
    generic_css: str  # "sans-serif" | "serif" | "monospace"
    match_kind: str  # "system_exact" | "system_alias" | "embedded_pdf" | "generic_fallback"
    note: str


def parse_pdf_font_name(raw_name: str, flags: int = 0) -> tuple[str, bool, bool, str]:
    """Parse PDF font name & span flags into (family_name, bold, italic, generic_css)."""
    cleaned = (raw_name or "").strip()
    cleaned = _SUBSET_PREFIX_RE.sub("", cleaned)
    low = cleaned.lower()

    is_bold = bool(flags & 16) or any(tok in low for tok in _BOLD_TOKENS)
    if not is_bold and re.search(r"[-_,\s]bd(?:\b|$)", low):
        is_bold = True
    is_italic = bool(flags & 2) or any(tok in low for tok in _ITALIC_TOKENS)
    if not is_italic and re.search(r"[-_,\s](?:it|obl)(?:\b|$)", low):
        is_italic = True

    if (flags & 8) or any(tok in low for tok in _MONO_TOKENS):
        generic_css = "monospace"
    elif (flags & 4) or any(tok in low for tok in _SERIF_TOKENS):
        generic_css = "serif"
    else:
        generic_css = "sans-serif"

    # Strip style & PostScript suffixes cleanly while keeping base family name intact
    raw_parts = [p for p in _STYLE_SPLIT_RE.split(cleaned) if p]
    parts: list[str] = []
    for idx, p in enumerate(raw_parts):
        if idx > 0:
            p_stripped = re.sub(
                r"(?i)(?:bolditalic|boldoblique|semibold|demibold|extrabold|ultrabold|bold|italic|oblique|regular|normal|medium|psmt|ps|mt)$",
                "",
                p,
            )
            if not p_stripped or p_stripped.lower() in _STYLE_TOKENS:
                continue
            parts.append(p_stripped)
        else:
            parts.append(p)
    while len(parts) > 1 and parts[-1].lower() in _STYLE_TOKENS:
        parts.pop()
    family = " ".join(parts).strip()

    # Strip trailing CamelCase style/PS suffixes (e.g. "CalibriBold", "ArialMT", "TimesNewRomanPS")
    for _ in range(3):
        new_fam = re.sub(
            r"(?:BoldItalic|BoldOblique|SemiBold|DemiBold|ExtraBold|UltraBold|Bold|Italic|Oblique|Regular|PSMT|MT)$",
            "",
            family,
        ).strip()
        if new_fam.endswith("PS") and len(new_fam) > 4:
            new_fam = new_fam[:-2].strip()
        if new_fam == family or not new_fam:
            break
        family = new_fam

    # Insert space in joined PascalCase names while preserving known brand spellings like DejaVu
    if " " not in family and family.isascii():
        family = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", family)
        family = family.replace("Deja Vu", "DejaVu").replace("Free Type", "FreeType")
    if not family:
        family = cleaned or "Sans"
    return family, is_bold, is_italic, generic_css


def _infer_font_entry_meta(display_name: str, file_path: Path) -> tuple[str, bool, bool]:
    base = re.sub(r"\s*\([^)]*\)\s*$", "", display_name or file_path.stem).strip()
    stem_low = f"{base} {file_path.stem}".lower()
    is_bold = any(tok in stem_low for tok in _BOLD_TOKENS) or bool(re.search(r"[-_ ]bd(?:\b|$)", stem_low))
    is_italic = any(tok in stem_low for tok in _ITALIC_TOKENS) or bool(re.search(r"[-_ ](?:it|obl)(?:\b|$)", stem_low))
    fam, _b, _i, _g = parse_pdf_font_name(base)
    return fam, is_bold, is_italic


def _scan_windows_registry_fonts() -> list[tuple[str, Path]]:
    out: list[tuple[str, Path]] = []
    if sys.platform != "win32":
        return out
    try:
        import winreg
    except Exception:
        return out
    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    fonts_dir = windir / "Fonts"
    subkey = r"SOFTWARE\Microsoft\Windows NT\CurrentVersion\Fonts"
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        try:
            with winreg.OpenKey(hive, subkey) as key:
                idx = 0
                while True:
                    try:
                        name, value, _vtype = winreg.EnumValue(key, idx)
                        idx += 1
                    except OSError:
                        break
                    val_str = str(value or "").strip()
                    if not val_str:
                        continue
                    fp = Path(val_str)
                    if not fp.is_absolute():
                        fp = fonts_dir / fp
                    if fp.suffix.lower() in (".ttf", ".otf", ".ttc") and fp.is_file():
                        out.append((str(name), fp))
        except OSError:
            continue
    return out


def _candidate_font_dirs() -> list[Path]:
    dirs: list[Path] = []
    if sys.platform == "win32":
        windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
        dirs.append(windir / "Fonts")
        local_app = os.environ.get("LOCALAPPDATA")
        if local_app:
            dirs.append(Path(local_app) / "Microsoft" / "Windows" / "Fonts")
    elif sys.platform == "darwin":
        dirs.extend([
            Path("/System/Library/Fonts"),
            Path("/Library/Fonts"),
            Path.home() / "Library" / "Fonts",
        ])
    else:
        dirs.extend([
            Path("/usr/share/fonts"),
            Path("/usr/local/share/fonts"),
            Path.home() / ".local" / "share" / "fonts",
            Path.home() / ".fonts",
        ])
    return [d for d in dirs if d.is_dir()]


@lru_cache(maxsize=1)
def _get_system_font_index() -> tuple[dict[tuple[str, bool, bool], Path], dict[str, str]]:
    """Return (font_map[(norm_family, bold, italic)] -> Path, display_names[norm_family] -> label)."""
    font_map: dict[tuple[str, bool, bool], Path] = {}
    display_names: dict[str, str] = {}

    def _register(display_hint: str, fp: Path) -> None:
        fam, is_bold, is_italic = _infer_font_entry_meta(display_hint, fp)
        nkey = _norm_key(fam)
        if not nkey:
            return
        display_names.setdefault(nkey, fam)
        slot = (nkey, is_bold, is_italic)
        # Prefer .ttf / .otf over .ttc for cleaner subset embedding
        existing = font_map.get(slot)
        if existing is None or (existing.suffix.lower() == ".ttc" and fp.suffix.lower() in (".ttf", ".otf")):
            font_map[slot] = fp

    for name, fp in _scan_windows_registry_fonts():
        _register(name, fp)

    for root_dir in _candidate_font_dirs():
        try:
            for item in root_dir.rglob("*"):
                if item.is_file() and item.suffix.lower() in (".ttf", ".otf", ".ttc"):
                    _register(item.stem, item)
        except OSError:
            continue

    return font_map, display_names


def _lookup_family_face(
    font_map: dict[tuple[str, bool, bool], Path],
    nkey: str,
    bold: bool,
    italic: bool,
) -> Optional[Path]:
    candidates = [
        (nkey, bold, italic),
        (nkey, bold, False),
        (nkey, False, italic),
        (nkey, False, False),
    ]
    for slot in candidates:
        fp = font_map.get(slot)
        if fp is not None and fp.is_file():
            return fp
    return None


@lru_cache(maxsize=1)
def list_available_font_families() -> list[str]:
    """Return deduplicated installed font family names, prioritizing Korean & common document fonts."""
    _font_map, display_names = _get_system_font_index()
    preferred: list[str] = []
    seen_keys: set[str] = set()
    for name in _PREFERRED_FAMILY_ORDER:
        nk = _norm_key(name)
        if nk in display_names and nk not in seen_keys:
            preferred.append(display_names[nk])
            seen_keys.add(nk)
    others = sorted(
        (label for nk, label in display_names.items() if nk not in seen_keys),
        key=lambda s: s.lower(),
    )
    return preferred + others


def find_cjk_fallback_font(bold: bool = False) -> Optional[Path]:
    """Find best installed CJK font file for seamless Korean rendering."""
    font_map, _display = _get_system_font_index()
    preferred_keys = (
        ("malgungothic", "맑은고딕", "notosanscjkkr", "notosanskr", "nanumgothic", "gulim", "dotum", "applesdgothicneo")
    )
    for key in preferred_keys:
        fp = _lookup_family_face(font_map, key, bold=bold, italic=False)
        if fp is not None:
            return fp
    # Direct path fallback on Linux/Windows/macOS
    direct_paths = (
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc" if bold else "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
        "/usr/share/fonts/truetype/unifont/unifont.ttf",
        r"C:\Windows\Fonts\malgunbd.ttf" if bold else r"C:\Windows\Fonts\malgun.ttf",
        r"C:\Windows\Fonts\malgun.ttf",
        r"C:\Windows\Fonts\gulim.ttc",
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    )
    for raw in direct_paths:
        cand = Path(raw)
        if cand.is_file():
            return cand
    return None


def _try_extract_embedded_font(
    doc: Optional[pymupdf.Document],
    page: Optional[pymupdf.Page],
    raw_pdf_font: str,
    sample_text: str,
) -> Optional[tuple[bytes, str, str]]:
    if doc is None or page is None or not raw_pdf_font:
        return None
    target_norm = _norm_key(_SUBSET_PREFIX_RE.sub("", raw_pdf_font))
    if not target_norm:
        return None
    try:
        fonts = page.get_fonts(full=True)
    except Exception:
        return None
    for finfo in fonts:
        if len(finfo) < 4:
            continue
        xref = int(finfo[0])
        basefont = str(finfo[3] or "")
        base_norm = _norm_key(_SUBSET_PREFIX_RE.sub("", basefont))
        if base_norm != target_norm and target_norm not in base_norm:
            continue
        try:
            _bname, ext, _ftype, content = doc.extract_font(xref)
        except Exception:
            continue
        if not content or str(ext).lower() not in ("ttf", "otf"):
            continue
        if sample_text:
            try:
                pf = pymupdf.Font(fontbuffer=content)
                non_ws = [ch for ch in sample_text if not ch.isspace()]
                if non_ws and not all(pf.has_glyph(ord(ch)) > 0 for ch in non_ws):
                    continue
            except Exception:
                continue
        else:
            # Without sample text, require basic ASCII coverage before advertising embedded font
            try:
                pf = pymupdf.Font(fontbuffer=content)
                if not all(pf.has_glyph(ord(ch)) > 0 for ch in "Aa0"):
                    continue
            except Exception:
                continue
        return bytes(content), str(ext).lower(), _SUBSET_PREFIX_RE.sub("", basefont) or raw_pdf_font
    return None


def _generic_fallback_font(font_map: dict[tuple[str, bool, bool], Path], generic_css: str, bold: bool, italic: bool) -> Optional[Path]:
    if generic_css == "monospace":
        keys = ("consolas", "couriernew", "liberationmono", "dejavusansmono")
    elif generic_css == "serif":
        keys = ("timesnewroman", "liberationserif", "dejavuserif", "georgia", "cambria", "batang")
    else:
        keys = ("malgungothic", "calibri", "arial", "liberationsans", "dejavusans", "notosans")
    for k in keys:
        fp = _lookup_family_face(font_map, k, bold=bold, italic=italic)
        if fp is not None:
            return fp
    return None


def resolve_font_for_style(
    style: PdfTextStyle,
    doc: Optional[pymupdf.Document] = None,
    page: Optional[pymupdf.Page] = None,
    sample_text: str = "",
) -> FontMatchResult:
    """Resolve the best font file or embedded PDF font matching a PdfTextStyle."""
    font_map, display_names = _get_system_font_index()
    requested = (style.font_family or "").strip()
    if not requested and style.raw_pdf_font:
        requested, _b, _i, generic_css = parse_pdf_font_name(style.raw_pdf_font)
    else:
        _fam, _b, _i, generic_css = parse_pdf_font_name(requested or style.raw_pdf_font)

    req_key = _norm_key(requested)
    generic_label = {"serif": "명조", "monospace": "고정폭"}.get(generic_css, "고딕")

    # 1. Exact OS system font match
    if req_key:
        exact_path = _lookup_family_face(font_map, req_key, style.bold, style.italic)
        if exact_path is not None:
            disp = display_names.get(req_key, requested)
            return FontMatchResult(
                family_display=disp,
                font_path=exact_path,
                embedded_bytes=None,
                embedded_ext=exact_path.suffix.lstrip(".").lower(),
                generic_css=generic_css,
                match_kind="system_exact",
                note=f"PC 설치 폰트 일치 ({disp})",
            )

        # Also check partial key match only if exact alias isn't needed
        for alias_key in _FONT_ALIAS_MAP.get(req_key, ()):
            if alias_key == req_key:
                continue
            alias_path = _lookup_family_face(font_map, alias_key, style.bold, style.italic)
            if alias_path is not None:
                disp = display_names.get(alias_key, alias_key)
                return FontMatchResult(
                    family_display=disp,
                    font_path=alias_path,
                    embedded_bytes=None,
                    embedded_ext=alias_path.suffix.lstrip(".").lower(),
                    generic_css=generic_css,
                    match_kind="system_alias",
                    note=f"유사 PC 폰트 매칭 ({requested} → {disp})",
                )

    # 2. Embedded PDF font fallback (only when all glyphs exist)
    embedded = _try_extract_embedded_font(doc, page, style.raw_pdf_font, sample_text)
    if embedded is not None:
        raw_bytes, ext, emb_name = embedded
        return FontMatchResult(
            family_display=emb_name,
            font_path=None,
            embedded_bytes=raw_bytes,
            embedded_ext=ext,
            generic_css=generic_css,
            match_kind="embedded_pdf",
            note=f"PDF 내장 폰트 사용 ({emb_name})",
        )

    # 3. Generic OS fallback
    fb_path = _generic_fallback_font(font_map, generic_css, style.bold, style.italic)
    if fb_path is not None:
        fb_fam, _fb_b, _fb_i = _infer_font_entry_meta(fb_path.stem, fb_path)
        label_src = requested or style.raw_pdf_font or "기본"
        return FontMatchResult(
            family_display=fb_fam,
            font_path=fb_path,
            embedded_bytes=None,
            embedded_ext=fb_path.suffix.lstrip(".").lower(),
            generic_css=generic_css,
            match_kind="generic_fallback",
            note=f"원본 폰트 '{label_src}' PC 미설치 → 유사 {generic_label}({fb_fam}) 대체",
        )

    label_src = requested or style.raw_pdf_font or "기본"
    return FontMatchResult(
        family_display=generic_css,
        font_path=None,
        embedded_bytes=None,
        embedded_ext="ttf",
        generic_css=generic_css,
        match_kind="generic_fallback",
        note=f"원본 폰트 '{label_src}' PC 미설치 → 기본 {generic_label} 대체",
    )


def annot_visual_rect(page: pymupdf.Page, annot: pymupdf.Annot) -> pymupdf.Rect:
    """Return an annotation's bounding box in visual (rotated) page coordinates."""
    return pymupdf.Rect(annot.rect) * page.rotation_matrix


def visual_to_unrot_rect(page: pymupdf.Page, rect_vis: tuple[float, float, float, float] | pymupdf.Rect) -> pymupdf.Rect:
    """Convert visual (rotated) page coordinates to unrotated PDF annotation/content coords."""
    return pymupdf.Rect(rect_vis) * page.derotation_matrix


def _iter_visual_spans(page: pymupdf.Page) -> list[dict]:
    try:
        data = page.get_text("dict")
    except Exception:
        return []
    rot = int(page.rotation) % 360
    rot_mat = page.rotation_matrix if rot else None
    spans: list[dict] = []
    for blk in data.get("blocks", []):
        if blk.get("type") != 0:
            continue
        blk_no = int(blk.get("number", 0))
        for line_idx, line in enumerate(blk.get("lines", [])):
            for span in line.get("spans", []):
                txt = str(span.get("text") or "")
                if not txt.strip():
                    continue
                bbox = span.get("bbox")
                if not bbox or len(bbox) < 4:
                    continue
                r = pymupdf.Rect(float(bbox[0]), float(bbox[1]), float(bbox[2]), float(bbox[3]))
                if rot_mat is not None:
                    r = r * rot_mat
                spans.append({
                    "text": txt,
                    "bbox": (float(r.x0), float(r.y0), float(r.x1), float(r.y1)),
                    "font": str(span.get("font") or ""),
                    "size": float(span.get("size") or 11.0),
                    "flags": int(span.get("flags") or 0),
                    "color": int(span.get("color") or 0),
                    "block": blk_no,
                    "line": line_idx,
                })
    return spans


def _span_to_style(span: dict, bg_mode: str = "transparent", border: bool = False) -> PdfTextStyle:
    raw_font = str(span.get("font") or "")
    flags = int(span.get("flags") or 0)
    fam, is_bold, is_italic, _gen = parse_pdf_font_name(raw_font, flags)
    size_pt = max(6.0, min(72.0, round(float(span.get("size") or 11.0), 1)))
    color_hex = int_color_to_hex(int(span.get("color") or 0))
    return PdfTextStyle(
        raw_pdf_font=raw_font,
        font_family=fam,
        fontsize=size_pt,
        bold=is_bold,
        italic=is_italic,
        text_color_hex=color_hex,
        bg_mode=bg_mode,
        bg_color_hex="#FFFFFF",
        border=border,
        align="left",
        source_note=f"문서 감지: {fam} {size_pt:g}pt",
    ).normalized()


def extract_span_style_near_point(
    page: pymupdf.Page,
    pt_vis: tuple[float, float],
    max_dist: float = 140.0,
) -> Optional[PdfTextStyle]:
    """Return PdfTextStyle of the span under or closest to visual point pt_vis."""
    spans = _iter_visual_spans(page)
    if not spans:
        return None
    px, py = float(pt_vis[0]), float(pt_vis[1])
    best_span: Optional[dict] = None
    best_dist = float("inf")
    for sp in spans:
        x0, y0, x1, y1 = sp["bbox"]
        dx = max(x0 - px, 0.0, px - x1)
        dy = max(y0 - py, 0.0, py - y1)
        dist = (dx * dx + dy * dy) ** 0.5
        if dist < best_dist:
            best_dist = dist
            best_span = sp
            if dist == 0.0:
                break
    if best_span is None or best_dist > max_dist:
        return None
    return _span_to_style(best_span)


def extract_span_style_in_rect(
    page: pymupdf.Page,
    rect_vis: tuple[float, float, float, float],
) -> Optional[PdfTextStyle]:
    """Return dominant PdfTextStyle (by char count) among spans overlapping rect_vis."""
    rx0, ry0, rx1, ry1 = min(rect_vis[0], rect_vis[2]), min(rect_vis[1], rect_vis[3]), max(rect_vis[0], rect_vis[2]), max(rect_vis[1], rect_vis[3])
    best_span: Optional[dict] = None
    best_len = -1
    for sp in _iter_visual_spans(page):
        x0, y0, x1, y1 = sp["bbox"]
        if x1 < rx0 or x0 > rx1 or y1 < ry0 or y0 > ry1:
            continue
        char_len = len(sp["text"].strip())
        if char_len > best_len:
            best_len = char_len
            best_span = sp
    if best_span is None:
        return None
    return _span_to_style(best_span)


def extract_text_target_at(
    page: pymupdf.Page,
    rect_or_pt: tuple[float, float] | tuple[float, float, float, float],
) -> Optional[tuple[tuple[float, float, float, float], str, PdfTextStyle]]:
    """Locate clicked or dragged PDF text returning (bbox_vis, text, style)."""
    spans = _iter_visual_spans(page)
    if not spans:
        return None

    if len(rect_or_pt) == 2:
        px, py = float(rect_or_pt[0]), float(rect_or_pt[1])
        hit = None
        for sp in spans:
            x0, y0, x1, y1 = sp["bbox"]
            if (x0 - 2.5) <= px <= (x1 + 2.5) and (y0 - 2.5) <= py <= (y1 + 2.5):
                hit = sp
                break
        if hit is None:
            return None
        # Expand to include adjacent spans on the same block/line only if close (single text run/cell)
        selected = [hit]
        return (hit["bbox"], hit["text"], _span_to_style(hit))

    rx0, ry0, rx1, ry1 = (
        min(float(rect_or_pt[0]), float(rect_or_pt[2])),
        min(float(rect_or_pt[1]), float(rect_or_pt[3])),
        max(float(rect_or_pt[0]), float(rect_or_pt[2])),
        max(float(rect_or_pt[1]), float(rect_or_pt[3])),
    )
    if (rx1 - rx0) < 4.0 and (ry1 - ry0) < 4.0:
        return extract_text_target_at(page, ((rx0 + rx1) / 2.0, (ry0 + ry1) / 2.0))

    matched = [
        sp for sp in spans
        if not (sp["bbox"][2] < rx0 or sp["bbox"][0] > rx1 or sp["bbox"][3] < ry0 or sp["bbox"][1] > ry1)
    ]
    if not matched:
        return None

    matched.sort(key=lambda sp: (sp["block"], sp["line"], sp["bbox"][0]))
    line_groups: dict[tuple[int, int], list[dict]] = {}
    for sp in matched:
        line_groups.setdefault((sp["block"], sp["line"]), []).append(sp)
    lines = [" ".join(sp["text"].strip() for sp in grp).strip() for grp in line_groups.values()]
    merged_text = "\n".join(line for line in lines if line)

    bx0 = min(sp["bbox"][0] for sp in matched)
    by0 = min(sp["bbox"][1] for sp in matched)
    bx1 = max(sp["bbox"][2] for sp in matched)
    by1 = max(sp["bbox"][3] for sp in matched)
    dominant = max(matched, key=lambda sp: len(sp["text"].strip()))
    return (bx0, by0, bx1, by1), merged_text, _span_to_style(dominant)


def sample_page_bg_color(page: pymupdf.Page, rect_vis: tuple[float, float, float, float]) -> str:
    """Sample perimeter pixels around rect_vis to detect table/cell background color (#RRGGBB)."""
    try:
        pr = page.rect
        rx0 = max(pr.x0, min(rect_vis[0], rect_vis[2]) - 3.0)
        ry0 = max(pr.y0, min(rect_vis[1], rect_vis[3]) - 3.0)
        rx1 = min(pr.x1, max(rect_or_val(rect_vis[0], rect_vis[2])) + 3.0)
        ry1 = min(pr.y1, max(rect_or_val(rect_vis[1], rect_vis[3])) + 3.0)
        clip = pymupdf.Rect(rx0, ry0, max(rx0 + 4.0, rx1), max(ry0 + 4.0, ry1))
        pix = page.get_pixmap(matrix=pymupdf.Matrix(1.0, 1.0), clip=clip, alpha=False)
        if pix.width < 2 or pix.height < 2:
            return "#FFFFFF"
        rs: list[int] = []
        gs: list[int] = []
        bs: list[int] = []
        for x in range(pix.width):
            for y in (0, pix.height - 1):
                r, g, b = pix.pixel(x, y)[:3]
                rs.append(r)
                gs.append(g)
                bs.append(b)
        for y in range(1, pix.height - 1):
            for x in (0, pix.width - 1):
                r, g, b = pix.pixel(x, y)[:3]
                rs.append(r)
                gs.append(g)
                bs.append(b)
        if not rs:
            return "#FFFFFF"
        rs.sort()
        gs.sort()
        bs.sort()
        mid = len(rs) // 2
        return f"#{rs[mid]:02X}{gs[mid]:02X}{bs[mid]:02X}"
    except Exception:
        return "#FFFFFF"


def rect_or_val(a: float, b: float) -> tuple[float, float]:
    return (float(a), float(b))


def build_freetext_ap_doc(
    width_pt: float,
    height_pt: float,
    text: str,
    style: PdfTextStyle,
    font_match: FontMatchResult,
) -> pymupdf.Document:
    """Render a FreeText box as a crisp 1-page visual PDF using matched OS/embedded/CJK fonts."""
    st = style.normalized()
    w = max(12.0, float(width_pt))
    h = max(10.0, float(height_pt))

    sdoc = pymupdf.open()
    sp = sdoc.new_page(width=w, height=h)

    # Background fill & optional border
    fill_rgb: Optional[tuple[float, float, float]] = None
    if st.bg_mode == "white":
        fill_rgb = (1.0, 1.0, 1.0)
    elif st.bg_mode == "note":
        fill_rgb = hex_to_rgb01("#FFFCE0")
    elif st.bg_mode == "custom":
        fill_rgb = hex_to_rgb01(st.bg_color_hex)

    border_rgb = hex_to_rgb01(st.border_color_hex) if st.border else None
    if fill_rgb is not None or border_rgb is not None:
        inset = 0.5 if border_rgb is not None else 0.0
        box_rect = pymupdf.Rect(inset, inset, max(inset + 1.0, w - inset), max(inset + 1.0, h - inset))
        sp.draw_rect(
            box_rect,
            color=border_rgb,
            fill=fill_rgb,
            width=1.0 if border_rgb is not None else 0.0,
        )

    # Build in-memory font archive so fonts from different directories coexist cleanly
    arch = pymupdf.Archive()
    font_faces: list[str] = []
    family_stack: list[str] = []
    fw_css = "bold" if st.bold else "normal"
    fs_css = "italic" if st.italic else "normal"

    primary_bytes: Optional[bytes] = None
    if font_match.font_path is not None and font_match.font_path.is_file():
        try:
            primary_bytes = font_match.font_path.read_bytes()
        except OSError:
            primary_bytes = None
    elif font_match.embedded_bytes:
        primary_bytes = font_match.embedded_bytes

    if primary_bytes:
        ext = (font_match.embedded_ext or "ttf").lower().lstrip(".")
        if ext not in ("ttf", "otf", "ttc"):
            ext = "ttf"
        fname = f"primary.{ext}"
        arch.add(primary_bytes, fname)
        font_faces.append(
            f"@font-face {{ font-family: 'MaruPrimary'; src: url('{fname}'); "
            f"font-weight: {fw_css}; font-style: {fs_css}; }}"
        )
        family_stack.append("'MaruPrimary'")

    # Add CJK fallback font whenever text includes Hangul/CJK characters
    if _contains_non_ascii_cjk(text):
        cjk_fp = find_cjk_fallback_font(bold=st.bold)
        if cjk_fp is not None and cjk_fp != font_match.font_path:
            try:
                cjk_bytes = cjk_fp.read_bytes()
                cext = cjk_fp.suffix.lstrip(".").lower() or "ttf"
                cname = f"cjk.{cext}"
                arch.add(cjk_bytes, cname)
                font_faces.append(
                    f"@font-face {{ font-family: 'MaruCJK'; src: url('{cname}'); "
                    f"font-weight: {fw_css}; font-style: {fs_css}; }}"
                )
                family_stack.append("'MaruCJK'")
            except OSError:
                pass

    family_stack.append(font_match.generic_css)
    pad_x = 3.0 if (fill_rgb is not None or border_rgb is not None) else 1.0
    pad_y = 2.0 if (fill_rgb is not None or border_rgb is not None) else 0.5
    inner_rect = pymupdf.Rect(pad_x, pad_y, max(pad_x + 4.0, w - pad_x), max(pad_y + 4.0, h - pad_y))

    css = " ".join(font_faces) + (
        f" body {{ margin: 0; padding: 0; font-family: {', '.join(family_stack)}; "
        f"font-size: {st.fontsize:g}pt; font-weight: {fw_css}; font-style: {fs_css}; "
        f"color: {st.text_color_hex}; text-align: {st.align}; line-height: 1.25; }}"
    )
    escaped_html = html.escape(text).replace("\n", "<br>")
    sp.insert_htmlbox(inner_rect, escaped_html, css=css, archive=arch, scale_low=0.5)
    return sdoc


def build_image_stamp_ap_doc(width_pt: float, height_pt: float, image_bytes: bytes) -> pymupdf.Document:
    """Render an image/signature/stamp into a 1-page visual PDF preserving alpha transparency."""
    w = max(12.0, float(width_pt))
    h = max(12.0, float(height_pt))
    sdoc = pymupdf.open()
    sp = sdoc.new_page(width=w, height=h)
    sp.insert_image(pymupdf.Rect(0.0, 0.0, w, h), stream=image_bytes, keep_proportion=False)
    return sdoc


def attach_visual_doc_as_annot_ap(
    target_doc: pymupdf.Document,
    page_index: int,
    annot_xref: int,
    visual_doc: pymupdf.Document,
) -> None:
    """Attach page 0 of visual_doc as annot_xref's /AP /N Form XObject, compensating page rotation.

    IMPORTANT: deleting the temporary scratch page invalidates existing pymupdf.Page Python objects;
    callers must re-acquire target_doc[page_index] after calling this function.
    """
    page = target_doc[page_index]
    rot = int(page.rotation) % 360
    src_page = visual_doc[0]
    vw, vh = float(src_page.rect.width), float(src_page.rect.height)

    rot_doc: Optional[pymupdf.Document] = None
    attach_src = visual_doc
    if rot != 0:
        uw, uh = (vh, vw) if rot in (90, 270) else (vw, vh)
        rot_doc = pymupdf.open()
        rpage = rot_doc.new_page(width=uw, height=uh)
        rpage.show_pdf_page(pymupdf.Rect(0.0, 0.0, uw, uh), visual_doc, 0, rotate=rot, keep_proportion=False)
        attach_src = rot_doc
    else:
        uw, uh = vw, vh

    try:
        scratch = target_doc.new_page(width=uw, height=uh)
        xobj_xref = scratch.show_pdf_page(
            pymupdf.Rect(0.0, 0.0, uw, uh), attach_src, 0, keep_proportion=False
        )
        target_doc.xref_set_key(int(annot_xref), "AP/N", f"{int(xobj_xref)} 0 R")
        target_doc.delete_page(len(target_doc) - 1)
    finally:
        if rot_doc is not None:
            rot_doc.close()
