import json

import pytest

from app import confirmations, memory


def test_memory_is_written_only_after_one_time_confirmation(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "MEMORY_PATH", tmp_path / "memory.json")
    monkeypatch.setattr(confirmations, "ACTIONS_PATH", tmp_path / "actions.json")
    action = confirmations.create_action(
        "save_memory", {"name": "Аня", "text": "любит комедии"}, "Запомнить?"
    )
    assert memory.get_memory() == []

    result = confirmations.confirm_action(action["id"], True)
    assert result["status"] == "confirmed"
    assert memory.get_memory() == [result["record"]]
    with pytest.raises(KeyError):
        confirmations.confirm_action(action["id"], True)


def test_rejected_action_does_not_save_memory(tmp_path, monkeypatch):
    monkeypatch.setattr(memory, "MEMORY_PATH", tmp_path / "memory.json")
    monkeypatch.setattr(confirmations, "ACTIONS_PATH", tmp_path / "actions.json")
    action = confirmations.create_action(
        "save_memory", {"name": "Борис", "text": "любит фантастику"}, "Запомнить?"
    )
    assert confirmations.confirm_action(action["id"], False) == {"status": "rejected"}
    assert memory.get_memory() == []


def test_clear_pending_actions_removes_only_the_selected_dialog(
    tmp_path, monkeypatch
):
    actions_path = tmp_path / "actions.json"
    monkeypatch.setattr(confirmations, "ACTIONS_PATH", actions_path)
    current = confirmations.create_action(
        "save_memory", {"name": "Аня", "text": "комедии"}, "Сохранить?",
        dialog_id="a" * 32,
    )
    other = confirmations.create_action(
        "save_memory", {"name": "Борис", "text": "фантастика"}, "Сохранить?",
        dialog_id="b" * 32,
    )
    legacy = confirmations.create_action(
        "save_memory", {"name": "Вика", "text": "анимация"}, "Сохранить?"
    )

    confirmations.clear_pending_actions("a" * 32)

    remaining = json.loads(actions_path.read_text(encoding="utf-8"))
    assert current["id"] not in remaining
    assert set(remaining) == {other["id"], legacy["id"]}


def test_simple_memory_command_format():
    from app.main import MEMORY_REQUEST_RE

    for command in ("Запомни: Аня - любит комедии", "запомни: Аня — любит комедии"):
        match = MEMORY_REQUEST_RE.fullmatch(command)
        assert match is not None
        assert match["name"].strip() == "Аня"
        assert match["text"].strip() == "любит комедии"
