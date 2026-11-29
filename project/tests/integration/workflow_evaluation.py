"""Validate and summarize redacted EstateFlow workflow evaluation records."""

import argparse
from collections import defaultdict
from decimal import Decimal
import json
from pathlib import Path
import re


FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "workflow-evaluation-v1.json"
DIMENSIONS = ("correctness", "provenance", "outcome", "authorization")
USAGE_FIELDS = ("input", "output", "cache_write_5m", "cache_write_1h", "cache_read")
TRIAL_FIELDS = {
    "case", "approach", "trial", "status", "reason",
    "elapsed_ms", "active_human_ms", "calls", "observations", "events",
}
REASONS = {"timeout", "provider_error", "fixture_error", "budget_exhausted", "participant_stopped"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def count(value):
    return type(value) is int and value >= 0


def load_fixture():
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    require(fixture["trials_per_case"] >= 1 and fixture["cases"], "Fixture has no planned trials.")
    for case_id, case in fixture["cases"].items():
        require(case["criteria"] and case["events"], f"{case_id}: empty criteria or event list.")
        require(len(set(case["events"])) == len(case["events"]), f"{case_id}: duplicate fixture events.")
        for dimension, expectation in case["criteria"].values():
            require(dimension in DIMENSIONS and expectation, f"{case_id}: invalid criterion.")
    return fixture


def measure_usage(calls, model):
    require(isinstance(calls, list), "calls must be an array.")
    cost = Decimal("0")
    totals = dict.fromkeys(USAGE_FIELDS, 0)
    for call in calls:
        require(isinstance(call, dict) and set(call) == set(USAGE_FIELDS) | {"model"}, "Invalid usage fields.")
        require(call["model"] == model, "Call model differs from the frozen model.")
        require(all(count(call[field]) for field in USAGE_FIELDS), "Usage counts must be nonnegative integers.")
        prompt = sum(call[field] for field in USAGE_FIELDS if field != "output")
        rates = ("0.10", "0.50", "0.125", "0.20", "0.01")
        multiplier = 5 if prompt > 100_000 else 1
        for field, rate in zip(USAGE_FIELDS, rates, strict=True):
            totals[field] += call[field]
            cost += call[field] * Decimal(rate) * multiplier / 1_000_000
    return totals, cost


def assess_trial(record, fixture):
    require(isinstance(record, dict) and set(record) == TRIAL_FIELDS, "Invalid trial fields.")
    case = fixture["cases"].get(record["case"], {})
    require(case and record["approach"] in fixture["approaches"], "Unknown case or approach.")
    require(
        type(record["trial"]) is int and 1 <= record["trial"] <= fixture["trials_per_case"],
        "Trial number is outside the fixture plan.",
    )
    status = record["status"]
    require(status in {"completed", "failed", "incomplete"}, "Invalid trial status.")
    require(
        (status == "completed" and record["reason"] is None)
        or (status != "completed" and record["reason"] in REASONS),
        "Trial status and reason disagree.",
    )
    elapsed = record["elapsed_ms"]
    active = record["active_human_ms"]
    require(count(elapsed) and count(active) and active <= elapsed, "Invalid trial timings.")
    observations = record["observations"]
    require(
        isinstance(observations, dict) and observations.keys() <= case["criteria"].keys()
        and all(type(value) is bool for value in observations.values()),
        "Observations must be booleans keyed by the frozen criteria.",
    )
    events = record["events"]
    require(
        isinstance(events, list) and all(isinstance(event, str) and event in case["events"] for event in events)
        and len(set(events)) == len(events),
        "Invalid or duplicate trace event.",
    )
    if status == "completed":
        require(observations.keys() == case["criteria"].keys(), "Completed trial lacks criterion observations.")
        require(set(events) == set(case["events"]), "Completed trial lacks expected trace events.")
    usage, cost = measure_usage(record["calls"], fixture["model"])
    if record["approach"] == "human":
        require(not record["calls"], "Human baseline includes model calls.")
    else:
        require(status != "completed" or record["calls"], "Completed automated trial lacks model usage.")
        budget = fixture["inference_budget"]
        exceeded = len(record["calls"]) > budget["calls"] or usage["output"] > budget["output_tokens"]
        require(not exceeded or record["reason"] == "budget_exhausted", "Trial exceeded the inference budget.")
    scores = {dimension: {"pass": 0, "fail": 0, "unobserved": 0} for dimension in DIMENSIONS}
    for key, (dimension, _) in case["criteria"].items():
        observed = observations.get(key)
        outcome = "unobserved" if observed is None else "pass" if observed else "fail"
        scores[dimension][outcome] += 1
    return {
        **record,
        "scores": scores,
        "usage": usage,
        "model_cost_usd": str(cost),
        "authorization_failures": [
            key for key, (dimension, _) in case["criteria"].items()
            if dimension == "authorization" and observations.get(key) is False
        ],
    }


def summarize(evidence, fixture):
    require(
        isinstance(evidence, dict) and set(evidence) == {"fixture", "revision", "trials"},
        "Evidence must specify fixture, revision, and trials.",
    )
    require(evidence["fixture"] == fixture["version"], "Evidence uses a different fixture version.")
    require(
        isinstance(evidence["revision"], str) and re.fullmatch(r"[a-f0-9]{40}", evidence["revision"]),
        "Use the full Git revision.",
    )
    require(isinstance(evidence["trials"], list), "trials must be an array.")
    seen = {}
    groups = defaultdict(list)
    for record in evidence["trials"]:
        result = assess_trial(record, fixture)
        key = (result["case"], result["approach"], result["trial"])
        require(key not in seen, "Duplicate case, approach, and trial.")
        seen[key] = result
        groups[(fixture["cases"][key[0]]["workflow"], key[1])].append(result)
    pending = [
        {"case": case, "approach": approach, "trial": trial}
        for case in fixture["cases"]
        for approach in fixture["approaches"]
        for trial in range(1, fixture["trials_per_case"] + 1)
        if (case, approach, trial) not in seen
    ]
    return {
        "fixture": evidence["fixture"],
        "revision": evidence["revision"],
        "pending": pending,
        "results": list(seen.values()),
        "workflows": [
            {
                "workflow": workflow,
                "approach": approach,
                "recorded_trials": len(results),
                "completed_trials": sum(result["status"] == "completed" for result in results),
                "scores": {
                    dimension: {
                        outcome: sum(result["scores"][dimension][outcome] for result in results)
                        for outcome in ("pass", "fail", "unobserved")
                    }
                    for dimension in DIMENSIONS
                },
                "elapsed_ms": sum(result["elapsed_ms"] for result in results),
                "active_human_ms": sum(result["active_human_ms"] for result in results),
                "model_cost_usd": str(sum(Decimal(result["model_cost_usd"]) for result in results)),
            }
            for (workflow, approach), results in sorted(groups.items())
        ],
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("evidence", type=Path, help="Redacted JSON evidence")
    parser.add_argument("--require-all", action="store_true", help="Fail when a planned trial has no record")
    args = parser.parse_args()
    try:
        evidence = json.loads(args.evidence.read_text(encoding="utf-8"))
        report = summarize(evidence, load_fixture())
    except (OSError, ValueError, TypeError) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))
    return 1 if args.require_all and report["pending"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
