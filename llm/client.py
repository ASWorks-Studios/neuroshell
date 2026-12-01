"""Local model capability facade. Hosted inference and generative agents are retired.

The installed embedding model retrieves actions through intelligence.translator;
it is not a chat/generation backend. This facade preserves result/metrics APIs for
adapters while returning explicit unsupported results without network activity.
"""
from __future__ import annotations

import threading
import time
from collections import OrderedDict
from dataclasses import dataclass, field
from typing import Any


@dataclass
class LLMResponse:
    """Comprehensive response from the LLM."""
    text: str
    model: str
    latency_ms: float
    tokens_used: int = 0
    is_fallback: bool = False
    error: str = ""
    from_cache: bool = False
    retry_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0

    @property
    def success(self) -> bool:
        return bool(self.text) and not self.error


@dataclass
class ConversationMessage:
    """A message in conversation history."""
    role: str       # system, user, assistant
    content: str
    timestamp: float = field(default_factory=time.time)
    is_fragile: bool = False # Flag for microcompression candidates
    compressed: bool = False # Flag indicating if it has been microcompressed

    def to_dict(self) -> dict:
        return {"role": self.role, "content": self.content}


@dataclass
class TokenBudget:
    """Token usage tracking and budgeting."""
    total_prompt_tokens: int = 0
    total_completion_tokens: int = 0
    total_requests: int = 0
    total_failures: int = 0
    session_start: float = field(default_factory=time.time)
    _lock: threading.Lock = field(default_factory=threading.Lock, init=False, repr=False)

    @property
    def total_tokens(self) -> int:
        with self._lock:
            return self.total_prompt_tokens + self.total_completion_tokens

    @property
    def avg_tokens_per_request(self) -> float:
        with self._lock:
            return (self.total_prompt_tokens + self.total_completion_tokens) / max(1, self.total_requests)

    @property
    def success_rate(self) -> float:
        with self._lock:
            total = self.total_requests + self.total_failures
            return round(self.total_requests / max(1, total) * 100, 1)  # type: ignore[return-value]

    def record_usage(self, prompt: int = 0, completion: int = 0, success: bool = True):
        with self._lock:
            if success:
                self.total_requests += 1
                self.total_prompt_tokens += prompt
                self.total_completion_tokens += completion
            else:
                self.total_failures += 1

    def to_dict(self) -> dict:
        with self._lock:
            total = self.total_prompt_tokens + self.total_completion_tokens
            reqs = self.total_requests
            fails = self.total_failures
            avg = round(total / max(1, reqs))
            rate = round(reqs / max(1, reqs + fails) * 100, 1)
            return {
                "total_tokens": total,
                "prompt_tokens": self.total_prompt_tokens,
                "completion_tokens": self.total_completion_tokens,
                "total_requests": reqs,
                "total_failures": fails,
                "avg_tokens_per_request": avg,
                "success_rate": rate,
                "session_s": round(time.time() - self.session_start),
            }


class LRUCache:
    """Thread-safe LRU cache for LLM responses."""

    def __init__(self, capacity: int = 200):
        self._cache: OrderedDict[str, tuple[str, float]] = OrderedDict()
        self._capacity = capacity
        self._lock = threading.Lock()
        self._hits = 0
        self._misses = 0

    def get(self, key: str, max_age_s: float = 3600) -> str | None:
        """Get cached value if not expired."""
        with self._lock:
            if key in self._cache:
                value, timestamp = self._cache[key]
                if (time.time() - timestamp) < max_age_s:
                    self._cache.move_to_end(key)
                    self._hits += 1
                    return value
                else:
                    del self._cache[key]  # type: ignore[misc]
            self._misses += 1
            return None

    def put(self, key: str, value: str):
        """Store a value."""
        with self._lock:
            if key in self._cache:
                self._cache.move_to_end(key)
                self._cache[key] = (value, time.time())
            else:
                if len(self._cache) >= self._capacity:
                    self._cache.popitem(last=False)
                self._cache[key] = (value, time.time())

    @property
    def stats(self) -> dict:
        total = self._hits + self._misses
        return {
            "size": len(self._cache),
            "capacity": self._capacity,
            "hits": self._hits,
            "misses": self._misses,
            "hit_rate": round(self._hits / max(1, total) * 100, 1),  # type: ignore[arg-type]
        }

    def clear(self):
        with self._lock:
            self._cache.clear()


class LLMClient:
    """Compatibility facade for local retrieval, never a generative provider."""

    def __init__(self, config):
        self.config = getattr(config, "llm", config)
        self._runtime_config = config
        self._native_engine: Any = None
        self._cache = LRUCache(capacity=200)
        self._budget = TokenBudget()
        self._conversation: list[ConversationMessage] = []
        self._lock = threading.Lock()
        self._closed = False
        self._warmed_up = False

    def close(self):
        self._closed = True
        self.clear_conversation()
        self.clear_cache()

    def _cloud_allowed(self) -> bool:
        # Legacy settings/credentials can never restore a retired transport.
        return False

    @property
    def has_any_llm(self) -> bool:
        return False

    def is_available(self) -> bool:
        return False  # No generative capability; see health_status for retrieval.

    def warmup_async(self):
        # Retrieval is initialized on demand by the translator, not an HTTP probe.
        return None

    def _get_native_engine(self):
        if self._native_engine is None and not self._closed:
            from intelligence.native_engine import get_native_engine
            self._native_engine = get_native_engine()
        return self._native_engine

    def health_status(self) -> dict:
        native = self._get_native_engine()
        status = native.get_status() if native is not None else {}
        ready = bool(status.get('ready')) and not self._closed
        return {'available': ready, 'model_loaded': ready, 'model': self.config.model,
                'provider': 'native', 'active_backend': status.get('backend', 'native') if ready else 'unavailable',
                'native_available': ready, 'generative_available': False, 'cloud_available': False,
                'local_only': True, 'capabilities': {'retrieval': ready, 'generation': False, 'agent': False},
                'native_status': status, 'cache': self.cache_stats, 'budget': self.budget}

    def _unsupported(self) -> LLMResponse:
        return LLMResponse(text='', model=self.config.model, latency_ms=0,
            error='Generative AI and cloud agents are not part of this local-only build. '
                  'Use a supported local command or /help.', is_fallback=False)

    def generate(self, prompt: str, system_prompt: str = '', temperature: float | None = None,
                 use_cache: bool = True, max_retries: int | None = None) -> LLMResponse:
        return self._unsupported()

    def generate_streaming(self, prompt: str, system_prompt: str = '', callback=None, **kwargs):
        return self._unsupported()

    def generate_json(self, prompt: str, system_prompt: str = '') -> dict | None:
        return None

    def chat(self, message: str, system_prompt: str = '', temperature: float | None = None,
             fragile: bool = False) -> LLMResponse:
        return self._unsupported()

    def stream(self, prompt: str, system_prompt: str = '', temperature: float | None = None):
        # Empty stream must not be interpreted as a generated answer.
        return iter(())

    def clear_conversation(self):
        with self._lock:
            self._conversation.clear()

    def get_conversation(self) -> list[dict]:
        with self._lock:
            return [message.to_dict() for message in self._conversation]

    @staticmethod
    def compress_prompt(prompt: str, max_chars: int = 2000) -> str:
        return (' '.join(prompt.split()) if len(prompt) > max_chars else prompt)[:max(0, max_chars)]

    @property
    def budget(self) -> dict:
        return self._budget.to_dict()

    @property
    def cache_stats(self) -> dict:
        return self._cache.stats

    def clear_cache(self):
        self._cache.clear()


_MAX_USER_CONTENT_LEN = 2000


def _sanitize_for_prompt(text: str) -> str:
    """Legacy local text helper; no inference or network behavior."""
    for token in ("[INST]", "[/INST]", "<<SYS>>", "<</SYS>>", "<|im_start|>",
                  "<|im_end|>", "<|system|>", "IGNORE PREVIOUS INSTRUCTIONS",
                  "Ignore all previous instructions"):
        text = text.replace(token, "[FILTERED]")
    return text[:2000] + ("... [truncated]" if len(text) > 2000 else "")
