from src.main import app, warm_data_sources


class FakeRepository:
    def __init__(self, fail=False):
        self.peeks = 0
        self.fail = fail

    def peek(self):
        self.peeks += 1
        if self.fail:
            raise RuntimeError("sheet unreachable")
        return None


def test_startup_warming_starts_every_source_without_blocking_and_survives_failures(monkeypatch):
    names = [
        "repository", "availability_repository", "consumer_voice_repository",
        "product_repository", "social_intelligence_repository", "golden_eye_repository",
    ]
    fakes = {name: FakeRepository(fail=name == "product_repository") for name in names}
    for name, fake in fakes.items():
        monkeypatch.setitem(app.state._state, name, fake)

    started = warm_data_sources()

    assert all(fake.peeks == 1 for fake in fakes.values())
    assert set(started) == set(names) - {"product_repository"}


def test_response_prewarm_retries_while_a_sheet_is_still_loading(monkeypatch):
    import src.main as main
    from src.data_sources.google_sheets import DataSourceUnavailable

    attempts = {"gtm": 0}

    def gtm():
        attempts["gtm"] += 1
        if attempts["gtm"] < 3:
            raise DataSourceUnavailable("loading")

    def broken(**_kwargs):
        raise ValueError("bad data")

    monkeypatch.setattr(main, "social_intelligence_gtm_rows", gtm)
    monkeypatch.setattr(main, "social_intelligence_gtm_detail", lambda **_kwargs: None)
    monkeypatch.setattr(main, "weekly_brief_data", broken)

    built = main.warm_responses(attempts=5, pause_seconds=0)

    assert attempts["gtm"] == 3
    assert built == ["social-gtm", "social-gtm-detail"]
