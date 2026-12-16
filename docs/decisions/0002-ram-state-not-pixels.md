# 0002: Observe game state from RAM, not pixels

- Date: 2026-12-16
- Status: accepted

## Context

The policy can learn from screen pixels or from game variables read out of
RAM. The sensi-untangled disassembly names candidate addresses for the ball,
score, possession and team state.

## Decision

Build observations from RAM via `configs/ram_map.yaml`. Pixels are a fallback
only for a value that cannot be found in RAM.

## Consequences

- Far less training than a pixel-based policy, and a small MLP is enough.
- Every address must be verified in the emulator before the policy relies on it.
- Addresses depend on the exact disk image and the A500 slow-RAM layout.
