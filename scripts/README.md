# scripts/

- `ram_probe.py`: print the addresses in `configs/ram_map.yaml` live from a running FS-UAE, to compare with the screen. `--csv` logs every frame, `--fire` presses fire, `--launch` starts FS-UAE first. Run with `--help`.
- `make_states.py` (milestone 3): build the pool of save states used by `SensiEnv.reset()`.
