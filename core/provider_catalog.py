"""Provider metadata shared by native settings, Python settings, and the GUI."""
from typing import TypedDict

from config import LLMConfig


class Provider(TypedDict):
    id: str
    name: str
    desc: str
    url: str
    needs_key: bool
    default_model: str
    default_url: str
    env_key: str | None


PROVIDERS: list[Provider] = [{
    "id": "native", "name": "Native (Local Dual-Engine)",
    "desc": "Translate plain English, fix errors, and explain commands locally via BGE-Small INT8 + Qwen2.5-Coder-0.5B Q4_K_M. Zero cloud calls.",
    "url": "", "needs_key": False, "default_model": LLMConfig().model,
    "default_url": "", "env_key": None,
}]
