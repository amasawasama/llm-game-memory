"""Stateless text-only API adapters, standard library only.

No tool definitions, provider conversations, previous_response_id, or automatic
summaries. The request receives only the explicitly assembled experiment payload.
"""

from __future__ import annotations

import json
import os
import time
from urllib.request import Request, urlopen
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from ..common import Reply, encode

DEFAULTS = {
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "openai_chat": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "anthropic": ("https://api.anthropic.com/v1", "ANTHROPIC_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta", "GEMINI_API_KEY"),
}


class ProviderError(RuntimeError):
    """Message deliberately excludes credentials and provider response bodies."""


class APIModel:
    def __init__(self, spec: dict):
        self.spec = spec
        self.provider = spec["provider"]
        base, env = DEFAULTS[self.provider]
        self.base = spec.get("base_url", base).rstrip("/")
        self.key_env = spec.get("api_key_env", env)

    def request(self, system: str, payload: dict) -> tuple[str, dict, dict]:
        key = os.environ.get(self.key_env)
        if not key:
            raise ProviderError(f"Missing environment variable {self.key_env}")
        model, options = self.spec["model"], dict(self.spec.get("options", {}))
        text = encode(payload)
        cap = self.spec.get("max_output_tokens", 1024)
        headers = {"Content-Type": "application/json"}
        if self.provider == "openai":
            endpoint = self.base + "/responses"
            headers["Authorization"] = "Bearer " + key
            body = {
                "model": model,
                "instructions": system,
                "input": text,
                "max_output_tokens": cap,
                "store": False,
                **options,
            }
        elif self.provider == "openai_chat":
            endpoint = self.base + "/chat/completions"
            headers["Authorization"] = "Bearer " + key
            body = {
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": text},
                ],
                "max_completion_tokens": cap,
                **options,
            }
        elif self.provider == "anthropic":
            endpoint = self.base + "/messages"
            headers.update(
                {
                    "x-api-key": key,
                    "anthropic-version": self.spec.get("api_version", "2023-06-01"),
                }
            )
            body = {
                "model": model,
                "system": system,
                "messages": [{"role": "user", "content": text}],
                "max_tokens": cap,
                **options,
            }
        else:
            endpoint = (
                self.base + "/models/" + quote(model, safe="-._") + ":generateContent"
            )
            headers["x-goog-api-key"] = key
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [{"role": "user", "parts": [{"text": text}]}],
                "generationConfig": {"maxOutputTokens": cap, **options},
            }
        return endpoint, headers, body

    def generate(self, system: str, payload: dict, *, purpose: str, seed: int) -> Reply:
        # seed remains a logged harness seed, not a claimed reproducible provider seed.
        endpoint, headers, body = self.request(system, payload)
        start = time.monotonic()
        retries = self.spec.get("transport_retries", 2)
        for attempt in range(retries + 1):
            request = Request(
                endpoint, data=encode(body).encode(), headers=headers, method="POST"
            )
            try:
                with urlopen(
                    request, timeout=self.spec.get("timeout_s", 120)
                ) as response:
                    obj = json.load(response)
                    request_id = response.headers.get(
                        "x-request-id"
                    ) or response.headers.get("request-id")
                break
            except HTTPError as error:
                error.close()
                retryable = error.code in (429, 500, 502, 503, 504)
                if not retryable or attempt == retries:
                    raise ProviderError(
                        f"{self.provider} HTTP {error.code}; inspect endpoint/model/permissions"
                    ) from None
            except (URLError, TimeoutError, OSError):
                if attempt == retries:
                    raise ProviderError(
                        f"{self.provider} connection failed or timed out"
                    ) from None
            except (ValueError, UnicodeError):
                raise ProviderError(
                    f"{self.provider} returned a non-JSON response"
                ) from None
            time.sleep(min(2**attempt, 8))
        try:
            if self.provider == "openai":
                chunks = [
                    part["text"]
                    for item in obj.get("output", [])
                    if item.get("type") == "message"
                    for part in item.get("content", [])
                    if part.get("type") == "output_text"
                ]
                output, usage = "".join(chunks), obj.get("usage", {})
            elif self.provider == "openai_chat":
                output, usage = (
                    obj["choices"][0]["message"]["content"],
                    obj.get("usage", {}),
                )
            elif self.provider == "anthropic":
                output = "".join(
                    p["text"] for p in obj.get("content", []) if p.get("type") == "text"
                )
                usage = obj.get("usage", {})
            else:
                output = "".join(
                    p.get("text", "")
                    for p in obj.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [])
                    if not p.get("thought", False)
                )
                usage = obj.get("usageMetadata", {})
            if not isinstance(output, str):
                raise ValueError("Non-text response")
        except (KeyError, IndexError, TypeError, ValueError):
            raise ProviderError(
                f"{self.provider} response shape is unsupported"
            ) from None
        metadata = {
            "status": obj.get("status"),
            "incomplete_details": obj.get("incomplete_details"),
            "stop_reason": obj.get("stop_reason"),
        }
        if self.provider == "openai_chat":
            metadata["finish_reason"] = obj["choices"][0].get("finish_reason")
        if self.provider == "gemini":
            metadata["finish_reason"] = obj.get("candidates", [{}])[0].get(
                "finishReason"
            )
        return Reply(
            output,
            usage,
            time.monotonic() - start,
            obj.get("model") or obj.get("modelVersion") or self.spec["model"],
            attempt + 1,
            request_id,
            metadata,
        )
