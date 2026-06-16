"""
Validate that example annotations conform to the project JSON schema.
"""
from __future__ import annotations

import json
from pathlib import Path

import jsonschema
import pytest

SCHEMA_PATH = Path(__file__).resolve().parent.parent / "schemas" / "annotation.schema.json"
EXAMPLE_PATH = Path(__file__).resolve().parent.parent / "data" / "annotations" / "example.jsonl"


@pytest.fixture
def schema():
    with SCHEMA_PATH.open("r", encoding="utf-8") as f:
        return json.load(f)


@pytest.fixture
def example_records():
    records = []
    with EXAMPLE_PATH.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if line:
                records.append(json.loads(line))
    return records


def test_example_records_are_valid(schema, example_records):
    for rec in example_records:
        jsonschema.validate(instance=rec, schema=schema)


def test_invalid_event_type_is_rejected(schema, example_records):
    rec = dict(example_records[0])
    rec["events"].append(
        {
            "audio_id": rec["audio_id"],
            "event_id": "evt_bad",
            "speaker": rec["speaker"],
            "type": "NotARealEvent",
            "start": 1.0,
            "end": 2.0,
            "confidence": 0.9,
        }
    )
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=rec, schema=schema)


def test_missing_required_field_is_rejected(schema, example_records):
    rec = dict(example_records[0])
    del rec["speaker"]
    with pytest.raises(jsonschema.ValidationError):
        jsonschema.validate(instance=rec, schema=schema)
