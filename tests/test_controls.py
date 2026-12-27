import pytest
import server


def run(monkeypatch, mode):
    def call(model, method, domain, kwargs=None):
        if model == "account.account":
            return [{"id": 1, "code": "100"}]
        if method == "search_count":
            return 5001
        start = kwargs.get("offset", 0)
        if mode == "short" and start:
            return []
        return [dict(id=1 if mode == "repeat" else i+1, account_id=[1, "Cash"],
                     company_id=[1, "A"], debit=0.01, credit=0)
                for i in range(start, min(5001, start + kwargs["limit"]))]
    monkeypatch.setattr(server, "_call", call)
    return server.get_trial_balance("2026-01-01", "2026-01-31", 1)


def test_full_population(monkeypatch):
    assert "50.01" in run(monkeypatch, "ok").splitlines()[-1]


@pytest.mark.parametrize("mode", ["short", "repeat"])
def test_incomplete_stops(monkeypatch, mode):
    with pytest.raises(ValueError):
        run(monkeypatch, mode)
