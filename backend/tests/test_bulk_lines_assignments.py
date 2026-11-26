"""Explicit serial→row survives offline filtering; legacy clients stay valid."""
from types import SimpleNamespace

import pytest

from farm.api import bulk


@pytest.fixture
def phones(monkeypatch):
    devices = {s: SimpleNamespace(online=True, busy_job=None, busy_action=False) for s in ["A", "B"]}
    monkeypatch.setattr(bulk.registry, "get", devices.get)
    monkeypatch.setattr(bulk.registry, "_actions", set())
    sent = []
    monkeypatch.setitem(bulk.ACTIONS, "text", lambda serial, payload: sent.append((serial, payload)))
    return devices, sent


def send(**kwargs):
    return bulk.text_lines(serials=["A", "B"], lines=["alpha", "beta"], mode="order",
                           separator="", template="", clear=False, **kwargs)


def test_offline_a_does_not_reassign_its_row_to_b(phones):
    devices, sent = phones
    devices["A"].online = False
    res = send(assignments={"A": "alpha", "B": "beta"})
    assert sent == [("B", {"type": "text", "value": "beta", "clear": False})]
    assert res["results"]["A"]["reason"] == "offline"
    assert (res["done"], res["failed"]) == (1, 1)


@pytest.mark.parametrize("assignments", [{"A": "alpha", "B": None}, {"A": "alpha"}, {}])
def test_missing_or_null_row_never_uses_another_row(phones, assignments):
    _, sent = phones
    res = send(assignments=assignments)
    assert not any(serial == "B" for serial, _ in sent)
    assert res["results"]["B"]["ok"] is False
    assert "не хватило строк" in res["results"]["B"]["error"]


def test_old_client_without_assignments_keeps_order_behavior(phones):
    _, sent = phones
    res = send()
    assert sorted(sent) == [("A", {"type": "text", "value": "alpha", "clear": False}),
                            ("B", {"type": "text", "value": "beta", "clear": False})]
    assert (res["done"], res["failed"]) == (2, 0)


def test_assignments_preserve_rendering_clear_and_busy_guard(phones):
    devices, sent = phones
    devices["A"].busy_job = "running"
    res = bulk.text_lines(serials=["A", "B"], lines=["ignored"], mode="random",
                          separator=";", template="{2}@{1}", clear=True,
                          assignments={"A": "alpha;secret", "B": "beta;secret"})
    assert sent == [("B", {"type": "text", "value": "secret@beta", "clear": True})]
    assert res["results"]["A"]["reason"] == "busy"
    assert not devices["A"].busy_action and not devices["B"].busy_action


def test_empty_render_does_not_clear_field(phones):
    _, sent = phones
    res = bulk.text_lines(serials=["B"], lines=["beta"], mode="order", separator=";",
                          template="{2}", clear=True, assignments={"B": "beta"})
    assert sent == []
    assert res["results"]["B"]["ok"] is False
    assert res["results"]["B"]["error"] == "пустой текст"
