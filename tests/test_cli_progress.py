from io import StringIO

from prototype.cli import _CliProgressReporter


def test_cli_progress_labels_percentage_as_time_budget_not_completion():
    output = StringIO()
    progress = _CliProgressReporter(300, stream=output)

    progress.start("weekly offering coverage", 5)
    progress.update(1, 5, "weekly offering coverage", "optimizing")
    progress.finish("OPTIMAL", True)

    rendered = output.getvalue()
    assert "Solving [1/5] weekly offering coverage" in rendered
    assert "time budget used 0%" in rendered
    assert "Solve finished: OPTIMAL" in rendered

