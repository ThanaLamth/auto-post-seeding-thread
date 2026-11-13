import json

from kimq.catalog import parse_template


def page(graph):
    return f'<html><script type="application/ld+json">{json.dumps({"@graph": graph})}</script></html>'


def test_parse_image_template():
    graph = [
        {"@type": "BreadcrumbList", "itemListElement": [{"position": 3, "name": "Chân dung"}]},
        {"@type": "CreativeWork", "name": "A", "description": "B", "text": "prompt", "image": "img",
         "author": {"name": "x", "url": "u"}},
    ]
    data = parse_template(page(graph), "url")
    assert data["kind"] == "image" and data["category"] == "Chân dung" and data["prompt"] == "prompt"


def test_parse_video_template():
    graph = [{"@type": "CreativeWork", "name": "A", "text": "p", "image": "i"},
             {"@type": "VideoObject", "contentUrl": "vid"}]
    data = parse_template(page(graph), "url")
    assert data["kind"] == "video" and data["video_url"] == "vid"