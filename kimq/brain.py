import re

import yaml

from kimq.config import ROOT

BRAIN_PATH = ROOT / "product-marketing.md"


def load_brain() -> str:
    return BRAIN_PATH.read_text(encoding="utf-8")


def section(text: str, number: int) -> str:
    match = re.search(rf"^## {number}\..*?(?=^## \d+\.|\Z)", text, re.S | re.M)
    return match.group(0).strip() if match else ""


def allowed_claims(text: str) -> list[str]:
    return re.findall(r"^\d+\.\s+(.+)$", section(text, 5), re.M)


def load_yaml(name: str) -> dict:
    return yaml.safe_load((ROOT / "config" / name).read_text(encoding="utf-8"))


def accounts(role: str | None = None) -> list[dict]:
    items = load_yaml("accounts.yaml")["accounts"]
    return [a for a in items if role is None or a["role"] == role]


def guardrails() -> dict:
    return load_yaml("guardrails.yaml")