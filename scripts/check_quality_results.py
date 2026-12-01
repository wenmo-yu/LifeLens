"""Reject incomplete or unsuccessful required checks."""

import json
import sys

REQUIRED = (
    "backend-quality",
    "frontend-quality",
    "agent-runtime-m0",
    "daemon-windows",
    "agent-runtime-windows",
    "e2e",
    "docker-smoke",
)


def main() -> int:
    try:
        results = json.load(sys.stdin)
        if not isinstance(results, dict) or any(
            not isinstance(job, dict) for job in results.values()
        ):
            raise ValueError("expected a JSON object of job results")
    except ValueError as error:
        print(f"Invalid quality results: {error}", file=sys.stderr)
        return 1

    failures = {
        job: results.get(job, {}).get("result", "missing")
        for job in REQUIRED
        if results.get(job, {}).get("result") != "success"
    }
    for job, result in failures.items():
        print(f"{job}: {result}", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
