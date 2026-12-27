import importlib

import insightface
import insightface.utils
from insightface import model_zoo


def lazy():
    from insightface.app import FaceAnalysis
    return FaceAnalysis, importlib.import_module("insightface.app"), __import__("insightface"), insightface, model_zoo
