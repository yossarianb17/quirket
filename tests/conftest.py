import pytest

from quirket.io import ngspice


def pytest_collection_modifyitems(config, items):
    if ngspice.available():
        return
    skip = pytest.mark.skip(reason="ngspice (InSpice + libngspice) not installed")
    for item in items:
        if "reference" in item.keywords:
            item.add_marker(skip)
