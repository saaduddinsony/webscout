from webscout.diff import diff, snapshot, summarize


def test_keyed_diff_added_removed_changed():
    old = snapshot({"items": [{"url": "a", "price": 1}, {"url": "b", "price": 2}, {"url": "c", "price": 3}]})
    new = snapshot({"items": [{"url": "a", "price": 1}, {"url": "b", "price": 5}, {"url": "d", "price": 4}]})
    d = diff(old, new, ["url"])
    ch = d["datasets"]["items"]
    assert ch["added"] == [{"url": "d", "price": 4}]
    assert ch["removed"] == [{"url": "c", "price": 3}]
    assert ch["changed"][0]["key"] == ["b"] and ch["changed"][0]["fields"] == ["price"]
    assert ch["changed"][0]["before"] == {"price": 2} and ch["changed"][0]["after"] == {"price": 5}
    assert ch["changed"][0]["row"]["price"] == 5  # the full new row, so UIs can label the change
    assert d["counts"] == {"added": 1, "removed": 1, "changed": 1}
    assert summarize(d) == "items: +1 added, -1 removed, 1 changed"


def test_unkeyed_diff_treats_edit_as_add_and_remove():
    d = diff(snapshot({"items": [{"n": 1}]}), snapshot({"items": [{"n": 2}]}))
    assert d["counts"] == {"added": 1, "removed": 1, "changed": 0}


def test_object_dataset_ignore_fields_and_no_change():
    old = snapshot({"page": {"title": "A", "ts": 1}, "_screenshots": ["x"]}, ignore_fields=["ts"])
    new = snapshot({"page": {"title": "B", "ts": 2}}, ignore_fields=["ts"])
    assert "_screenshots" not in old
    d = diff(old, new)
    assert d["datasets"]["page"]["changed"][0]["after"] == {"title": "B"}
    assert diff(new, new)["has_changes"] is False
    assert summarize(diff(new, new)) == "no changes"


def test_dataset_filter():
    snap = snapshot({"a": [{"x": 1}], "b": [{"y": 1}]}, datasets=["b"])
    assert list(snap) == ["b"]
