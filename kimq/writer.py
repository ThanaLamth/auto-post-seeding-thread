import json

from kimq import llm

HOOK_TYPES = {
    "ket_qua": "mở bằng kết quả nhìn thấy được trong ảnh/video",
    "cau_hoi": "mở bằng một câu hỏi chạm nỗi đau hoặc tò mò",
    "meo": "mở bằng một mẹo cụ thể, dạng 'mẹo nhỏ: ...'",
    "trend": "mở bằng việc đây là kiểu ảnh/video đang được nhiều người làm",
    "thu_thach": "mở bằng lời rủ thử, dạng 'thử làm cái này trong 1 phút'",
}

WRITER_SYSTEM = """Bạn là copywriter Threads tiếng Việt của KimQ Studio.
Tuân thủ tuyệt đối Brand Brain. Chỉ dùng claim trong mục "Claim được phép" và thông tin của mẫu được cho.
Không bịa số liệu, không bịa trải nghiệm hay lời khách hàng. Chỉ trả về đúng định dạng thẻ được yêu cầu."""

WRITER_USER = """BRAND BRAIN:
{brain}

MẪU HÔM NAY (bài kèm ảnh kết quả của mẫu này):
tiêu đề: {title}
mô tả: {description}
chủ đề: {category}
loại: {kind}
câu lệnh gốc: {prompt}

KIỂU HOOK: {hook_type} — {hook_desc}

Viết 3 biến thể bài Threads khác nhau rõ rệt. Mỗi biến thể gồm:
- "text": bài đăng 200-450 ký tự, dòng đầu là hook, xuống dòng nhiều, nói ảnh/video trong bài làm bằng mẫu này trên KimQ Studio, trích 1 đoạn ngắn câu lệnh tiếng Việt để người đọc thấy dễ, kết bằng câu mời xem link/câu lệnh đầy đủ ở reply đầu tiên. KHÔNG chèn link, tối đa 1 hashtag.
- "first_reply": reply đầu tiên của chính KimQ, 80-250 ký tự, có đúng chuỗi {{LINK}} (hệ thống sẽ thay bằng link mẫu), nói bấm vào là có câu lệnh điền sẵn, đăng nhập Google là thử được.
{feedback}
Trả về đúng 3 khối, không thêm gì khác:
<variant><text>...</text><first_reply>...</first_reply></variant>"""


def write_variants(brain: str, template: dict, hook_type: str, feedback: str = "", client=None,
                   hook_desc: str | None = None):
    data = {**template, "prompt": (template.get("prompt") or "")[:1200]}
    extra = f"\nBản trước bị QC trả về, sửa theo góp ý:\n{feedback}\n" if feedback else ""
    result, model = llm.chat("writer", WRITER_SYSTEM,
                             WRITER_USER.format(brain=brain, hook_type=hook_type,
                                                hook_desc=hook_desc or HOOK_TYPES.get(hook_type, hook_type),
                                                feedback=extra, **data),
                             client=client)
    variants = []
    for block in llm.extract_tags(result, "variant"):
        text, reply = llm.extract_tags(block, "text"), llm.extract_tags(block, "first_reply")
        if text and reply and text[0] and reply[0]:
            variants.append({"text": text[0], "first_reply": reply[0]})
    if not variants:
        raise ValueError(f"writer returned no usable variants: {result[:300]}")
    return variants, model


def fill_link(variant: dict, link: str) -> dict:
    reply = variant["first_reply"]
    reply = reply.replace("{LINK}", link) if "{LINK}" in reply else f"{reply.rstrip()}\n{link}"
    return {"text": variant["text"].strip(), "first_reply": reply.strip()}