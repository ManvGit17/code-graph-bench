"""Their spelling of names (calibration, plan section 9)."""
import calibrate


def test_endpoint_drops_the_kind_and_repeat_numbers():
    assert calibrate.endpoint("p.py::method:C.m#2") == "p.py::C.m"
    assert calibrate.endpoint("p.py") == "p.py"


def test_their_spelling_drops_functions_only_inside_a_class(monkeypatch):
    symbols = [{"id": "a.py::C", "kind": "class"}, {"id": "a.py::C.m", "kind": "method"},
               {"id": "a.py::C.m.inner", "kind": "function"}, {"id": "a.py::f", "kind": "function"},
               {"id": "a.py::f.g", "kind": "function"}]
    monkeypatch.setattr(calibrate.truth, "read_jsonl", lambda path: symbols)
    spell = calibrate.their_spelling()
    assert spell("a.py::C.m.inner") == "a.py::C.inner"
    assert spell("a.py::f.g") == "a.py::f.g"
    assert spell("a.py::C.m") == "a.py::C.m"
