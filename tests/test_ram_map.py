from pathlib import Path

import yaml

RAM_MAP = Path(__file__).resolve().parents[1] / "configs" / "ram_map.yaml"


def test_ram_map_parses_and_addresses_are_in_slow_ram():
    data = yaml.safe_load(RAM_MAP.read_text())
    for group in ("camera", "ball", "input", "score", "match"):
        for name, entry in data[group].items():
            if entry is None:
                continue
            assert 0xC00000 <= entry["addr"] < 0xC80000, f"{group}.{name} outside slow RAM"
            assert entry["verified"] in (True, False)
