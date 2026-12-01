"""Canonical, exact model export for inspection and translation regression pins."""
from dataclasses import fields, is_dataclass
from fractions import Fraction
from hashlib import sha256
import json

from planner_compiler import CompiledModel


MODEL_EXPORT_VERSION = 'compiled-grocery-model-v1'


def _value(value):
    if isinstance(value, Fraction):
        return {'numerator': value.numerator, 'denominator': value.denominator}
    if is_dataclass(value):
        return {field.name: _value(getattr(value, field.name)) for field in fields(value)}
    if isinstance(value, tuple):
        return [_value(item) for item in value]
    if value is None or type(value) in (str, int, bool):
        return value
    raise ValueError('Unsupported model export value.')


def canonical_model_json(model):
    """Export all model fields; no float conversions, clocks or runtime metadata."""
    if not isinstance(model, CompiledModel):
        raise ValueError('A compiled integer model is required.')
    return json.dumps({'schema': MODEL_EXPORT_VERSION, 'model': _value(model)},
        sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False)


def model_fingerprint(model):
    """Hash the exact model representation separately from its input fingerprint."""
    return sha256(canonical_model_json(model).encode('utf-8')).hexdigest()
