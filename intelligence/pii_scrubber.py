# NeuroShell PII Scrubbing Filter
# Copyright (c) 2024-2026 Abneesh Singh. All rights reserved.
"""
Zero-Trust privacy filter that automatically redacts sensitive data
(passwords, API keys, tokens, secrets) from text BEFORE it is sent
to any cloud LLM provider. Runs entirely locally.
"""

import re

# Patterns that match common secret formats
_PII_PATTERNS = [
    # AWS Keys (long-term AKIA and temporary STS ASIA/ABIA/ACCA)
    (re.compile(r"\b(?:AKIA|ASIA|ABIA|ACCA)[0-9A-Z]{16}\b"), "[REDACTED_AWS_ACCESS_KEY]"),
    (re.compile(r"['\"]?(?:aws_secret_access_key|AWS_SECRET(?:_ACCESS_KEY)?)['\"]?\s*[=:]\s*['\"]?[^\s'\",;}{]+['\"]?", re.I), "[REDACTED_AWS_SECRET]"),
    # Generic API Keys (env, key=value, or JSON quoted keys)
    (re.compile(r"['\"]?(?:api[_-]?key|apikey|api[_-]?token)['\"]?\s*[=:]\s*['\"]?[^\s'\",;}{]{16,}['\"]?", re.I), "[REDACTED_API_KEY]"),
    # Bearer & HTTP Basic auth tokens
    (re.compile(r"Bearer\s+[A-Za-z0-9\-._~+/]+=*", re.I), "Bearer [REDACTED_TOKEN]"),
    (re.compile(r"\bBasic\s+[A-Za-z0-9+/]{8,}={0,2}"), "Basic [REDACTED_TOKEN]"),
    # GitHub tokens (classic ghp_/gho_/ghu_/ghs_/ghr_ and fine-grained github_pat_)
    (re.compile(r"(?:gh[pousr]_[A-Za-z0-9_]{36,}|github_pat_[A-Za-z0-9_]{20,})"), "[REDACTED_GITHUB_TOKEN]"),
    # GitLab personal/project/group access tokens
    (re.compile(r"\bglpat-[A-Za-z0-9\-_]{20,}\b"), "[REDACTED_GITLAB_TOKEN]"),
    # Slack tokens
    (re.compile(r"\bxox[baprs]-[A-Za-z0-9\-]{10,}\b"), "[REDACTED_SLACK_TOKEN]"),
    # Google Cloud / Firebase API keys
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"), "[REDACTED_GCP_KEY]"),
    # HuggingFace tokens
    (re.compile(r"\bhf_[A-Za-z0-9]{20,}\b"), "[REDACTED_HF_TOKEN]"),
    # Groq API keys
    (re.compile(r"\bgsk_[A-Za-z0-9]{20,}\b"), "[REDACTED_GROQ_KEY]"),
    # Stripe API keys (must precede generic sk- OpenAI pattern)
    (re.compile(r"\b(?:sk|pk|rk)_(?:live|test)_[A-Za-z0-9]{16,}\b"), "[REDACTED_STRIPE_KEY]"),
    # npm & PyPI tokens
    (re.compile(r"\bnpm_[A-Za-z0-9]{30,}\b"), "[REDACTED_NPM_TOKEN]"),
    (re.compile(r"\bpypi-[A-Za-z0-9\-_]{20,}\b"), "[REDACTED_PYPI_TOKEN]"),
    # Anthropic keys (must precede generic sk- OpenAI pattern)
    (re.compile(r"sk-ant-[A-Za-z0-9\-_]{20,}"), "[REDACTED_ANTHROPIC_KEY]"),
    # OpenAI keys (legacy sk-... and project/service-account sk-proj-/sk-svcacct-)
    (re.compile(r"sk-(?:proj-|svcacct-|live-|test-)?[A-Za-z0-9_\-]{20,}"), "[REDACTED_OPENAI_KEY]"),
    # JSON Web Tokens (JWT)
    (re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b"), "[REDACTED_JWT]"),
    # Private keys (PEM & PGP)
    (re.compile(r"-----BEGIN (?:(?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----[\s\S]*?-----END (?:(?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY|PGP PRIVATE KEY BLOCK)-----"), "[REDACTED_PRIVATE_KEY]"),
    # Passwords in key-value / JSON strings (supports quoted passwords with spaces)
    (
        re.compile(
            r"['\"]?(?:password|passwd|pwd)['\"]?\s*[=:]\s*(?:\"[^\"\r\n]+\"|'[^'\r\n]+'|[^\s'\",;}{]+)",
            re.I,
        ),
        "[REDACTED_PASSWORD]",
    ),
    # HTTP/HTTPS URLs with embedded user:pass@ credentials
    (re.compile(r"(https?://)[^\s:@/]+:[^\s@/]+@", re.I), r"\1[REDACTED_CREDENTIALS]@"),
    # Database connection strings (linear-time negated char classes — avoids ReDoS)
    (re.compile(r"(?:mongodb(?:\+srv)?|postgres(?:ql)?|mysql|rediss?|amqp)://[^\s:@/]+:[^\s@/]+@", re.I), "[REDACTED_DB_CONN]://***@"),
    # Generic secrets in env vars / JSON
    (re.compile(r"['\"]?(?:SECRET|TOKEN|CREDENTIALS?|AUTH)['\"]?\s*[=:]\s*['\"]?[^\s'\",;}{]{8,}['\"]?", re.I), "[REDACTED_SECRET]"),
    # IP addresses (optional — can be noisy)
    # (re.compile(r"\b\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3}\b"), "[REDACTED_IP]"),
]


def scrub(text: str | None) -> str:
    """Redact all detected PII/secrets from text."""
    if text is None:
        return ""
    if not isinstance(text, str):
        text = str(text)
    if not text:
        return ""
    result = text
    for pattern, replacement in _PII_PATTERNS:
        result = pattern.sub(replacement, result)
    return result


def contains_secrets(text: str | None) -> bool:
    """Check if text contains any detectable secrets."""
    if not text or not isinstance(text, str):
        return False
    return any(pattern.search(text) for pattern, _ in _PII_PATTERNS)


def _scrub_value(value):
    if isinstance(value, str):
        return scrub(value)
    if isinstance(value, dict):
        return scrub_dict(value)
    if isinstance(value, list):
        return [_scrub_value(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_scrub_value(v) for v in value)
    return value


def scrub_dict(data: dict) -> dict:
    """Recursively scrub all string values in a dictionary (including nested lists of dicts)."""
    return {key: _scrub_value(value) for key, value in data.items()}
