import json
import os
import re
from functools import lru_cache

import yaml

from kimq.config import ROOT


class AllModelsFailed(RuntimeError):
    pass


@lru_cache
def role_models() -> dict:
    return yaml.safe_load((ROOT / "config" / "models.yaml").read_text(encoding="utf-8"))["roles"]


def _client():
    from openai import OpenAI

    return OpenAI(
        base_url=os.environ.get("CLIPROXYAPI_BASE_URL", "http://185.169.252.191:8323/v1"),
        api_key=os.environ["CLIPROXYAPI_API_KEY"],
        timeout=180,
        max_retries=1,
    )


def extract_json(text: str):
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip(), flags=re.M)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        from json_repair import repair_json

        match = re.search(r"(\{.*\}|\[.*\])", cleaned, re.S)
        repaired = repair_json(match.group(1) if match else cleaned, return_objects=True)
        if not repaired:
            raise ValueError(f"unparseable JSON: {cleaned[:200]}")
        return repaired


def extract_tags(text: str, tag: str) -> list[str]:
    return [m.strip() for m in re.findall(rf"<{tag}>(.*?)</{tag}>", text, re.S)]


def chat(role: str, system: str, user: str, as_json: bool = False, temperature: float = 0.8,
         max_tokens: int = 2000, client=None):
    client = client or _client()
    errors = []
    for model in role_models()[role]:
        try:
            response = client.chat.completions.create(
                model=model,
                messages=[{"role": "system", "content": system}, {"role": "user", "content": user}],
                temperature=temperature,
                max_tokens=max_tokens,
            )
            content = response.choices[0].message.content or ""
            result = extract_json(content) if as_json else content.strip()
            return result, model
        except Exception as error:
            errors.append(f"{model}: {str(error)[:200]}")
    raise AllModelsFailed("; ".join(errors))