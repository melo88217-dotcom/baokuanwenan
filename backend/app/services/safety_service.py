from __future__ import annotations

import re
from dataclasses import dataclass

from app.brand_profile import BRAND_NAME, normalize_public_brand_names
from app.schemas import SafetyIssue, SafetyReport


SECRET_PATTERNS: list[tuple[str, str, str]] = [
    ("API Key", r"\b(sk-[A-Za-z0-9_\-]{12,}|ak-[A-Za-z0-9_\-]{12,})\b", "把密钥移到 .env，并轮换已暴露的 key。"),
    ("Token", r"(?i)\b(token|secret|api[_-]?key)\b\s*[:=]\s*[A-Za-z0-9_\-\.]{12,}", "不要在代码或文案中出现 token/secret。"),
    ("私钥", r"-----BEGIN (?:RSA |OPENSSH |EC |DSA )?PRIVATE KEY-----", "私钥文件不能提交，也不能进入生成上下文。"),
    ("数据库连接串", r"(?i)\b(?:postgres|mysql|mongodb|redis)://[^\s]+", "数据库连接串应放入 .env。"),
    ("Cookie", r"(?i)\bcookie\b\s*[:=]\s*[^;\n]{12,}", "Cookie 属于敏感凭据，不能公开。"),
]

PII_PATTERNS: list[tuple[str, str, str]] = [
    ("手机号", r"(?<!\d)(?:\+?86[-\s]?)?1[3-9]\d{9}(?!\d)", "删除或打码手机号。"),
    ("邮箱", r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b", "删除或打码邮箱。"),
    ("身份证", r"(?<!\d)\d{17}[\dXx](?!\d)", "身份证号不能进入公开文案。"),
    ("疑似详细地址", r"(?:省|市|区|县|路|街|号楼|单元|室).{0,18}(?:\d{1,4}号|\d{1,3}室)", "发布前确认地址是否可公开。"),
    ("微信/联系方式", r"(?i)(微信|VX|V信|联系我|加我).{0,8}[A-Za-z0-9_\-]{5,}", "联系方式发布前需要人工确认。"),
]

MARKETING_PATTERNS: list[tuple[str, str, str]] = [
    ("绝对化表达", r"(最顶级|全网第一|百分百|100%|永久有效|绝对不会|稳赚|零风险)", "改成可验证、克制的表达。"),
    ("夸大承诺", r"(立刻成交|马上暴富|保证转化|包过|必火|必爆)", "避免承诺结果，用案例或条件限定。"),
]


@dataclass
class SafetyMatch:
    label: str
    risk: str
    evidence: str
    suggestion: str


def _mask(value: str) -> str:
    compact = value.strip().replace("\n", " ")
    if len(compact) <= 8:
        return compact
    return f"{compact[:4]}...{compact[-4:]}"


def _collect_matches(copy: str, forbidden_words: list[str]) -> list[SafetyMatch]:
    matches: list[SafetyMatch] = []

    if normalize_public_brand_names(copy) != copy:
        matches.append(
            SafetyMatch(
                "品牌名称不统一",
                "中",
                "检测到历史名称或简称",
                f"公司及品牌名称统一改为“{BRAND_NAME}”；个人 IP 可保留规范称呼。",
            )
        )

    for label, pattern, suggestion in SECRET_PATTERNS:
        for found in re.findall(pattern, copy):
            evidence = found if isinstance(found, str) else " ".join(found)
            matches.append(SafetyMatch(label, "高", _mask(evidence), suggestion))

    for label, pattern, suggestion in PII_PATTERNS:
        for found in re.findall(pattern, copy):
            evidence = found if isinstance(found, str) else " ".join(found)
            matches.append(SafetyMatch(label, "中", _mask(evidence), suggestion))

    for label, pattern, suggestion in MARKETING_PATTERNS:
        for found in re.findall(pattern, copy):
            evidence = found if isinstance(found, str) else " ".join(found)
            matches.append(SafetyMatch(label, "中", _mask(evidence), suggestion))

    for word in forbidden_words:
        normalized = word.strip()
        if normalized and normalized in copy:
            matches.append(
                SafetyMatch(
                    "禁用词",
                    "中",
                    _mask(normalized),
                    f"删除或替换禁用词「{normalized}」。",
                )
            )

    return matches


def check_copy_safety(copy: str, forbidden_words: list[str] | None = None) -> SafetyReport:
    forbidden_words = forbidden_words or []
    matches = _collect_matches(copy, forbidden_words)
    risk_order = {"低": 0, "中": 1, "高": 2}
    risk_level = "低"
    for match in matches:
        if risk_order[match.risk] > risk_order[risk_level]:
            risk_level = match.risk

    score = max(45, 96 - sum(18 if issue.risk == "高" else 10 for issue in matches))
    return SafetyReport(
        risk_level=risk_level,  # type: ignore[arg-type]
        score=score,
        issues=[
            SafetyIssue(
                label=match.label,
                risk=match.risk,  # type: ignore[arg-type]
                evidence=match.evidence,
                suggestion=match.suggestion,
            )
            for match in matches[:20]
        ],
        checked_items=["品牌名称", "禁用词", "隐私信息", "密钥凭据", "夸大承诺", "平台敏感表达"],
    )
