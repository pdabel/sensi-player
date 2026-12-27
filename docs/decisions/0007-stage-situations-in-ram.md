# 0007: Stage rare situations by writing to RAM

- Date: 2026-12-27
- Status: accepted

## Context

Some things we need to see happen rarely: a straight red needs an attacker
clear of every defender but one, outside the penalty area. The fouling bot
played about five matches without one. Until now the bridge only read RAM and moved
the joystick.

## Decision

The bridge can write 16-bit words to RAM (`sensi.poke`,
`BridgeClient.write_words`). Only test scripts use it, behind a flag
(`fouling_bot.py --stage`), to set up a situation. The addresses come from
`configs/ram_map.yaml`. The Lua side refuses anything outside RAM.

## Consequences

- A rare case can be tested in minutes, and a guess about an address can be
  proved by writing to it.
- What follows a write is not a fair match, so its scores say nothing about
  how well a bot plays, and players must never use it during play.
- A wrong write can crash the game. Matches restart from a save state, so
  nothing is lost.
