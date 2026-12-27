# Training the bot

Lesson 1: score in an empty goal. The other team is kept beside the pitch, and
a try ends with a goal, when the ball goes out, or after 40 seconds of game time.

    pip install -e ".[rl]"
    python scripts/train.py --fs-uae ~/fs-uae/fs-uae

**Stop** with Ctrl-C or by closing the terminal. It saves first.
**Carry on** with the same command. After a crash or a power cut you lose
about a minute at most. A closed lid only pauses it.

## Seeing it improve

Open `runs/train/lesson1/progress.html`. It updates by itself.

The bot is saved as a numbered snapshot every 50,000 decisions at first, then
each time it has trained 10% longer. Learning pauses while the snapshot plays
the same 40 tries as all the others. An orange dot is a **leap**: it beat the
last leap (or the beginner) by more than luck explains, twice in a row.

    python scripts/watch_bot.py --list
    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae --save 0     # untrained
    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae --save 12
    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae              # as it is now

The window runs in exact A500 timing and training in fast timing, so this also
checks that what it learned carries over.

## Good to know

- `--copies 4` is the best setting on Paul's Mac; fewer leaves it cooler.
  `--hours 8` makes it stop by itself.
- Training runs at low priority and keeps the Mac from idle sleep.
- `--run other-name` starts afresh and keeps the old run.
- `progress.csv` has the numbers during training, between snapshots.
- `--toy` runs all of this on a crude stand-in pitch, without FS-UAE.

## Keeping the finished bot

Each lesson's finished bot is a [GitHub release](https://github.com/pdabel/sensi-player/releases)
with a tag, `lesson-1` and so on. Snapshots never go in git: it keeps every
version for ever. Download the file from its release, then watch it:

    python scripts/watch_bot.py --fs-uae ~/fs-uae/fs-uae --save lesson1.npz

or start a new run with what it can do, with `scripts/train.py --begin-with lesson1.npz`.

To release one, copy the best snapshot out under the lesson's name, and tag the
commit on `main` that trained it, because a bot only works with code that shows it the
same inputs. Say in the notes how it scored:

    cp runs/train/lesson1/snapshots/0008.npz lesson1.npz
    gh release create lesson-1 lesson1.npz --target <commit> --title "Lesson 1: ..." --notes "..."
