from __future__ import annotations

from cotutorial.uribus_compat import (
    SHARED_BUILDER,
    SHARED_COMPONENTS,
    build_cotutorial_record,
    clean_segment,
    format_us,
    normalize_ref,
    now_us,
    parse_uri_parts,
    time_path,
)


def test_shared_components_are_required():
    assert SHARED_COMPONENTS is True
    assert SHARED_BUILDER is True


def test_time_and_uri_helpers():
    assert format_us(0) == "1970-01-01T00:00:00Z"
    assert time_path(1_700_000_000_123_456) == "t/2023/11/14/22/13/20.123456"
    assert abs(now_us() - int(__import__("time").time() * 1_000_000)) < 5_000_000
    parsed = parse_uri_parts("proc://Example/Step One/Run?x=1")
    assert parsed["op_path"] == "op/proc/example/step-one/run"
    assert parsed["params"] == {"x": "1"}
    assert clean_segment(" A/B C ") == "a-b-c"


def test_normalize_ref_matches_builder_shape():
    assert normalize_ref("urn:test:x", planned=True) == {
        "urn": "urn:test:x",
        "role": "primary",
        "digest": None,
        "sensitivity": "internal",
        "planned": True,
    }


def test_cotutorial_builder_emits_v2_through_shared_builder():
    options = dict(
        kind="log",
        uri="proc://svc/process/action",
        status="succeeded",
        summary="sensitive value",
        source="cotutorial",
        inputs=["urn:test:in"],
        outputs=[{"urn": "urn:test:out", "role": "primary"}],
        run_id="run-1",
        causation_id="evt-root",
        metadata={"step_id": "s1", "note": "sensitive value"},
        actor="cotutorial",
        at_us=1_700_000_000_000_000,
        redact=lambda value: value.replace("sensitive value", "[redacted]"),
    )
    first = build_cotutorial_record(**options)
    second = build_cotutorial_record(**options)
    assert first["schema"] == "uritime.urtlog.record/v2"
    assert first["event_id"] == second["event_id"]
    assert first["inputs"][0]["urn"] == "urn:test:in"
    assert first["outputs"][0]["urn"] == "urn:test:out"
    assert first["summary"] == "[redacted]"
    assert first["metadata"]["note"] == "[redacted]"
