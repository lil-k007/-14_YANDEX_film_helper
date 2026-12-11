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
