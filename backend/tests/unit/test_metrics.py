import pytest

from frontierlm.modules.evaluation.metrics import ScoredItem, compute_metrics, wilson_interval


def test_wilson_interval_bounds() -> None:
    lo, hi = wilson_interval(50, 100)
    assert lo == pytest.approx(0.4038, abs=1e-3)
    assert hi == pytest.approx(0.5962, abs=1e-3)
    assert wilson_interval(0, 0) == (0.0, 0.0)


def test_compute_metrics_accuracy_coverage_and_groups() -> None:
    items = [
        ScoredItem("anatomy", "Other", answered=True, valid=True, correct=True),
        ScoredItem("anatomy", "Other", answered=True, valid=False, correct=False),
        ScoredItem("algebra", "STEM", answered=True, valid=True, correct=True),
        ScoredItem("algebra", "STEM", answered=False, valid=False, correct=False),
    ]
    m = compute_metrics(items)
    assert m["accuracy"] == pytest.approx(2 / 3)
    assert m["coverage"] == pytest.approx(3 / 4)
    assert m["inference_failed"] == 1
    assert m["invalid"] == 1
    assert m["by_subset"]["anatomy"]["accuracy"] == 0.5
    assert m["by_subset"]["algebra"]["accuracy"] == 1.0
    assert m["macro_accuracy"] == pytest.approx(0.75)
    assert set(m["by_category"]) == {"Other", "STEM"}
