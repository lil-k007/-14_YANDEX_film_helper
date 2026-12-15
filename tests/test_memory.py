import pytest

from app import memory


@pytest.fixture(autouse=True)
def temp_file(monkeypatch, tmp_path):
    monkeypatch.setattr(memory, "DATA_FILE", tmp_path / "data" / "memory.json")


def test_add_and_list():
    record = memory.add_memory("Аня", "любит комедии")
    assert record["name"] == "Аня"
    assert record["text"] == "любит комедии"
    assert memory.list_memory() == [record]


def test_get_memory_filters_by_name():
    memory.add_memory("Аня", "любит комедии")
    memory.add_memory("Боря", "не любит длинные")
    assert [record["name"] for record in memory.get_memory(["аня"])] == ["Аня"]
    assert memory.get_memory([]) == []


def test_update_memory():
    record = memory.add_memory("Аня", "любит комедии")
    updated = memory.update_memory(record["id"], "любит драмы")
    assert updated["text"] == "любит драмы"
    assert memory.update_memory("нет", "x") is None


def test_delete_memory():
    record = memory.add_memory("Аня", "любит комедии")
    assert memory.delete_memory(record["id"]) is True
    assert memory.list_memory() == []
    assert memory.delete_memory(record["id"]) is False


def test_broken_file_is_ignored():
    memory.DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    memory.DATA_FILE.write_text("{не json", encoding="utf-8")
    assert memory.list_memory() == []
