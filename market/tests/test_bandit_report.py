import json
from pathlib import Path

from scripts.bandit_report import summarize


def test_report_omits_code_and_issue_text():
    finding = {
        "filename": str(Path.cwd() / "market" / "example.py"),
        "test_id": "B000",
        "line_number": 12,
        "issue_severity": "MEDIUM",
        "issue_confidence": "HIGH",
        "code": "sensitive source",
        "issue_text": "sensitive context",
    }
    report = summarize({"results": [finding], "errors": [{"reason": "sensitive"}]})
    assert "sensitive" not in json.dumps(report)
    assert report["skipped_files"] == 1
    assert report["findings"] == [{
        "file": "market/example.py", "rule": "B000", "line": 12,
        "confidence": "HIGH", "severity": "MEDIUM",
    }]


def test_clean_report():
    assert summarize({"results": [], "errors": []}) == {"findings": [], "skipped_files": 0}
