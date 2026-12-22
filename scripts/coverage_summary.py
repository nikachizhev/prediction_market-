"""Summarize coverage.py data without averaging percentages across files."""
import json
import os
from pathlib import Path


AREAS = {
    "Pricing and settlement": ("market/lmsr.py", "market/mechanisms.py",
                               "market/services.py", "market/resolution.py"),
    "Identity and access": ("market/access.py", "market/miniapp_auth.py",
                            "market/evidence.py", "market/api/"),
    "Moderation": ("market/moderation.py", "market/premoderation.py",
                   "market/moderation_bot.py", "market/publication_bot.py"),
    "Sources": ("sources/",),
}


def percentage(covered, total):
    return f"{100 * covered / total:.2f}%" if total else "n/a"


def summarize(files):
    statements = sum(item["num_statements"] for item in files)
    covered = sum(item["covered_lines"] for item in files)
    branches = sum(item["num_branches"] for item in files)
    hits = sum(item["covered_branches"] for item in files)
    return percentage(covered, statements), percentage(hits, branches), statements - covered


def render(data, revision):
    files = {name.replace(chr(92), "/"): item["summary"]
             for name, item in data["files"].items()}
    lines, branches, missing = summarize(files.values())
    rows = [
        f"# Backend coverage for {revision}",
        "",
        f"Backend lines covered: {lines}",
        "",
        "| Area | Lines | Branches | Missing lines |",
        "| --- | ---: | ---: | ---: |",
        f"| All code | {lines} | {branches} | {missing} |",
    ]
    for area, prefixes in AREAS.items():
        selected = [stats for path, stats in files.items() if path.startswith(prefixes)]
        lines, branches, missing = summarize(selected)
        rows.append(f"| {area} | {lines} | {branches} | {missing} |")
    rows.extend(["", "## Files with the most uncovered lines", ""])
    gaps = sorted(((-stats["missing_lines"], path) for path, stats in files.items()
                   if stats["missing_lines"]))
    for negative_count, path in gaps[:10]:
        rows.append(f"- {path} ({-negative_count} lines)")
    return "\n".join(rows) + "\n"


if __name__ == "__main__":
    root = Path("reports/backend")
    data = json.loads((root / "coverage.json").read_text(encoding="utf-8"))
    report = render(data, os.environ.get("CI_COMMIT_SHA", "local run"))
    (root / "summary.md").write_text(report, encoding="utf-8")
    print(report)
