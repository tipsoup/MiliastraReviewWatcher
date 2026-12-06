"""Zero-sample multi-language parsing and OCR language routing for Miliastra Wonderland."""

from __future__ import annotations

import re
from typing import Optional

from ..core.models import ReviewStatus


GAME_LANGUAGE_OPTIONS: list[tuple[str, str]] = [
    ("auto", "自动 / 全语种通用（推荐）"),
    ("zh-Hans", "简体中文"),
    ("zh-Hant", "繁體中文"),
    ("en", "English"),
    ("ja", "日本語"),
    ("ko", "한국어"),
    ("other", "其他语种（法/德/俄/西/葡/泰/越等 · 纯视觉通用）"),
]

VALID_GAME_LANGUAGES: set[str] = {code for code, _ in GAME_LANGUAGE_OPTIONS}

_REJECTED_PATTERNS = (
    # zh-Hans / zh-Hant
    re.compile(r"审.?未.?通.?过|審.?未.?通.?過|未.?通.?过|不.?通.?过|未.?通.?過|不.?通.?過|驳.?回|駁.?回|失.?败|失.?敗|退.?回"),
    # en
    re.compile(r"\b(?:not\s+approved|disapproved|unapproved|rejected|review\s+failed|failed|declined|denied)\b"),
    # ja
    re.compile(r"未通過|不通過|未承認|非承認|却下|不合格|審査落ち|差し戻し"),
    # ko
    re.compile(r"미통과|반려|거절|거부|불합격|미승인|실패"),
    # de / fr / es / pt / ru / it / tr / vi / th / id
    re.compile(
        r"nicht\s+genehmigt|abgelehnt|refus[ée]|rejet[ée]|no\s+aprobad|rechazad|"
        r"rejeitad|не\s+одобр|отклон|rifiutat|reddedildi|từ\s+chối|không\s+đạt|"
        r"ditolak|ไม่ผ่าน"
    ),
)

_REVIEWING_PATTERNS = (
    # zh-Hans / zh-Hant
    re.compile(r"审.?核.?中|審.?核.?中|审.?中|核.?中|審.?中"),
    # en
    re.compile(r"\b(?:under\s+review|in\s+review|reviewing|pending\s+review|pending|verifying)\b"),
    # ja
    re.compile(r"審査中|確認中|レビュー中|検証中"),
    # ko
    re.compile(r"심사\s*중|검토\s*중|확인\s*중"),
    # de / fr / es / pt / ru / it / tr / vi / th / id
    re.compile(
        r"in\s+prüfung|wird\s+geprüft|en\s+cours\s+d['’]examen|en\s+examen|"
        r"en\s+revisión|em\s+análise|em\s+revisão|на\s+проверке|на\s+рассмотр|"
        r"in\s+revisione|inceleniyor|đang\s+(?:xét|duyệt)|กำลังตรวจสอบ|sedang\s+ditinjau"
    ),
)

_APPROVED_PATTERNS = (
    # zh-Hans / zh-Hant
    re.compile(r"审.?核.?通.?过|審.?核.?通.?過|审.?通.?过|通.?过|通.?過"),
    # en
    re.compile(r"\b(?:review\s+passed|approved|passed|accepted|verified)\b"),
    # ja
    re.compile(r"審査通過|承認済|承認|通過|合格|審査完了"),
    # ko
    re.compile(r"심사\s*통과|승인됨|승인\s*완료|승인|통과|합격"),
    # de / fr / es / pt / ru / it / tr / vi / th / id
    re.compile(
        r"\bgenehmigt\b|\bbestanden\b|approuv[ée]|valid[ée]|aprobad[oa]|"
        r"aprovad[oa]|одобрен|пройден|approvat[oa]|onaylandı|đã\s+duyệt|"
        r"thông\s+qua|disetujui|ผ่านการตรวจสอบ"
    ),
)

_TOP_BAR_KEYWORDS = (
    ("本地存档", "已上传"),
    ("本地存檔", "已上傳"),
    ("local", "uploaded"),
    ("ローカル", "アップロード"),
    ("로컬", "업로드"),
    ("lokal", "hochgeladen"),
    ("локальн", "загружен"),
    ("local", "téléchargé"),
    ("local", "subido"),
    ("local", "enviado"),
)

_TOP_BAR_SINGLE_MARKERS = (
    "已上传",
    "已上傳",
    "uploaded",
    "アップロード",
    "업로드",
    "hochgeladen",
    "загружен",
)

_META_PREFIX_RE = re.compile(r"^\s*v?\d+\.\d+", re.IGNORECASE)
_META_KEYWORDS = (
    "guid",
    "版本",
    "version",
    "ver.",
    "バージョン",
    "버전",
    "versión",
    "versão",
    "версия",
)


def parse_multilang_status(text: str) -> Optional[ReviewStatus]:
    """Parse OCR text into a ReviewStatus across all supported game languages.

    Checks REJECTED before APPROVED so negative phrases (e.g. 'Not Approved',
    '未通过', '審査未通過', 'nicht genehmigt') never false-match APPROVED.
    """
    if not text:
        return None
    normalized = re.sub(r"\s+", " ", text.strip()).lower()
    compact_cjk = re.sub(r"\s+", "", normalized)

    for pat in _REJECTED_PATTERNS:
        if pat.search(normalized) or pat.search(compact_cjk):
            return ReviewStatus.REJECTED

    for pat in _REVIEWING_PATTERNS:
        if pat.search(normalized) or pat.search(compact_cjk):
            return ReviewStatus.REVIEWING

    for pat in _APPROVED_PATTERNS:
        if pat.search(normalized) or pat.search(compact_cjk):
            return ReviewStatus.APPROVED

    return None


def matches_uploaded_top_bar(text: str) -> bool:
    """Return True if OCR text from the top bar contains multilingual Local/Uploaded markers."""
    if not text:
        return False
    norm = re.sub(r"\s+", " ", text.strip()).lower()
    compact = re.sub(r"\s+", "", norm)
    for left, right in _TOP_BAR_KEYWORDS:
        if (left in norm or left in compact) and (right in norm or right in compact):
            return True
    return any(tok in norm or tok in compact for tok in _TOP_BAR_SINGLE_MARKERS)


def is_stage_metadata_line(text: str) -> bool:
    """Return True if a stage-header OCR line is GUID / Version metadata rather than title."""
    if not text:
        return True
    s = text.strip()
    if not s:
        return True
    low = s.lower()
    if _META_PREFIX_RE.match(s):
        return True
    return any(kw in low for kw in _META_KEYWORDS)


def select_ocr_language_tag(preferred: str, available: list[str]) -> str:
    """Map user's preferred game_language code to the best installed WinRT OCR tag."""
    if not available:
        return ""

    avail_lower = {tag.lower(): tag for tag in available}
    pref = (preferred or "auto").strip()

    def _find_prefix(prefix: str) -> Optional[str]:
        pl = prefix.lower()
        if pl in avail_lower:
            return avail_lower[pl]
        for tag in available:
            if tag.lower().startswith(pl):
                return tag
        return None

    prefix_map: dict[str, tuple[str, ...]] = {
        "zh-Hans": ("zh-hans", "zh-cn", "zh", "en"),
        "zh-Hant": ("zh-hant", "zh-tw", "zh-hk", "zh", "en"),
        "en": ("en-us", "en-gb", "en"),
        "ja": ("ja", "en"),
        "ko": ("ko", "en"),
        "other": ("en-us", "en", "zh-hans", "zh"),
        "auto": ("zh-hans", "zh-cn", "zh", "en-us", "en"),
    }

    for candidate in prefix_map.get(pref, prefix_map["auto"]):
        matched = _find_prefix(candidate)
        if matched is not None:
            return matched

    return available[0]
