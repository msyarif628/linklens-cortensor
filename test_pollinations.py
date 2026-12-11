"""Smoke test: OpenMinion Agent with Pollinations backend (keyless).

Verifies the SDK can reach the model and perform a tool call.
Uses the project-local config at ./.openminion/agents.json.
"""
from __future__ import annotations

import os
import sys

# Placeholder key: Pollinations is keyless and ignores Authorization.
# This is NOT a real secret, just a non-empty value to satisfy the SDK.
os.environ.setdefault("OPENAI_COMPATIBLE_API_KEY", "pollinations-no-key")

from openminion import Agent, ProviderError, tool


@tool(min_scope="READ_ONLY", idempotent=True)
def multiply(a: float, b: float) -> str:
    """Multiply two numbers and return the result."""
    return f"{a} * {b} = {a * b}"


def main() -> int:
    try:
        with Agent(
            instructions="Use the multiply tool to answer, then reply in one short sentence.",
            tools=[multiply],
            forced_tools=["multiply"],
            session_id="pollinations-smoke-test",
            config_path="./.openminion/agents.json",
        ) as agent:
            result = agent.run("What is 12 times 7?")
    except ProviderError as exc:
        print(f"provider failed: {exc.code}: {exc.message}")
        return 1
    print("RESULT:", result.text)
    print("session:", result.session_id)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
