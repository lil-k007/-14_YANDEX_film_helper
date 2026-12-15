from app import confirmations


def test_approve_runs_handler_once():
    calls = []

    def handler(payload):
        calls.append(payload)
        return {"ok": True}

    confirmations.register_handler("kind_approve", handler)
    action = confirmations.create_action("kind_approve", {"a": 1}, "Запомнить?")
    assert set(action) == {"id", "description"}
    assert action["description"] == "Запомнить?"
    assert confirmations.confirm_action(action["id"], True) == {
        "status": "done",
        "result": {"ok": True},
    }
    assert calls == [{"a": 1}]
    assert confirmations.confirm_action(action["id"], True) == {"status": "unknown"}


def test_reject_records_nothing():
    calls = []

    def handler(payload):
        calls.append(payload)
        return {}

    confirmations.register_handler("kind_reject", handler)
    action = confirmations.create_action("kind_reject", {"a": 1}, "?")
    assert confirmations.confirm_action(action["id"], False) == {"status": "rejected"}
    assert calls == []
    assert confirmations.confirm_action(action["id"], False) == {"status": "unknown"}


def test_unknown_kind_is_not_executed():
    action = confirmations.create_action("kind_missing", {}, "?")
    assert confirmations.confirm_action(action["id"], True) == {"status": "unsupported"}


def test_unknown_action_id():
    assert confirmations.confirm_action("нет такого", True) == {"status": "unknown"}
