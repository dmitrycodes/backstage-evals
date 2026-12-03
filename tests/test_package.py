import importlib


def test_package_can_be_imported():
    package = importlib.import_module("backstage_evals")
    assert package.__doc__
