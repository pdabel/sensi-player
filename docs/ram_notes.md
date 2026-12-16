# RAM notes

How each address in `configs/ram_map.yaml` was verified. Add one entry per
address when you flip `verified` to true.

| Address | Name | How it was checked | Date |
| --- | --- | --- | --- |

## Observations, not yet verified

First run on Paul's machine, 16 Dec 2026: FS-UAE 3.1.66 on macOS, `ram_probe.py`
CSV of about 18,500 frames (50 Hz) of an ordinary match.

- `$C0EF84` / `$C0EF86` (ball x/y in the RAM map) look like **screen**
  coordinates, not pitch coordinates. At kickoff, with the ball still on the
  centre spot, x reads 173 when the player faces right and 96 when they face
  left, so it follows the camera. x stays in 0 to 253 and y wraps from about
  262 to 5 while the ball moves.
- `$C0EF88` (ball z in the map) equals `$C0EF84` in all but 1 of 18,546
  frames, so it is not height.
- `$C0F8DC` behaves like a match phase, not a frame counter: it holds 102,
  0, 101, 100 (`$64`, "normal play" in AI_STATE_MACHINE.md) and 17 for long
  stretches.
- `$C0F8DC` again, 16 Dec 2026, replaying `configs/match_start.inputs` with
  `start_match.py`: 0 through the menus, 102 from frame 7239 while the teams
  line up and wait, 100 from frame 7974 right after fire took the kick-off.
  So 102 = waiting for kick-off and 100 = ball in play; not yet checked for
  goals, half-time or throw-ins.
