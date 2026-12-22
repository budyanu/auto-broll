import pytest
from auto_broll.library import scan_library, LibraryError


def _mk(root, rel, content=b"x"):
    p = root / "нарізки" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(content)
    return p


def test_scan_reads_description_and_filters(tmp_path):
    a = _mk(tmp_path, "подорож/a.MP4")
    b = _mk(tmp_path, "подорож/b.mov")
    _mk(tmp_path, "подорож/опис.txt", "  літаки, пляжі \n".encode("utf-8"))
    _mk(tmp_path, "подорож/x.jpg")
    _mk(tmp_path, "подорож/.DS_Store")
    _mk(tmp_path, "загальне/c.mp4")
    lib = scan_library(tmp_path, "загальне")
    assert set(lib) == {"подорож", "загальне"}
    assert lib["подорож"].clips == [a, b]
    assert lib["подорож"].description == "літаки, пляжі"


def test_missing_description_is_empty(tmp_path):
    _mk(tmp_path, "загальне/c.mp4")
    assert scan_library(tmp_path, "загальне")["загальне"].description == ""


def test_missing_fallback_raises(tmp_path):
    _mk(tmp_path, "подорож/a.mp4")
    with pytest.raises(LibraryError):
        scan_library(tmp_path, "загальне")


def test_empty_fallback_raises(tmp_path):
    _mk(tmp_path, "подорож/a.mp4")
    (tmp_path / "нарізки" / "загальне").mkdir()
    with pytest.raises(LibraryError):
        scan_library(tmp_path, "загальне")
