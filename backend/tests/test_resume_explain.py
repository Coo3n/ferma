from farm.explain import explain

def test_guarded_failure_uses_explicit_provenance():
    raw = "AdbError: internal transport details"
    result = explain(raw, kind="resume_guarded")
    assert result["kind"] == "resume_guarded"
    assert raw not in result["title"]
    assert "повтор заблокирован" in result["hint"]
    # Arbitrary exception text must not grant continuation semantics.
    assert explain("resume_guarded: " + raw)["kind"] == "other"
