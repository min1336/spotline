"""The pre-flight is a test, not a script: the whole chain runs in CI."""

from tools.preflight import run_preflight


def test_preflight_passes_end_to_end(monkeypatch):
    monkeypatch.setenv("LLM_PROVIDER", "none")
    report = run_preflight(verbose=False, budget_ms=3000)
    failed = [c for c in report["checks"] if not c["ok"]]
    assert report["ok"], failed
    assert len(report["calls"]) == 3
    for call in report["calls"]:
        assert call["hold_codes"], call["name"]
        assert not call["violations"]
