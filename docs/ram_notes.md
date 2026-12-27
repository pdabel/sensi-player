# RAM notes

How each address in `configs/ram_map.yaml` was verified. Add one entry per
address when you flip `verified` to true.

| Address | Name | How it was checked | Date |
| --- | --- | --- | --- |
| `$C0EFCC` | `score.team_a` | `runs/probe_m4.csv`: 0 -> 1 at frame 3089, when Paul (team A, `human_flag` 1) scored with a bending shot; team B's went 1 -> 2 at frame 4062 when the computer scored again | 2026-12-16 |
| `$C0EFCE` | `score.team_b` | `runs/probe_m3.csv`: went 0 -> 1 at frame 1416, when Paul saw the computer (team B, `human_flag` 0) score; stayed 1 to the end | 2026-12-16 |
| `$C0B97A` | `match.clock_tens` | `runs/clock/20261219-191545`: read as tens/units digits it went 4 -> 45 through the first half, held 45 at half time and froze after goals; Paul then watched `ram_probe.py` live and the digits matched the on-screen clock | 2026-12-19 |
| `$C0B97B` | `match.clock_units` | as `$C0B97A`, same run and the same live check | 2026-12-19 |
| `$C0F8DC` | `match.phase` | Paul played a match from `states/kickoff.uss` with `restart_log.py --phases` running: every restart it named (corners, goal kicks, fouls, throw-ins) matched the screen as far as he noticed, plus a penalty (14) and a throw-in (16) new to the table | 2026-12-27 |
| `$C0F8DE` | `match.restart_code` | as `$C0F8DC`, same match; the printed kind comes from this field during 102 | 2026-12-27 |
| player record `+$60` | `playerNN.cards` | one `fouling_bot.py` match (`runs/fouls/20261227-112103`): went 0 -> 1 for five different players at 11', 18', 27', 29' (the opposition's) and 38'; Paul listed yellow cards at the same five minutes, the 29' one for the opposition, all for different players, and no sending-off. -1 (sent off): the second yellow in `20261227-113627`, replayed by Paul, who saw the red card | 2026-12-27 |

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
- `ram_search.py`, 16 Dec 2026, slow RAM only, stick moved left/right while
  (Paul saw) the goalkeeper held the ball: x, the value at `$C0EF84`, went
  151 -> 191 -> 114 -> 191. The same value sits at `$C0EF88`, `$C0EF8C`,
  `$C0EF94`, `$C0EF98`, `$C0EF9C`, `$C0EFA0`, `$C0EFA4` and `$C0EFA8`. Between
  them `$C0EF86`/`$C0EF96`/`$C0EFA2` read 177 and `$C0EF8A`/`$C0EF90`/`$C0EF9A`/
  `$C0EF9E`/`$C0EFA6`/`$C0EFAA` read 449, so the static layout (x, y, z, vz,
  vx, vy) does not fit. Guess: 177 is screen y and 449 is pitch y, with
  `$C0EF8C`/`$C0EF90` as 16.16 fixed-point x/y (their low words are 0).
  `$C1B0D0` = x + 16, `$C1BF2E` moved 1.6 times as far as x, `$C09820` read
  +40 / -40 after right / left.
- `ram_probe.py` CSV, 16 Dec 2026, about 53 s of play from kick-off
  (`runs/probe_m2.csv` on Paul's machine):
  - `$C0EF90` is the ball's **pitch y** (449 at both kick-offs, 9 at one end),
    with `$C0EF92` its fraction (16.16 fixed point). `$C0EF8A` holds the same
    integer.
  - `$C0EF86` is that y modulo 272, which matches a scrolling screen buffer 272
    lines tall. It is not a screen or pitch coordinate.
  - `$C0EF84`, `$C0EF88` and `$C0EF8C` hold one x value (16 to 249 in this run,
    142 at kick-off), with `$C0EF8E` as the fraction. It never jumped when the
    screen scrolled, but players' x in their records (below) runs 153 to 454,
    so the two may use different origins. Not settled.
  - `$C09820`/`$C09822`: the controlled player's facing, as (x, y) on a circle
    of radius 40.
  - `match.ball_carrier_ptr` and both teams' `controlled_player_ptr` only ever
    pointed at `$C1BF62 + 98*k`, k = 0..21, which led to the player records in
    `ram_map.yaml`.
  - Score at `$C0EFCC`/`$C0EFCE` stayed 0 throughout, yet phase went back to
    102 with the ball at (127, 449) near frame 1320. If that was a goal, these
    are not the score.
- `runs/probe_m3.csv`, 16 Dec 2026, start of a second half, keyboard play:
  - Match phases seen: 102 restart waiting (keeper holding, or kick-off),
    100 play, 101 for a frame or two when play stops, 13 after a foul (the
    computer got a yellow card), 0 after the goal until the kick-off, then 102.
  - The kick-off after the goal had the ball at (133, 270), so the centre
    spot is probably near y 270 and the pitch runs from about y 9 to y 531.
    Keeper-held balls sat at y 449 earlier and y 9 here.
  - The team blocks swapped human flags between the two probes (team B human
    in the first half, team A in the second), so "team A/B" may mean "the side
    defending one end", not one club. To check.
- `runs/probe_m4.csv`, 16 Dec 2026: player pointers ran from `$C1BEE2`
  (k = 0) to `$C1C6EC` (k = 21), the same table as in the first match (an
  earlier note here said it moved; that was a hex conversion slip). In the
  first half team B was human and used k = 0..10; in the second half team A
  was human and used k = 0..10. Team player arrays (`+$0C`) read `$C1D5EA` /
  `$C1D616`.
- `runs/probe_m5.csv`, 16 Dec 2026, rest of a match, with the ball carrier's
  record logged word by word through `$C0F8C0`:
  - The carrier's record holds the shirt number at +2, a pointer (probably
    animation) at +12, pitch x at +24 (16.16 with +26) and pitch y at +28
    (16.16 with +30), with what looked like integer copies at +52/+54 (really his
    target, see 27 Dec 2026). Kick-off carrier:
    number 11 at (305, 368).
  - The `$C0EF84` block is the **camera**, not the ball: x stays in 16..253
    and y in 9..449 (clamped for long stretches while play went on), and it
    trails the carrier by roughly (172, 98), close to half a 320 x 256 screen.
    A linear fit of carrier position on this "ball" gives slope ~0.9 with
    20-40 px scatter, as expected for a camera that lags.
  - So the ball's own pitch position was still unknown.
- Kick-off and keeper dumps (`runs/search/player/s1..s7`), 16 Dec 2026: the
  same 98-byte table holds more objects before the players. With the keeper
  (number 1, `$C1BEE2`) holding the ball at (322, 682): `$C1BCF8` had
  (322, 682) and the only animation pointer among them (the **ball**),
  `$C1BD5A` (325, 674) (probably its shadow), and `$C1BC34` / `$C1BC96` sat at
  (268, 49) and (268, 698), the two **goals**. The game's code loads
  `$C1BCF8` with `lea` in about 30 places, so the address is fixed. A list of
  draw pointers at `$C1D63E` names all of them.
- `runs/chaser.csv`, 16 Dec 2026, first ball-chaser run (about 60 s): with
  the ball record at `$C1BCF8` and the controlled player read through
  `team_a.controlled_player_ptr`, the bot closed on the ball and dribbled it
  with the ball a median 5.7 pitch units from the player, and pushing up
  moved it towards y 49. That is the ball record, and up is -y. Phases seen
  besides 100/101/102/13: 4 just after the ball went out near (110, 25).
- `runs/chaser_idle.csv`, 16 Dec 2026, 120 s against an idle human team: no
  goal. Every shot crossed the bottom goal line between x 221 and 262 and
  play restarted with the ball at (244, 664), a goal kick. The bot aimed at
  the goal record's x 268; goal kicks from x 244 and 364 and the kick-off at
  x 305 put the goal centre near x 304, so the record's x is probably the
  sprite's left edge. Phases: 1 ball out over the goal line, 3 once before a
  goal kick, 18 and 19 ball out over the left touchline (throw-in), 101 for a
  frame or two before each.
- `runs/chaser_idle2.csv`, 16 Dec 2026: the kick-off after half time had the
  ball at (304, 369), confirming the goal centre x of 304. Half time showed as
  phase 0 for about 350 frames, then 102 until the kick-off. The script read
  the team once at the start, so after half time, when the human flags swap
  between the team blocks, it steered by the idle team's player. `score.team_a`
  went 0 -> 1 at frame 5049 with the ball at (334, 692), the bottom goal.
- `runs/chaser_idle3.csv`, 16 Dec 2026, second half against an idle human
  team, team found every frame (side B after half time): the bot scored
  twice, and Paul saw both on screen. `score.team_b` went 0 -> 1 at frame
  2897 with the ball logged at (320, 45) and 1 -> 2 at frame 4228 at
  (285, 46), both just past the top goal line (y 49) and either side of the
  goal centre x 304. Each goal was followed by phase 0 and a kick-off with
  the ball at (304, 369). Other phases: 5 ball out over the goal line off a
  defender (the restart was at the corner flag, (553, 54)), 19 throw-in at
  the right touchline (x about 560). The bot's throw-ins went straight back
  out three times running.
- `runs/clock/20261219-191545/`, 19 Dec 2026, `find_clock.py` over most of
  a match against an idle human team (238 dumps, one every 100 frames). The
  **match clock** is the word at `$C0B97A`, read as two decimal digits:
  tens in `$C0B97A`, units in `$C0B97B`. Read that way it went 4 -> 45 in
  steps of one through the first half, held 45 while phase read 101 (half
  time), then 46 -> 75 when the run stopped (Paul saw full time on screen
  later). It held still through every phase-0 stretch after a goal (e.g. 13
  from frame 2437 to 3448) and moved about once per 100 frames while the ball
  was in play. As a plain number it jumps by 256 - 9 at each ten, which is why
  the ranking (built for a binary counter) put it ninth. Paul then checked
  it live against the on-screen clock (table above).
  - Two other counters run at about 0.5 per frame: `$C0F086` all match, and
    `+$6A` in a team block (`$C0F82C`, `$C0F8A6`), which runs only for team A
    in the first half and team B in the second, i.e. for whichever block the
    human flag was in. Not the clock.
- Restarts, 19 Dec 2026: every stoppage in the runs above, read again with
  `match.sub_state` (now `match.restart_code`, `$C0F8DE`) and
  `match.team_in_possession_ptr` (`$C0F8BC`) from `probe_m3`..`m5`. When play
  stops, phase goes 100 -> 101 (a frame or two) -> a reason code, which
  lasts while the ball is carried to the restart spot (about 100 to 220
  frames), then 102 until the taker plays it. `$C0F8DE` takes the code on the
  101 frame, a frame before phase does, keeps it through 102, and goes back
  to 100 when the ball is played, so it still names the restart during 102. `$C0F8BC` points at team block A
  (`$C0F7C2`) or B (`$C0F83C`); it switches to the team taking the restart
  at the end of the reason phase, and `match.ball_carrier_ptr` then points
  at the taker. Codes, from where the ball left play and where it came back:

  | Code | Restart | Evidence |
  | --- | --- | --- |
  | 0 | kick-off | after every goal and at half time; ball to (304, 369) |
  | 1 | goal kick, taker's left (see 27 Dec below) | out over the bottom line at x 221..262, ball to (244, 664), 11 times in `chaser_idle` |
  | 2 | goal kick, taker's right | out at x 398..453, ball to (364, 664), 3 times in `chaser2` |
  | 3 | keeper's ball | keeper caught it; short (2..5 frames) before 102, may flick 102 -> 3 -> 102 |
  | 4 | corner, attacker's left flag | out over the top line at x 142 in `chaser`; `chaser2` starts at (54, 54) |
  | 5 | corner, attacker's right flag | out over the top line at x 382 and 401 off a defender, ball to (553, 54) |
  | 13 | free kick | after fouls, once with a yellow card; ball stays near the foul |
  | 14 | penalty | Paul saw one for the computer on screen with `restart_log.py`, 27 Dec 2026 |
  | 15 | throw-in, taker's left, back third | `probe_m5`: team A's #5 took it from (561, 73), near A's own corner flag; also the demo at 8' (see 27 Dec throw-ins below) |
  | 16 | throw-in, taker's left, middle third | Paul saw one for the computer, 27 Dec 2026 |
  | 17 | throw-in, taker's left, forward third | Paul saw one for the computer, bottom right, after he kicked it out, 27 Dec 2026; once in `probe1` |
  | 24, 26 | end of half or match? | only in `$C0F8DE`, with phase 101 for 860 frames at the end of `probe_m5` (24, then 26 after 200 frames) |
  | 18 | throw-in, taker's right, back third | |
  | 19 | throw-in, taker's right, middle third | |
  | 20 | throw-in, taker's right, forward third | three times for B in Paul's third 27 Dec match, (558, 58..184) |

  `game/restarts.py` holds the table and `scripts/restart_log.py` prints
  each restart live, for the on-screen check.

  Yellow cards were found on 27 Dec (last entry below). The one carded foul
  on record (`probe_m3`, frame 583) shows only as code 13, the same as an
  uncarded foul, and none of the logged addresses changed for the card. No
  red card is in any run.
- `runs/restarts.csv`, 27 Dec 2026: Paul's on-screen check, a whole match
  from `states/kickoff.uss` against the computer, 37 restarts. Team block
  B (the computer in the first half, `human_flag` 0) attacked the top goal
  (y 49) all match, and block A defended it; the human flag swapped blocks at
  half time, so the blocks are ends, not clubs. That fixes left and right:
  - Corners: 5 from (553, 54) after the ball went out at x 415 and 379 over
    the top line, but also from (54, 684) after x 185 over the bottom line; 4
    from (553, 684) after x 436 over the bottom line. So 4 and 5 are the
    attacking team's left and right flags, not low and high x.
  - Goal kicks: at the bottom goal 1 went to (244, 664) and 2 to (364, 664);
    at the top goal 2 went to (244, 74) twice. Same rule: 1 and 2 are the
    taking team's left and right.
  - Throw-ins, all taken by B: 16 at (49, 423) and (49, 394), left
    touchline; 18 at (558, 668) and (558, 526) and 19 at (558, 417), right
    touchline. Earlier runs had 18 and 19 on the left too, so side alone does
    not separate them.
  - 14 was a penalty: ball to (304, 631), 67 units out from the bottom goal
    line. 11 appeared once, at 90', taken by A's #6 from (173, 519) near where
    play stopped; not identified.
  - Kick-offs after goals went to the team that conceded, by #11; goal kicks
    and keeper's balls to #1. That fits `team_in_possession_ptr` and the
    carrier pointer, though Paul did not check those lines one by one.
- Throw-in codes, 27 Dec 2026, from every throw-in on record with the
  taking team's direction (block A attacks the bottom goal, B the top):
  each code is one touchline and one third of the pitch, as the taker sees
  it facing the goal it attacks. The thirds split somewhere in y 229..284
  and y 449..476 (the nearest throw-ins on either side of each line).

  | Code | Taker | Spot | Taker's side, third |
  | --- | --- | --- | --- |
  | 15 | A #5 (`probe_m5`) | (561, 73) | left, back |
  | 16 | B (27 Dec, twice) | (49, 423), (49, 394) | left, middle |
  | 17 | A, the computer (27 Dec, second match, twice) | (558, 603), (558, 670) | left, forward |
  | 16 | A (27 Dec, second match) | (558, 419) | left, middle |
  | 19 | A (27 Dec, second match) | (49, 342) | right, middle |
  | 16 | B (27 Dec, second match) | (49, 380) | left, middle |
  | 18 | B (27 Dec, twice) | (558, 668), (558, 526) | right, back |
  | 18 | bot, probably A (`chaser_idle`) | (49, 229) | right, back |
  | 19 | B (27 Dec) | (558, 417) | right, middle |
  | 19 | bot, probably A (`chaser_idle`, three times) | (49, 284..441) | right, middle |
  | 19 | B (`chaser_idle3`, three times) | (558, 444..447) | right, middle |

  | 20 | B (27 Dec, third match, three times) | (558, 167), (558, 184), (558, 58) | right, forward |
  | 17 | B (27 Dec, third match) | (49, 126) | left, forward |
  | 18 | A (27 Dec, third match) | (49, 153) | right, back |
  | 15 | A (27 Dec, third match) | (558, 95) | left, back |
  | 18 | B (27 Dec, third match) | (558, 476) | right, back |

  Paul's second 27 Dec match (`runs/restarts.csv`, 30 restarts) confirms
  it: the computer was block A in the second half, attacking the bottom
  goal, and both its 17s were on its left (high x) in its forward third.
  Its goal kicks and corners in that match also fit the left/right rule for
  codes 1/2 and 4/5. His third match that day added code 20 where
  predicted, and Paul confirmed the layout on screen. A recollection of the sequel's state
  list (15-17 right, 18-20 left, forward to back) had the pattern but the
  sides and order the other way round; the table above follows the data.
- `runs/fouls/20261227-112103/`, 27 Dec 2026, one match of `fouling_bot.py`:
  13 fouls. Paul watched and saw five yellow cards, all in the first half (the
  minutes are in the table above), and three penalties in the second. **Yellow cards** are in the player table:
  the word at +96 of a player's record goes 0 -> 1 when he is booked and stays
  1 to the end of the match, half time included. By full time it was 1 for
  exactly five players, one for each of the first five fouls (11', 18', 27',
  29', 38'): the bot's #3, #9, #7 and #2 and the computer's #11. In two
  earlier matches without cards (`runs/restarts/20261227-105550` and
  `-110800`, 142 dumps) it is 0 throughout.
  - The squad lists hold a copy: 20-byte entries, name first, card in the last
    byte (the bot's #1 at `$C1F744`, the computer's at `$C1F8B6`).
  - `$C0FA80` is 1 from the foul until the card has been shown, with the booked
    player's record at `$C0FA86` and his team block at `$C0FA8A`; all are 0
    again when the free kick is ready. Paul saw the camera leave the ball for
    every card, and carded stoppages take longer: 443..491 frames against
    178..297 for the others.
  - Free kicks also use codes 7 (three fouls, two of them booked) and 11 (one
    foul), all within about 125 units of the goal line attacked; 13 is the
    ordinary one.
  - No red card yet, so its value at +96 is not known. Paul: a foul by the last
    man on an attacker is always red.
- Paul, 27 Dec 2026, from playing: after a pass back to him, your own keeper is
  controllable. Not yet seen in RAM: in `probe_m2`..`m5` the human team's
  `controlled_player_ptr` names the keeper only from his catch, or a goal
  kick, until he plays the ball, never in open play (phase 100). To see it,
  pass back with `ram_probe.py --csv` running.
- `runs/fouls/20261227-113627/`, 27 Dec 2026, first match and a half of a
  second bot run: two more yellow cards at +96, #8 at 90' in the first match
  (Paul saw that one on screen) and #7 at 11' in the second. The bot printed
  the first as unknown and the second one foul late, because it asked the
  controlled player's pointer whose man it was and that is null during
  stoppages. It also took the long carded stoppage at 90' for full time.
  New free kick codes: 10 (272, 504) and 12 (128, 596), both towards the
  bottom goal. Together with 7 and 11 they may run from the attackers' left
  to their right. 8 came twice later in the run, one of them with a yellow
  card (the bot's #3); 9 has not been seen.
- Cards against who had the ball, 27 Dec 2026, from the stop dumps of both
  bot runs (32 fouls, 8 cards, second run not finished). In carded and
  uncarded fouls alike an opponent was usually within about 25 units of the
  ball, so fouls away from the ball do not explain why there is no red. None of the
  nine penalties drew a card, though three had no outfield defender goal-side
  of the ball. No last-man foul outside the area is on record yet.
- `runs/fouls/20261227-113627/`, 27 Dec 2026, the rest of the run (3 matches,
  30 fouls, 7 bookings). **A second booking** at 90' in the second match: the
  bot's #7, booked at 11', went 1 -> 2 at +96, and `$C0FA84`, which is 1 for
  every other booking, was 3. The bot
  took the stoppage for full time (fixed since) and restarted before it could
  be seen. Paul replayed it from `foul023.uss` (`runs/fouls/20261227-120456/`)
  and saw the red card on screen. By the time the free kick was
  ready #7's value was **-1**: sent off. His record stays in the table, walking
  at (519, 421), so code that counts players has to skip -1. The squad list
  copy says 2. `$C0FA84` = 2 is the straight red (next entry).
  A straight red has still not come up.
- **The referee's rule**, 27 Dec 2026, read from the match code that runs in
  slow RAM and checked against 45 fouls of the bot runs, whose cards all fit
  it. The straight red came up the same day (last entry).
  - Foul: the slide hits the man the other team controls (within about 6
    units), he is not the keeper, he is within about 28 units of the ball,
    and the slide missed the ball. If it touched the ball first, only a hit
    from behind counts.
  - In the penalty area (his x 161..446, within 87 units of the goal line) it
    is a penalty and there is never a card.
  - Straight red, `$C0FA84` = 2: outside the area, when none of the tackler's
    team-mates is as close or closer to the centre of their goal, (304, 49)
    or (304, 689), than the fouled man. It is the straight-line distance, and
    the keeper, the tackler and men sent off do not count. No luck involved.
    This is Paul's last-man rule. +96 should then go from 0 to -1.
  - Otherwise a yellow by luck, `$C0FA90` chances in 32. The value is drawn
    before kick-off, so a save state fixes it: `kickoff.uss` has 8, a quarter
    of these fouls. A second yellow is the same draw on a booked man.
  - No card is given if it would leave a team with more than five men out.
- Writing to RAM works in the real game, 27 Dec 2026: with `fouling_bot.py
  --stage`, Paul saw the defenders move upfield. In the first staged run the
  attackers scored before the last man reached them.
- **Straight red**, `runs/fouls/20261227-123042/`, 27 Dec 2026, a `--stage`
  run: at 38' the bot's #3 fouled their #11 near (247, 136), about 104 units
  from the goal centre, with none of his team-mates closer. `$C0FA84` read 2
  as play stopped, and by the free kick #3's card value had gone from 0 to -1
  without a yellow first, as the rule predicts. The squad list copy reads 3
  for him and 2 for #11, who was sent off for a second yellow at 20' in the
  same match. Paul saw it on screen. The
  players he saw around the keeper afterwards were ours: at the foul the
  nearest was #3 himself at 109, then #4 and #7 at 131, and by the free kick
  the game had brought seven back to within 61 units of the goal centre.
  - A second one at 45': #7 fouled their #8 at (232, 242), 206 units out, his
    nearest team-mate at 250. Two of the players moved by `--stage` were still
    at y 499, where they were put, so written positions stick and the players
    run back from there.
  - At 42' our #7 was 185 units from the goal centre and the fouled man 187:
    a yellow, not a red, as the rule says. (Distances taken a frame or more
    after the foul.)
- All 507 slow-RAM dumps of Paul's matches (`runs/clock`, `runs/fouls`,
  `runs/restarts`), read together on 27 Dec 2026 for the training environment.
  From dumps only, not checked on screen:
  - **Ends:** block A's keeper is nearer the top goal than block B's in 499
    dumps, so A attacks the bottom goal in both halves. The other 8 are from
    phase 101; the five looked at are half time, both keepers near halfway.
  - **Clubs:** the first entry of a block's player array (`+$0C`) is its
    keeper's record, always 0 or 11. The human's club had records 0..10 in all
    507, whether it was block A or B.
  - **Scores stay with the club.** `$C0EFCC` is the club with records 0..10 and
    `$C0EFCE` the other, also after half time. The kick-off after `$C0EFCE`
    rose was taken by the club with records 0..10 in 11 of 11 cases, 7 times as
    block B and 4 as block A. `GameState` and `demo.py` used to pick the score
    by block, which swapped the two scores in one half of every match.
  - **Ball height** is at `+$20` of the ball record (16.16 with `+$22`): below
    1 on the ground, 5 to 6 in the keeper's hands, up to 34 in the air. The
    shadow record is about (+1, -9) from the ball whatever the height.
- A save state brings back UAE's CPU timing options (`restore_cpu_extra` in
  `src/newcpu.cpp`), so one saved with cycle-exact timing turns it on again.
  `step_bridge.lua` sets its options after every restore.
- Fast timing on Paul's Mac, 27 Dec 2026. Setting `cycle_exact false` right after
  restoring `kickoff.uss` froze the emulated machine: no word of RAM changed
  any more, though frames were still counted, and `cycle_exact true` woke it.
  At other moments 12 of 106 switches froze it. The cause is not known (the
  blitter was idle in all 12). A state saved in fast timing needs no switch:
  25 of 25 restores ran. Over 3 x 3000 random decisions, fast and exact timing
  looked alike (score 0-6 or 0-7 against 0-5, ball in play 47..54% against
  45..54%), but the matches are not the same move for move.
- `$C0EF68` (fire counter) and `$C0EF6A` (direction) stayed at 0 and 7 whatever
  the stick did, in the same tests: those two map entries look wrong.
- **Men who jump off the pitch**, 27 Dec 2026, player records dumped frame by frame on
  Paul's Mac (from RAM only, not checked on screen):
  - `+6` state: high byte 1 = down after a slide, low byte a countdown. `+36`
    direction 0..7. `+38` speed, 1024 a normal run. `+40`, `+44` step per tick in x and
    y (16.16). `+52`, `+54` target x and y, equal to the position only for a man
    standing on it.
  - A slide sets a target about 1000 units ahead, and the man keeps it while he lies
    still. If he is sent to the ball on the frame he gets up, his speed goes from 0
    to -32 (ours) or -4 (theirs) and he lands on that target in one frame. For
    example (362, 180) to (1313, -771), then he walks back.
  - Seen 20 times in 1052 slides with 5 or 1 opponents, never in 283 slides with
    11, but one of 100 moments saved from normal matches had such a man too.
  - Writing his own position to `+52`/`+54` while he lies there stopped it: none in 60 tries.
- **Restarts that hang**, same session: twice in 90 tries phase 102 went back to the reason
  code when the bot moved the stick, and stayed there. No stick, up and down did
  nothing for 400 frames; left and right flipped between the two; fire got play going
  after 152 and 200 frames. Perhaps the substitutes' bench; not seen on screen.
