from __future__ import annotations

import re
import secrets
from urllib.parse import parse_qs, urlparse

# 去掉容易混淆的 0/O/1/I，8 位随机 UID 共 32^8 ≈ 1.1e12 种组合，不可枚举、非自增。
UID_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
UID_LENGTH = 8
_UID_RE = re.compile(r"^[A-Z0-9]{8}$")


def generate_uid() -> str:
    return "".join(secrets.choice(UID_ALPHABET) for _ in range(UID_LENGTH))


def normalize_uid(value: str | None) -> str:
    return (value or "").strip().upper()


def is_valid_uid(value: str) -> bool:
    return bool(_UID_RE.fullmatch(value))


def extract_uid(value: str | None) -> str:
    """支持 8 位 UID、邀请链接（/invite/<uid>）或带 ?uid= 的链接。"""
    raw = (value or "").strip()
    if not raw:
        return ""
    if "://" in raw or raw.startswith("/") or "?" in raw:
        parsed = urlparse(raw)
        from_query = parse_qs(parsed.query).get("uid")
        if from_query:
            return normalize_uid(from_query[0])
        match = re.search(r"/invite/([A-Za-z0-9]+)", parsed.path)
        if match:
            return normalize_uid(match.group(1))
    return normalize_uid(raw)
