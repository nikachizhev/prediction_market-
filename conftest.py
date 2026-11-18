import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "forecast_bonus: keep the forecast bonus of the first purchase of the day on (spec E12.1, T56)")


@pytest.fixture(autouse=True)
def _no_forecast_bonus_unless_marked(request, monkeypatch):
    """Money tests written before T56 check trade arithmetic to the cent; the forecast bonus is a separate
    ledger line, so it is off for them. Tests of the bonus turn it on with @pytest.mark.forecast_bonus."""
    if request.node.get_closest_marker("forecast_bonus") is None:
        from market import services
        monkeypatch.setattr(services, "_grant_forecast_bonus", lambda trader, trade: None)
