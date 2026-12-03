import pytest

from quirket.io import ngspice


@pytest.fixture(autouse=True)
def own_quirket_home(tmp_path_factory, monkeypatch):
    """Each test has its own Quirket folder (trusted folders, server key) and leaves the gate
    on project Python off, as in plain library use."""
    from quirket import trust

    monkeypatch.setenv("QUIRKET_HOME", str(tmp_path_factory.mktemp("quirket_home")))
    yield
    trust.guard(False)


def pytest_collection_modifyitems(config, items):
    if ngspice.available():
        return
    skip = pytest.mark.skip(reason="ngspice (InSpice + libngspice) not installed")
    for item in items:
        if "reference" in item.keywords:
            item.add_marker(skip)
