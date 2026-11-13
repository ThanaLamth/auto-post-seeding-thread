from kimq.brain import guardrails
from kimq.qc import find_banned, hard_check, jaccard
from kimq.utm import build_link

RULES = guardrails()


def test_banned_matches_whole_phrase_only():
    assert find_banned("Đây là app tốt nhất", RULES["banned_phrases"]) == ["tốt nhất"]
    assert find_banned("vibe rất chill", RULES["banned_phrases"]) == []


def test_hard_check_accepts_clean_post():
    link = build_link("https://studio.kimq.tech/mau/x-abc123", "kimqtech", "p1")
    assert hard_check("Hook hay\nNội dung ngắn", f"Câu lệnh đầy đủ ở đây {link}", RULES, "p1") == []


def test_hard_check_flags_link_in_post_and_bad_utm():
    reasons = hard_check("xem https://studio.kimq.tech", "link https://studio.kimq.tech/?utm_content=other", RULES, "p1")
    assert any("không đặt link" in r for r in reasons)
    assert any("UTM" in r for r in reasons)


def test_hard_check_flags_foreign_domain_and_length():
    reasons = hard_check("x" * 600, "https://evil.com/?utm_content=p1", RULES, "p1")
    assert any("dài" in r for r in reasons)
    assert any("domain" in r for r in reasons)


def test_jaccard():
    assert jaccard("một hai ba bốn", "một hai ba bốn") == 1.0
    assert jaccard("một hai ba", "bốn năm sáu") == 0.0