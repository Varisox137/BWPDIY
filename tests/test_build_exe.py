from scripts import build_exe


def test_build_removes_temporary_directories(tmp_path, monkeypatch):
    monkeypatch.setattr(build_exe, "ROOT", tmp_path)
    monkeypatch.setattr(build_exe, "EXE_NAME", "BWPDIY-test")

    def fake_pyinstaller(args):
        dist = tmp_path / "dist"
        dist.mkdir()
        (dist / "BWPDIY-test.exe").write_bytes(b"exe")

    monkeypatch.setattr(build_exe.PyInstaller.__main__, "run", fake_pyinstaller)

    assert build_exe.main() == 0
    assert (tmp_path / "releases" / "BWPDIY-test.exe").is_file()
    assert not (tmp_path / "build").exists()
    assert not (tmp_path / "dist").exists()
