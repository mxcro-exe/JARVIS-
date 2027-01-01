import os


def test_file_lifecycle(app, tmp_path):
    target = str(tmp_path / "sub" / "note.txt")

    create = app.registry.execute("create_file", {"path": target, "content": "vanakkam"}, app.context)
    assert create.ok and os.path.isfile(target)

    read = app.registry.execute("read_file", {"path": target}, app.context)
    assert read.ok and read.result["content"] == "vanakkam"

    write = app.registry.execute("write_file", {"path": target, "content": "updated"}, app.context)
    assert write.ok
    read = app.registry.execute("read_file", {"path": target}, app.context)
    assert read.result["content"] == "updated"
    backup = str(tmp_path / "sub" / "note.txt.jarvis.bak")
    assert os.path.isfile(backup)

    renamed = str(tmp_path / "sub" / "final.txt")
    rename = app.registry.execute("rename_path", {"src": target, "new_name": "final.txt"}, app.context)
    assert rename.ok and os.path.isfile(renamed)

    listed = app.registry.execute("list_folder", {"path": str(tmp_path / "sub")}, app.context)
    assert listed.ok
    names = [entry["name"] for entry in listed.result["entries"]]
    assert "final.txt" in names

    copied_dir = tmp_path / "copies"
    copied_dir.mkdir()
    copy = app.registry.execute("copy_path", {"src": renamed, "dst": str(copied_dir)}, app.context)
    assert copy.ok and os.path.isfile(os.path.join(str(copied_dir), "final.txt"))

    delete = app.registry.execute("delete_path", {"path": renamed}, app.context)
    assert delete.ok and not os.path.exists(renamed)


def test_read_file_missing(app, tmp_path):
    outcome = app.registry.execute("read_file", {"path": str(tmp_path / "nope.txt")}, app.context)
    assert not outcome.ok
    assert outcome.error_type == "tool"


def test_search_files(app, tmp_path):
    root = tmp_path / "downloads"
    root.mkdir()
    for name in ("a.pdf", "b.pdf", "c.txt"):
        (root / name).write_text("x", encoding="utf-8")
    outcome = app.registry.execute("search_files", {"pattern": "*.pdf", "root": str(root)}, app.context)
    assert outcome.ok and outcome.result["count"] == 2


def test_system_paths_blocked(app):
    outcome = app.registry.execute("read_file", {"path": r"C:\Windows\System32\drivers\etc\hosts"}, app.context)
    assert not outcome.ok
    assert "system path" in outcome.error


def test_delete_folder_requires_recursive(app, tmp_path):
    folder = tmp_path / "folder"
    folder.mkdir()
    (folder / "keep.txt").write_text("x", encoding="utf-8")
    outcome = app.registry.execute("delete_path", {"path": str(folder)}, app.context)
    assert not outcome.ok
    outcome = app.registry.execute("delete_path", {"path": str(folder), "recursive": True}, app.context)
    assert outcome.ok and not folder.exists()
