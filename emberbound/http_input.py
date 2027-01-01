"""Input bounds and JSON parsing used by Emberbound's HTTP transports."""

import json
from math import isfinite


BODY_LIMITS = {
    "/api/preview": 32 * 1024,
    "/api/classify": 512 * 1024,
    "/api/commitment-preview": 8 * 1024,
    "/api/command": 512 * 1024,
    "/api/import": 4 * 1024 * 1024,
    "/api/restore": 64 * 1024 * 1024,
}


def _strict_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("JSON object contains duplicate keys.")
        obj[key] = value
    return obj


def _reject_constant(value):
    raise ValueError("JSON numbers must be finite.")


def _finite_float(value):
    parsed = float(value)
    if not isfinite(parsed):
        _reject_constant(value)
    return parsed


def parse_json(data):
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return json.loads(data, object_pairs_hook=_strict_object, parse_constant=_reject_constant,
                      parse_float=_finite_float)
