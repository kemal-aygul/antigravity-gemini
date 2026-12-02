#!/usr/bin/env python3
"""Stand-in CLI for Google Antigravity (agy) used in CI end-to-end tests."""

from __future__ import annotations

import json
import sys

FAKE_MODELS = (
    "gemini-4-hydrogen-low\tGemini 4 Hydrogen (Low)",
    "gemini-4-neon-high\tGemini 4 Neon (High)",
)

FAKE_USAGE_ROWS = (
    "Gemini Models\tWeekly Limit Remaining\t90%\t2026-12-08T00:00:00Z",
    "Gemini Models\tFive Hour Limit Remaining\t95%\t2026-12-02T17:00:00Z",
    "Claude and GPT models\tWeekly Limit Remaining\t80%\t2026-12-08T00:00:00Z",
    "Claude and GPT models\tFive Hour Limit Remaining\t85%\t2026-12-02T17:00:00Z",
)


def main(argv: list[str]) -> int:
    """Handle fake agy CLI invocations and return a process exit code."""
    if not argv:
        return 2

    if argv == ["models"]:
        for line in FAKE_MODELS:
            print(line)
        return 0

    if argv == ["agents"]:
        print("No custom agents.")
        return 0

    if argv == ["--version"]:
        print("agy fake 0.0.0")
        return 0

    if argv[0] == "-p" and len(argv) >= 2:
        prompt = argv[1]
        if prompt == "/usage":
            for row in FAKE_USAGE_ROWS:
                print(row)
            return 0

        if "--output-format" in argv:
            fmt_idx = argv.index("--output-format")
            if fmt_idx + 1 < len(argv) and argv[fmt_idx + 1] == "json":
                if "FAIL_AUTH" in prompt:
                    print("Error: not signed in", file=sys.stderr)
                    return 1
                response = f"FAKE_OK {prompt}"
                if "LEAK" in prompt:
                    response = f"{response} Bearer abcdefghijklmnop {'AIza' + 'A' * 35}"
                payload = {
                    "conversation_id": "fake-1",
                    "status": "SUCCESS",
                    "response": response,
                    "duration_seconds": 0.01,
                }
                print(json.dumps(payload))
                return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
