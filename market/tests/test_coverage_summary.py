from scripts.coverage_summary import render, summarize


def sample(lines, hits, branches=0, taken=0):
    return dict(num_statements=lines, covered_lines=hits, missing_lines=lines-hits,
                num_branches=branches, covered_branches=taken)


def test_coverage_is_weighted_by_lines_and_branches():
    files = [sample(100, 90, 8, 6), sample(20, 0, 2, 0)]
    assert summarize(files) == ("75.00%", "60.00%", 30)
    assert summarize([]) == ("n/a", "n/a", 0)


def test_summary_groups_windows_and_linux_paths_and_includes_ungrouped_code():
    files = {
        r"market\access.py": {"summary": sample(20, 10)},
        "market/api/views.py": {"summary": sample(30, 30)},
        "market/other.py": {"summary": sample(50, 0)},
    }
    report = render({"files": files}, "abc123")
    assert "abc123" in report
    assert "Backend lines covered: 40.00%" in report
    assert "| Identity and access | 80.00% | n/a | 10 |" in report
    assert report.index("market/other.py") < report.index("market/access.py")
