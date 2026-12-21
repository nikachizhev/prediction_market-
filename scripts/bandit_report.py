"""Run Bandit without publishing source excerpts or absolute checkout paths."""
import json
from pathlib import Path
import subprocess
import sys


def summarize(payload):
    findings = []
    for item in payload["results"]:
        findings.append({
            "file": Path(item["filename"]).resolve().relative_to(Path.cwd()).as_posix(),
            "line": item["line_number"],
            "rule": item["test_id"],
            "severity": item["issue_severity"],
            "confidence": item["issue_confidence"],
        })
    return {"findings": findings, "skipped_files": len(payload["errors"])}


def main():
    result = subprocess.run([
        sys.executable, "-m", "bandit", "-q", "-r", "market", "sources", "config", "abmock",
        "-x", "*/tests/*,*/migrations/*", "-ll", "-f", "json",
    ], stdout=subprocess.PIPE, check=False)
    if result.returncode not in (0, 1):
        return result.returncode
    summary = summarize(json.loads(result.stdout))
    report = Path("reports/security/bandit.json")
    report.parent.mkdir(parents=True, exist_ok=True)
    report.write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"Bandit findings: {len(summary['findings'])}, skipped files: {summary['skipped_files']}")
    if summary["skipped_files"]:
        return 2
    return 1 if summary["findings"] else result.returncode


if __name__ == "__main__":
    raise SystemExit(main())
