import json
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urlparse

from kimq import llm
from kimq.utm import utm_params

URL_RE = re.compile(r"https?://[^\s)\]]+")
EMOJI_RE = re.compile("[\U0001F300-\U0001FAFF\u2600-\u27BF\uFE0F\u200D]")


def normalize(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold()).strip()


def find_banned(text: str, banned: list[str]) -> list[str]:
    lowered = normalize(text)
    return [phrase for phrase in banned
            if re.search(rf"(?<![\w]){re.escape(phrase.casefold())}(?![\w])", lowered)]


def shingles(text: str, size: int = 3) -> set:
    words = re.findall(r"\w+", text.casefold())
    return {tuple(words[i:i + size]) for i in range(max(0, len(words) - size + 1))}


def jaccard(a: str, b: str) -> float:
    left, right = shingles(a), shingles(b)
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


def hard_check(post_text: str, first_reply: str, rules: dict, post_key: str) -> list[str]:
    reasons = []
    for label, text in (("post", post_text), ("reply", first_reply)):
        if not text.strip():
            reasons.append(f"{label}: trống")
            continue
        if len(text) > rules["max_post_chars"]:
            reasons.append(f"{label}: dài {len(text)} > {rules['max_post_chars']} ký tự")
        banned = find_banned(text, rules["banned_phrases"])
        if banned:
            reasons.append(f"{label}: có từ cấm {banned}")
        if len(EMOJI_RE.findall(text)) > rules["max_emojis"]:
            reasons.append(f"{label}: quá nhiều emoji")
    if len(re.findall(r"#\w+", post_text)) > rules["max_hashtags"]:
        reasons.append("post: quá nhiều hashtag")
    if URL_RE.search(post_text):
        reasons.append("post: không đặt link trong bài, link nằm ở reply đầu")
    links = URL_RE.findall(first_reply)
    if not links:
        reasons.append("reply: thiếu link UTM")
    for link in links:
        host = urlparse(link).hostname or ""
        if host not in rules["allowed_link_domains"]:
            reasons.append(f"reply: link ngoài domain cho phép ({host})")
        elif utm_params(link).get("utm_content") != post_key:
            reasons.append("reply: link thiếu UTM đúng post_key")
    return reasons


def dup_check(conn, text: str, rules: dict) -> list[str]:
    since = (datetime.now(timezone.utc) - timedelta(days=rules["dup_window_days"])).isoformat()
    reasons = []
    for row in conn.execute("SELECT post_key, text FROM posts WHERE status='posted' AND posted_at>=?", (since,)):
        score = jaccard(text, row["text"] or "")
        if score >= rules["dup_jaccard_max"]:
            reasons.append(f"trùng {score:.2f} với {row['post_key']}")
    return reasons


QC_SYSTEM = """Bạn là biên tập viên kiểm duyệt nội dung Threads cho KimQ Studio. Bạn nghiêm khắc, khách quan.
Chỉ trả về JSON hợp lệ, không giải thích ngoài JSON."""

QC_USER = """BRAND BRAIN:
{brain}

MẪU ĐƯỢC GIỚI THIỆU (sự thật duy nhất về mẫu):
tiêu đề: {title}
mô tả: {description}
loại: {kind}

CÁC BIẾN THỂ CẦN CHẤM:
{variants}

Với mỗi biến thể, kiểm tra:
1. claims_ok: mọi khẳng định về KimQ Studio phải nằm trong mục "Claim được phép"; mọi khẳng định về mẫu phải khớp mô tả mẫu. Không bịa số liệu, không bịa trải nghiệm người dùng.
2. score 1-10: giọng văn đúng mục 4, hook mạnh ở dòng đầu, rõ lợi ích, CTA tự nhiên (xem link ở reply), tiếng Việt tự nhiên có dấu.

Trả về: {{"results": [{{"variant": 0, "claims_ok": true, "unsupported_claims": [], "score": 8, "reasons": ["..."]}}]}}"""


def llm_check(brain: str, template: dict, variants: list[dict], client=None) -> tuple[list[dict], str]:
    payload = json.dumps([{"variant": i, "post": v["text"], "first_reply": v["first_reply"]}
                          for i, v in enumerate(variants)], ensure_ascii=False, indent=1)
    result, model = llm.chat("qc", QC_SYSTEM, QC_USER.format(brain=brain, variants=payload, **template),
                             as_json=True, temperature=0.1, client=client)
    return result["results"], model