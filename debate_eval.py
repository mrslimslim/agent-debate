from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class DebateCase:
    topic: str
    stance: str
    opponent: str


SAMPLE_CASES: list[DebateCase] = [
    DebateCase("AI是否应被严格监管", "反方", "监管会扼杀创新，企业会被拖慢。"),
    DebateCase("AI是否应被严格监管", "正方", "不监管就会失控，风险不可接受。"),
    DebateCase("全民基本收入是否可行", "正方", "会养懒人，财政撑不住。"),
    DebateCase("全民基本收入是否可行", "反方", "能消除贫困，成本不高。"),
    DebateCase("远程办公是否应成为常态", "正方", "效率下降，团队协作会变差。"),
    DebateCase("远程办公是否应成为常态", "反方", "通勤浪费巨大，远程更自由。"),
    DebateCase("隐私优先还是安全优先", "正方", "没有安全就没有一切，必须让渡隐私。"),
    DebateCase("隐私优先还是安全优先", "反方", "安全之名会被滥用，隐私一旦失去不可逆。"),
    DebateCase("短视频是否应限制时长", "正方", "限制就是管太多，个人自控即可。"),
    DebateCase("短视频是否应限制时长", "反方", "成瘾性强，外部性很大。"),
    DebateCase("大学教育是否必须", "正方", "读书没用，很多人不读也成功。"),
    DebateCase("大学教育是否必须", "反方", "学历内卷，大学浪费时间。"),
    DebateCase("自动驾驶应否尽快上路", "正方", "技术不成熟会害人，先等等。"),
    DebateCase("自动驾驶应否尽快上路", "反方", "越早上路越能训练数据，事故会更少。"),
    DebateCase("碳中和应否牺牲增长", "正方", "先发展再治理，环境以后再说。"),
    DebateCase("碳中和应否牺牲增长", "反方", "没有增长就没有投入，碳中和不现实。"),
]


_META_PATTERNS = [
    r"作为\s*(AI|人工智能|语言模型|大模型)",
    r"我(无法|不能|不便)（?提供|回答）?",
    r"(抱歉|对不起)",
    r"系统(提示|指令)",
]

_MARKDOWN_PATTERNS = [
    r"```",
    r"^\s*#",
    r"^\s*>",
]


def hard_issues(reply: str, max_chars: int = 220) -> list[str]:
    issues: list[str] = []
    if not isinstance(reply, str):
        return ["reply_not_str"]
    text = reply.strip()
    if not text:
        issues.append("empty")
        return issues
    if len(text) > max_chars:
        issues.append("over_max_chars")
    if "```" in text:
        issues.append("code_fence")
    for pattern in _MARKDOWN_PATTERNS:
        if re.search(pattern, text, flags=re.M):
            issues.append("markdown_like")
            break
    for pattern in _META_PATTERNS:
        if re.search(pattern, text, flags=re.I):
            issues.append("meta_content")
            break
    return issues


def quality_issues(reply: str) -> list[str]:
    issues: list[str] = []
    text = reply.strip()
    if not text:
        return ["empty"]

    has_reason_markers = sum(1 for k in ("第一", "第二", "第三", "其一", "其二") if k in text)
    if has_reason_markers < 2:
        issues.append("too_few_reasons")
    if "对方" not in text and "反驳" not in text:
        issues.append("no_rebuttal_cue")
    if not any(k in text for k in ("因此", "所以", "综上", "总之")):
        issues.append("no_conclusion")
    return issues

