from catalog_stub.live_defaults import NESTED_REFERENCES, OFFERING_DEFAULTS, empty_like


def test_empty_like_maps_types_to_empty_values() -> None:
    sample = {"a": "x", "b": [1], "c": {"d": True, "e": 2.5}, "f": None}
    assert empty_like(sample) == {"a": "", "b": [], "c": {"d": False, "e": 0}, "f": None}


def test_offering_defaults_exclude_references_and_set_constants() -> None:
    assert not (set(OFFERING_DEFAULTS) & NESTED_REFERENCES)
    assert OFFERING_DEFAULTS["status"] == "published"
    assert OFFERING_DEFAULTS["pricing"] == 0
