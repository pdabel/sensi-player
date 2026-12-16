from pathlib import Path

import pytest

from sensi_player.bridge.watch import WatchEntry, format_watch, write_watch


def test_format_is_one_line_per_entry_in_order(tmp_path: Path) -> None:
    entries = [WatchEntry("ball.x", 0xC0EF84, "s16"), WatchEntry("flag", 0xC0EF85, "u8")]
    text = format_watch(entries)
    assert text.splitlines()[1:] == ["ball.x 0xc0ef84 s16", "flag 0xc0ef85 u8"]
    path = write_watch(entries, tmp_path / "sub" / "w.txt")
    assert path.read_text() == text


@pytest.mark.parametrize(
    ("name", "addr", "kind"),
    [
        ("bad name", 0x100, "u16"),
        ("x", 0x100, "f32"),
        ("x", 0x1000000, "u16"),
        ("x", 0x101, "u16"),
    ],
)
def test_invalid_entries_are_refused(name: str, addr: int, kind: str) -> None:
    with pytest.raises(ValueError):
        WatchEntry(name, addr, kind)


def test_duplicate_names_are_refused() -> None:
    with pytest.raises(ValueError, match="duplicate"):
        format_watch([WatchEntry("a", 0, "u16"), WatchEntry("a", 2, "u16")])


def test_pointer_entries_format_with_signed_offset() -> None:
    from sensi_player.bridge.watch import WatchEntry, format_watch

    text = format_watch(
        [WatchEntry("c.x", -6, "s16", ptr=0xC0F7DE), WatchEntry("c.y", 24, "s16", ptr=0xC0F7DE)]
    )
    assert text.splitlines()[1:] == ["c.x *0xc0f7de-6 s16", "c.y *0xc0f7de+24 s16"]
