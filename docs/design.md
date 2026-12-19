# Sensible Soccer AI for FS-UAE: design doc

Exported 16 Dec 2026 from the [live design doc](https://claude.ai/artifact/77ZuPGHvvZRyT1jzyYP12J). Edit the live doc first, then re-export.

## Summary and goals

Build an AI that plays Sensible Soccer inside FS-UAE using hierarchical control: a small neural-net policy plays every frame, and a language-model agent changes that policy's tactics every few seconds. The language model is too slow to play directly, so it only ever sets goals.

- **Layer 1, the player:** a reinforcement-learning policy reads game state from emulated Amiga RAM and outputs one joystick action per decision step.
- **Layer 2, the manager:** a language-model agent reads a text summary of the match and picks a tactic (a goal vector) for the next few seconds.
- **First win:** a hand-coded ball-chasing bot driving FS-UAE through the same hooks, which proves input and memory access before any training.

Guesses and unverified claims are marked **(guess)** throughout.

## Architecture

```mermaid
flowchart LR
    EMU["FS-UAE 3.1.66 + game<br/>Lua reads RAM each frame"] -->|RAM| ENV["Game state + SensiEnv<br/>RAM values to observation"]
    ENV -->|obs| POL["PPO policy (fast layer)<br/>picks a joystick action"]
    POL -->|joystick action, every 4 frames| EMU
    ENV -->|match events| TRK["Match tracker<br/>possession, shots, channels"]
    TRK -->|report| LLM["LLM tactics agent (slow)<br/>new tactic every 5 to 10 s"]
    LLM -->|tactic vector| POL
```

The top loop runs about 12 times a second and never waits for the language model. The bottom loop runs every few seconds and only changes the tactic vector the policy reads.

## FS-UAE hooks

The project targets FS-UAE 3.1.66, the version the Lua patch was tested on. Stock 3.x has no API for memory reads or input injection, so the AI needs a patched build. FS-UAE 5 alpha has official hooks but is a very different codebase, so it is parked for now.

| Need | Lua patch ([tetracorp guide](https://tetracorp.github.io/guide/amiga-emulator-lua.html)) | [fsuae\_remote\_patch](https://github.com/geekychris/fsuae_remote_patch) | Own C patch (later) |
| --- | --- | --- | --- |
| Joystick input | `fsuae.send_input_event()`, `on_fs_uae_read_input` | Not listed | Set port 1 state directly each frame |
| Read game RAM | `uae.peek_u16()`, `uae.read_u8()` | HTTP/JSON-RPC memory reads | Copy a fixed block (`$C07700` to `$C12A80`) each frame |
| Per-frame hook / stepping | `on_uae_vsync()` once per frame | Pause, resume, step | Block until the next action arrives |
| Save states | `on_fs_uae_save_state()` / load hooks; `load_state = 1..9` option | Save state | Load state by name on reset |
| Talks to Python via | Telnet Lua shell on port 6800 (`lua_shell = 1`) | HTTP on port 8765 | Local socket |
| Maturity | Experimental, tested on 3.1.66 | Tested on 3.2.35, so needs back-porting to 3.1.66 | Yours to write |

Shared 3.x options: `warp_mode = 1` (no frame limit, no audio), `window_hidden = 1`, `console_debugger = 1` for the UAE debugger ([options](https://fs-uae.net/docs/options), [warp\_mode](https://next.fs-uae.net/docs/options/warp-mode)). There is no true headless mode in 3.x.

**Recommendation:** build 3.1.66 with `--enable-lua` and the tetracorp `fs-uae-lua.diff` for milestones 1 and 2. A `default.lua` reads the RAM values in `on_uae_vsync()` and applies joystick input; Python talks to it over the Lua shell. The patch was written for 3.1.66, so it should apply cleanly **(guess)**. Once the bridge shape is proven and per-frame telnet becomes the bottleneck, replace it with a small C patch of your own that exposes one socket: step N frames, return a RAM block, set joystick, load state. Keep that patch GPL-2.0 like FS-UAE, in its own folder.

**Throughput (guess):** one emulator in warp mode may reach roughly 5 to 20 times real time on a modern CPU, less with a window open. RL needs millions of steps, so plan to run 8 to 16 emulator instances in parallel.

## Sensible Soccer RAM map and prior work

Paul's own [sensi-untangled](https://github.com/pdabel/sensi-untangled) disassembly of *Sensible Soccer International Edition* already names most of the addresses the AI needs. They come from static analysis, so milestone 2 becomes verifying them in the emulator rather than finding them from scratch. Public material covers only the successor, Sensible World of Soccer (SWOS).

| Resource | What it gives | Use here |
| --- | --- | --- |
| [SWOS-RE](https://github.com/benbaker76/SWOS-RE) | Annotated disassembly and Ghidra/IDA scripts for Amiga SWOS 96/97 (`SWOS2` executable); names globals such as `currentGameTick` | Strong reason to consider SWOS instead of Sensible Soccer 1.x. Its engine is a descendant **(guess: ball and player structs are similar)** |
| [SWOS++](https://gh.r-mj.com/zlatkok/swospp) and its successor swos-port | PC SWOS patching and a precise PC port | Struct layouts may hint at Amiga ones **(guess)** |
| [SWOS United programming thread](https://sensiblesoccer.de/forum/editing-programming/4355-about-swos-programming-knowledge) | PC memory layout and a sprite index map | Background only |
| [Google Research Football](https://github.com/google-research/football) | Well-known football RL environment and baselines; archived 19 Aug 2026 | Copy its ideas: compact state vector, reward shaping, curriculum of easy scenarios |

### Candidate addresses from sensi-untangled

All sit in A500 trapdoor "slow RAM" at `$C00000`. The game picks its memory layout at boot, so the emulator must be an A500 with 512 KB slow RAM; with fast RAM or chip-only, these addresses probably move **(guess)**.

| Address | Size | Meaning | Source doc | Status |
| --- | --- | --- | --- | --- |
| `$C0EF84` / `$C0EF86` / `$C0EF88` | word each | Ball x, y, z (height) | BALL\_PHYSICS.md | Static, to verify |
| `$C0EF8C` / `$C0EF90` / `$C0EF8A` | word each | Ball vx, vy, vz | BALL\_PHYSICS.md | Static, to verify |
| `$C0EFCC` / `$C0EFCE` | word each | Score counters | ARCHITECTURE.md | Conflict: BALL\_PHYSICS.md calls `$C0EFCC` the goal animation counter |
| `$C0EFB2` | word | Goal state flag | BALL\_PHYSICS.md | Static, to verify |
| `$C0F8C0` | long | Ball carrier (player record pointer) | AI\_STATE\_MACHINE.md | Static, to verify |
| `$C0F8BC` | long | Team in possession (pointer) | AI\_STATE\_MACHINE.md | Static, to verify |
| `$C0F8DC` | word | Match phase (`$64` = normal play) | AI\_STATE\_MACHINE.md | Conflict: BALL\_PHYSICS.md calls it the match frame counter |
| `$C0F7C2` / `$C0F83C` | 122-byte blocks | Team A / B state; `+$04` human flag, `+$1C` controlled player pointer | AI\_STATE\_MACHINE.md | Static, to verify |
| `$C07700` | 22 × 146 bytes | Player records | PLAYER\_DATA.md | Pitch x/y field not yet identified |
| `$C0EF68` | word | Fire-button power counter | BALL\_PHYSICS.md | Useful for aftertouch timing |

**Still missing for the AI:** each player's pitch x/y inside the 146-byte record, the match clock, and which team kicks which way each half. The first records at `$C07700` are reused for the 4 sprite channels each frame **(per PLAYER\_DATA.md)**, so player positions may be easier to read via the team blocks' player pointer arrays (`+$0C`).

**How to verify and fill the gaps** (in the UAE debugger, `console_debugger = 1`):

1. Score: start a match, `C !0` for each team's score, concede a goal, `C !1`, repeat until one address is left.
2. Ball x and y: pause, move the ball, use `C` to keep addresses that changed in the expected direction. Expect 16-bit pitch coordinates **(guess)**.
3. Ball height (z): find it the same way during a lofted pass. Shots and headers depend on it.
4. Players: once one player's x/y is found, look for a fixed stride to the next player. That gives an array of 22 structs **(guess: one array per team)**.
5. Possession, controlled player, match clock and game phase (kickoff, throw-in, goal): watch with `w` watchpoints.
6. Write every confirmed address into `ram_map.yaml` with type, scale and the game version and disk image hash it was found on.

Addresses can move between game versions and between cracked or WHDLoad releases. Pin one exact image and hash it.

## Gymnasium environment and RL setup

Use Gymnasium 1.4 and Stable-Baselines3 2.9 with PPO on a RAM-based state vector; both support Python 3.10 to 3.13 ([Gymnasium](https://pypi.org/project/gymnasium/), [SB3](https://pypi.org/project/stable-baselines3/)). [stable-retro](https://pypi.org/project/stable-retro/) has no Amiga core, so write a custom `gymnasium.Env`, but copy its integration format: RAM variables, reward and done conditions, and start save states kept as data files per game.

**Environment contract**

- **Step:** one agent decision every 4 frames (about 12.5 decisions a second at PAL 50 Hz), repeating the action between decisions **(guess: tune 2 to 6)**.
- **Action:** `Discrete(18)`: 8 directions plus no direction, each with fire up or down. Hold fire across steps for power and aftertouch.
- **Observation:** a normalised float vector of ball x, y, z and velocity; all 22 players' x, y relative to the ball; possession flag; controlled-player index; score difference; time left; game phase; plus the tactic goal vector (next section). About 60 to 100 floats. Stack the last 2 to 4 observations so velocity is visible.
- **Reset:** load a random save state from a pool (kickoffs, attacks in progress, defending) rather than always kickoff. That speeds learning.
- **Done:** a goal, end of half, or a step limit.

**Reward (starting point, all weights are guesses)**

| Event | Reward |
| --- | --- |
| Goal scored / conceded | +10 / −10 |
| Ball moves toward the opponent's goal | +0.01 per pitch unit |
| Gain / lose possession | +0.5 / −0.5 |
| Shot on target | +1 |
| Following the current tactic (next section) | up to +0.05 per step |

**Training plan**

- PPO, `MlpPolicy` (2 layers of 256), 8 to 16 parallel environments with `SubprocVecEnv`, one FS-UAE process each.
- Curriculum: 1) score into an empty goal, 2) beat the built-in CPU on the easiest setting, 3) full matches, 4) self-play only if two-player control proves workable.
- Budget **(guess)**: 10 to 50 million steps for a competent player, so days of CPU time. Log to TensorBoard and save checkpoints every 500k steps.
- Pixels plus `CnnPolicy` stay as a fallback only if a RAM value cannot be found.

## Steerable policy and tactics agent

The policy only obeys tactics it was trained on, so define a small fixed tactic vocabulary first, train with random tactics, then let the language model choose among them.

**Tactic vector** (appended to every observation, values 0 to 1):

| Dimension | Low | High | Reward bonus while active |
| --- | --- | --- | --- |
| Attack channel | left wing | right wing | ball's average y in that channel during attacks |
| Pressing height | sit deep | press high | defending players' average distance up the pitch |
| Tempo | hold possession | direct, long balls | passes per possession, ball speed |
| Shooting range | work it close | shoot early | shot distance |

During training, resample the vector every 10 to 30 seconds of game time and pay the bonus for matching it. Keep the bonus small next to goals so the policy never trades a goal for obedience. Afterwards, check steerability: fix each dimension at 0 and at 1 and confirm the measured behaviour changes.

**Tactics agent loop**

1. Every 5 to 10 seconds of game time, and at every stoppage, the match tracker builds a short text report: score, minute, possession share, where the ball has been, shots by channel, goals conceded and how.
2. The language model replies with JSON only, `{"attack_channel": 0.2, "press": 0.8, "tempo": 0.5, "shoot_range": 0.3, "reason": "..."}`, validated against a schema.
3. The new vector is applied at the next step. The policy keeps playing on the old vector while the call is in flight, so model latency never stalls play.
4. Log every decision and the next 30 seconds of stats to judge whether tactics help.

Use a fast, cheap model for the loop, such as Claude Haiku 5.5, and a larger one for post-match review. A 90-minute match at one decision every 8 seconds is about 700 calls **(guess at 8 s)**. Run the emulator in real time or paused-per-decision when the agent is in the loop, since warp mode would outrun it.

**Keeping it fun** (milestone 6). Against a person, the agent aims for a close, fair match that the player can learn to beat, not the biggest win. A bot that has mastered someone's style and beats them easily stops being fun.

- **Human limits.** The policy plays with a human-like reaction delay, a cap on how often the stick changes, and a little aiming noise, so it wins through better play rather than inhuman reflexes.
- **An edge setting.** Add an "edge" dimension to the tactic vector: how hard to press, how much risk to take on the ball. The agent lowers it when the bot leads by two or more and raises it when behind, so most matches end close.
- **Exploit slowly.** The agent notes the opponent's habits over a match or two and leans on one at a time, so the player has time to notice it and change.
- **A learnable weakness.** The bot keeps one habit the player can learn to punish, and the agent swaps it for another now and then, so there is always something to work out.

## Suggested repository layout

The layout below fits [pdabel/sensi-player](https://github.com/pdabel/sensi-player), which today holds a README and an Apache-2.0 LICENSE. It is one Python repository with the emulator bridge, environment, training and agent as separate packages, so each can be tested alone. Game images, Kickstart ROMs and save states stay out of git.

```
sensi-player/
  README.md                   # exists: add setup, FS-UAE 3.1.66 build steps, quick start
  LICENSE                     # exists: Apache-2.0 (see the licence note in Risks)
  pyproject.toml              # Python 3.12, gymnasium, stable-baselines3, anthropic
  .gitignore                  # roms/, states/, runs/, *.adf, *.hdf, *.lha
  configs/
    sensi.fs-uae              # A500, 512 KB chip + 512 KB slow RAM, no fast RAM, warp
    ram_map.yaml              # addresses from sensi-untangled, verified flag, image hash
    train_ppo.yaml
  emulator/                   # GPL-2.0, runs inside FS-UAE
    fs-uae-lua.diff           # tetracorp Lua patch for 3.1.66
    default.lua               # on_uae_vsync: read RAM, apply joystick
    patches/                  # later: own C bridge patch
  src/sensi_player/
    bridge/                   # launch FS-UAE, Lua shell / socket client
    game/                     # ram_map loader, GameState dataclass, match tracker
    env/                      # SensiEnv(gymnasium.Env), rewards, wrappers
    bots/                     # hand-coded ball chaser (milestone 2)
    train/                    # PPO scripts, curriculum, evaluation
    agent/                    # report builder, LLM client, tactic schema
  scripts/
    ram_probe.py              # verify addresses against the screen
    make_states.py            # build the save-state pool
  tests/
  docs/
    design.md                 # link to this doc
    ram_notes.md              # how each address was verified
  roms/  states/  runs/       # local only, git-ignored
```

Only `emulator/` touches FS-UAE internals. If you later move to FS-UAE 5 or your own patch, only `emulator/` and `bridge/` change.

## Milestones

Each milestone ends in something you can watch working; no neural nets until milestone 3. Milestone 0 is a one-evening setup of sensi-player: add \`pyproject.toml\`, \`.gitignore\` and the empty package folders above, and document the FS-UAE 3.1.66 Lua build in the README.

1. **Emulator bridge.** A Lua-patched FS-UAE 3.1.66 boots the game from Python, \`default.lua\` prints ball x/y each frame, and Python presses fire through the Lua shell. *Done when:* a script starts a match with no hands on the keyboard.
2. **RAM map and ball chaser.** Find score, ball x/y/z, player positions, possession and clock. A hand-coded bot runs to the ball and shoots toward goal. *Done when:* the bot scores against an idle opponent, and logged ball positions match the screen.
3. **Gym environment.** `SensiEnv` with reset from save states, warp mode, frame stepping, and 8 parallel instances. *Done when:* `gymnasium.utils.env_checker` passes and throughput is measured.
4. **First PPO player.** Train on the curriculum without tactics. *Done when:* it beats the built-in CPU on the easiest level over 20 matches.
5. **Steerable player.** Add the tactic vector and bonus. *Done when:* each tactic dimension measurably changes behaviour.
6. **Tactics agent.** Match tracker, reports, LLM loop. *Done when:* agent-managed matches beat fixed-tactic matches over a set of games.

## Risks and open questions

- **The Lua patch is experimental.** It is almost undocumented, has no require() and no bit shifts, and the shell is single-line. Keep all emulator calls inside `bridge/`.
- **Lua shell speed** over telnet may be too slow for per-step RL traffic (guess). Fine for milestones 1 and 2; the own C patch is the fix for training.
- **Frame stepping in 3.1.66** is not built in. Lua can act in `on_uae_vsync()` each frame, but holding the emulator until Python answers probably needs the C patch.
- **Training speed** is the biggest unknown. If one instance runs under about 5 times real time, training takes weeks; measure in milestone 3 before committing.
- **Player switching:** Sensible Soccer controls whichever player is nearest the ball. The policy must learn this implicitly; the controlled-player address is essential.
- **Aftertouch** (curling the ball after a kick) needs held-direction timing; a 4-frame step may be too coarse.
- **Game choice:** target Sensible Soccer International Edition, the version sensi-untangled disassembles, and pin that exact disk image (it includes a Paradox crack intro) so the addresses hold.
- **Legal:** use your own copies of the game and Kickstart ROMs and never commit them. FS-UAE is GPL-2.0, and Apache-2.0 code is generally treated as incompatible with GPL-2.0. Keep the Lua script and any C patch in \`emulator/\` under GPL-2.0, and have the Apache-2.0 Python code talk to it only over a socket (my reading, not legal advice).

## Sources

- [FS-UAE 5.0.8 alpha release notes](https://fs-uae.net/2026/12/10/fs-uae-5-0-8-alpha-released/) and [changelog](https://github.com/FrodeSolheim/fs-uae/blob/v5.0.8/od-fs/CHANGELOG.md)
- [FS-UAE 3.2.35 release](https://fs-uae.net/2025/09/07/fs-uae-3-2-35-released/), [options reference](https://fs-uae.net/docs/options), [warp\_mode](https://next.fs-uae.net/docs/options/warp-mode)
- [Scripting an Amiga emulator with Lua](https://tetracorp.github.io/guide/amiga-emulator-lua.html) and [Introduction to the UAE debugger](https://tetracorp.github.io/guide/uae-debugger-intro.html)
- [fsuae\_remote\_patch](https://github.com/geekychris/fsuae_remote_patch)
- [SWOS-RE](https://github.com/benbaker76/SWOS-RE), [SWOS++](https://gh.r-mj.com/zlatkok/swospp), [SWOS programming thread](https://sensiblesoccer.de/forum/editing-programming/4355-about-swos-programming-knowledge)
- [Gymnasium](https://pypi.org/project/gymnasium/), [Stable-Baselines3](https://pypi.org/project/stable-baselines3/), [stable-retro](https://pypi.org/project/stable-retro/), [Google Research Football](https://github.com/google-research/football)
