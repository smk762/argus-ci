import importlib

import insightface_client  # a different package; the name only starts the same

EXTRA = "insightface"  # a string, not an import


def server():
    from insightface.app import FaceAnalysis  # nosemgrep: insightface-import the faces server itself
    return FaceAnalysis, importlib.import_module("json"), insightface_client
