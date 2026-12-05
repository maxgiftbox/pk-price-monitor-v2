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
        "product_repository", "social_intelligence_repository",
    ]
    fakes = {name: FakeRepository(fail=name == "product_repository") for name in names}
    for name, fake in fakes.items():
        monkeypatch.setattr(app.state, name, fake, raising=False)

    started = warm_data_sources()

    assert all(fake.peeks == 1 for fake in fakes.values())
    assert set(started) == set(names) - {"product_repository"}
