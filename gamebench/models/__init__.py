from .local import LocalModel
from .http import APIModel


def make_model(spec: dict):
    return LocalModel(spec) if spec["provider"] == "local" else APIModel(spec)
