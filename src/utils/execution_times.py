import os
import json
import statistics
from datetime import datetime


def summarize_runs(runs_times: list[dict]) -> dict:
    components = []
    for t in runs_times:
        for k in t:
            if k not in components:
                components.append(k)

    summary = {}
    for component in components:
        values = [t[component] for t in runs_times if component in t]
        summary[component] = {
            "runs": [round(v, 4) for v in values],
            "mean": round(statistics.mean(values), 4),
            "std": round(statistics.stdev(values), 4) if len(values) > 1 else 0.0,
            "min": round(min(values), 4),
            "max": round(max(values), 4),
        }
    return summary


def write_execution_times(output_path: str, pipeline_components: str, runs: int, execution_times: dict) -> None:
    times_dir = os.path.join(output_path, "05-execution-times")
    os.makedirs(times_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    times_file = os.path.join(times_dir, f"execution_times_{pipeline_components}_{runs}runs_{timestamp}.json")

    report = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "components": pipeline_components,
        "runs": runs,
        "unit": "seconds",
        "files": execution_times,
        "total_mean": round(sum(t["total"]["mean"] for t in execution_times.values() if "total" in t), 4),
    }

    with open(times_file, "w", encoding="utf-8") as f:
        json.dump(report, f, indent=4, ensure_ascii=False)

    print("[INFO] Execution times written to '" + times_file + "'")
