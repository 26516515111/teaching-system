"""Normalize externally produced AgentBench/HASEB evaluation results.

This adapter intentionally never invents scores. Platform execution is external;
the script accepts JSON or JSONL exports and produces a common report.
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable


def _records(path: Path) -> Iterable[dict[str, Any]]:
    text = path.read_text(encoding="utf-8")
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        value = [json.loads(line) for line in text.splitlines() if line.strip()]
    if isinstance(value, dict):
        value = value.get("results", value.get("records", [value]))
    if not isinstance(value, list):
        raise ValueError(f"{path}: expected an object, list, or JSONL records")
    for item in value:
        if not isinstance(item, dict):
            raise ValueError(f"{path}: every result must be an object")
        yield item


def _number(item: dict[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = item.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value):
            return float(value)
    return None


def _success(item: dict[str, Any]) -> bool:
    value = item.get("success", item.get("passed", item.get("done")))
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value > 0
    return str(value).lower() in {"ok", "pass", "passed", "success", "true"}


def normalize(benchmark: str, records: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    normalized = []
    for index, item in enumerate(records):
        task_id = item.get("task_id", item.get("id", f"record-{index + 1}"))
        capability = item.get("capability", item.get("category", "unclassified"))
        normalized.append({
            "benchmark": benchmark,
            "task_id": str(task_id),
            "capability": str(capability),
            "success": _success(item),
            "score": _number(item, "score", "reward"),
            "latency_ms": _number(item, "latency_ms", "latency", "duration_ms"),
        })
    return normalized


def summarize(records: list[dict[str, Any]]) -> dict[str, Any]:
    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for record in records:
        groups[(record["benchmark"], record["capability"])].append(record)
    by_capability = []
    for (benchmark, capability), items in sorted(groups.items()):
        scores = [item["score"] for item in items if item["score"] is not None]
        latencies = [item["latency_ms"] for item in items if item["latency_ms"] is not None]
        by_capability.append({
            "benchmark": benchmark,
            "capability": capability,
            "cases": len(items),
            "success_rate": sum(item["success"] for item in items) / len(items),
            "mean_score": statistics.mean(scores) if scores else None,
            "p95_latency_ms": sorted(latencies)[min(len(latencies) - 1, round(.95 * (len(latencies) - 1)))] if latencies else None,
        })
    return {"total_cases": len(records), "groups": by_capability, "records": records}


def main() -> int:
    parser = argparse.ArgumentParser(description="Normalize AgentBench/HASEB exports")
    parser.add_argument("--agentbench-results", type=Path)
    parser.add_argument("--haseb-results", type=Path)
    parser.add_argument("--output", type=Path, default=Path("Evaluation/results/standard-benchmarks.json"))
    args = parser.parse_args()
    inputs = [("agentbench", args.agentbench_results), ("haseb", args.haseb_results)]
    selected = [(name, path) for name, path in inputs if path is not None]
    if not selected:
        parser.error("provide --agentbench-results and/or --haseb-results; no platform score is fabricated")
    records: list[dict[str, Any]] = []
    for name, path in selected:
        if not path.exists():
            parser.error(f"result file does not exist: {path}")
        records.extend(normalize(name, _records(path)))
    report = summarize(records)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"total_cases": report["total_cases"], "groups": report["groups"]}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
