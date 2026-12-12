import copy
import json
from pathlib import Path

from tools.validate_subtitle_research_records import (
    DEFAULT_SCHEMA,
    validate_directory,
    validate_record,
)


SCHEMA = json.loads(DEFAULT_SCHEMA.read_text(encoding="utf-8"))
TEMPLATE = Path("docs/subtitle-intelligence/research/templates/research-record.template.json")


def valid_record():
    return json.loads(TEMPLATE.read_text(encoding="utf-8"))


def test_research_record_template_obeys_public_schema():
    assert validate_record(valid_record(), SCHEMA) == []


def test_research_record_rejects_sensitive_flags_and_unknown_raw_cue_fields():
    record = valid_record()
    record["privacy"]["contains_subtitle_text"] = True
    record["finding"]["full_cue"] = "a private subtitle line"
    errors = validate_record(record, SCHEMA)
    assert any("contains_subtitle_text" in error for error in errors)
    assert any("full_cue" in error for error in errors)


def test_research_record_requires_negative_and_malformed_counterexamples():
    record = valid_record()
    record["validation"]["negative_case_ids"] = []
    record["validation"]["malformed_case_ids"] = []
    errors = validate_record(record, SCHEMA)
    assert any("negative_case_ids" in error for error in errors)
    assert any("malformed_case_ids" in error for error in errors)


def test_directory_validation_rejects_duplicate_record_ids(tmp_path):
    first = valid_record()
    second = copy.deepcopy(first)
    second["github_issue"]["number"] = 124
    second["github_issue"]["url"] = "https://github.com/BlackDamage-Plugin/nexus-panel/issues/124"
    destination = tmp_path / "records"
    destination.mkdir()
    (destination / "one.json").write_text(json.dumps(first), encoding="utf-8")
    (destination / "two.json").write_text(json.dumps(second), encoding="utf-8")

    count, errors = validate_directory(destination, DEFAULT_SCHEMA)
    assert count == 2
    assert any("duplicate ID" in error for error in errors)


def test_empty_public_records_directory_is_valid(tmp_path):
    count, errors = validate_directory(tmp_path, DEFAULT_SCHEMA)
    assert count == 0
    assert errors == []
