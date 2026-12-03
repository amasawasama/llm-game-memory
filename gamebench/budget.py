"""Conservative local spend guards, not a replacement for provider account limits."""

from .common import encode
from .stats import normalized_usage


def reservation(spec, system, payload):
    input_bound = len(encode([system, payload]).encode()) + 1024
    output_bound = spec.get("max_output_tokens", 8192)
    attempts = spec.get("transport_retries", 2) + 1
    pricing = spec.get("pricing", {})
    usd = (
        input_bound * pricing.get("input_per_million", 0)
        + output_bound * pricing.get("output_per_million", 0)
    ) / 1e6
    return {
        "reserved_tokens": (input_bound + output_bound) * attempts,
        "reserved_usd": usd * attempts,
    }


def settled(reply, spec, reserved):
    usage = normalized_usage(reply.get("usage", {}))
    # Failed attempts may still incur charges. Keep the whole reservation if
    # billing is uncertain, rather than pretending failed requests were free.
    if not usage["total_tokens"] or reply.get("attempts", 1) > 1:
        return reserved["reserved_tokens"], reserved["reserved_usd"]
    pricing = spec.get("pricing", {})
    uncached = max(0, usage["input_tokens"] - usage["cached_input_tokens"])
    cost = (
        uncached * pricing.get("input_per_million", 0)
        + usage["cached_input_tokens"]
        * pricing.get("cached_input_per_million", pricing.get("input_per_million", 0))
        + usage["output_tokens"] * pricing.get("output_per_million", 0)
    ) / 1e6
    return usage["total_tokens"], cost
