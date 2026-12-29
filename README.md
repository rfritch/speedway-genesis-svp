# Speedway for Genesis + SVP

**Video breakdown:** [I Ported 1994 Arcade Daytona USA to a Stock Sega Genesis (30 FPS, No 32X)](https://www.youtube.com/watch?v=xlo16qxYvIg)

A racing engine for the Sega Genesis / Mega Drive with the **SVP**, the extra chip Sega put into a single game, *Virtua Racing*
(1994). Together with a converter it turns **your own copy** of the arcade game *Daytona USA* into an 8-lap, 20-car race at about
30 pictures per second, with no 32X.

**No game files are included, and none can be supplied.** This repository holds only the engine and the tools. Art, track, cars,
music and voices come from your own `daytona.zip` when you build. Please do not post built games or ask for the arcade files here.

This is an unofficial, non-commercial fan project. It is not made, approved or supported by Sega. *Daytona USA*, *Virtua Racing*,
*Genesis* and *Sega* are trademarks of their owner and are used here only to say what the software reads and runs on.

## What is in the race

Rolling start, checkpoints with time extension, lap times, position, track map, 19 opponents, wall crashes with a roll, cones to knock
over, smoke and sparks, chase view and driver's view, a demo driver, music, voices, tyre screech and an engine note.

Not there: skid marks, dents, manual gears.

## Build

You need:

- [speedway-32x](https://github.com/rfritch/speedway-32x), **already built** from your own `daytona.zip`, in a folder next to this one.
  This project reads the converted graphics and sound from there
- Python 3 with `numpy`, `Pillow` and `numba`
- `m68k-elf-gcc` on the PATH, or its folder in the environment variable `GCC_BIN`

```
your-folder/
  speedway-32x/            built first:  python build.py path/to/daytona.zip
  speedway-genesis-svp/    then here:    python build.py
```

The game is written to `output/speedway_svp.md`. The first build takes about a minute; `python build.py --assets` redoes graphics and
sound. It has been built on Windows only.

## Play

Works in PicoDrive (for instance as a RetroArch core) and [ares](https://ares-emu.net). **Runs on a real console:** [@KanonZombie](https://github.com/KanonZombie) ran it on a Sega Nomad with a Mega EverDrive Pro, and found and fixed the black screen it had there ([pull request 1](https://github.com/rfritch/speedway-genesis-svp/pull/1)).

If the game runs in slow motion in RetroArch, above all over Remote Desktop, turn on *Threaded Video*.

| Button | Action |
|---|---|
| Left / Right | Steer |
| B | Gas |
| A | Brake |
| C | Chase view / driver's view |
| Start | Demo driver on or off, new race after the finish |
| Up | Music on or off |

The game starts with the demo driver; steering, gas or brake takes the wheel.

## How it works

- **Scenery:** far away it is a ready-made picture for each of 128 places, moved sideways. Road, walls, signs and lines are flat
  polygons which the SVP turns, cuts and fills, 256 x 176 pixels in 16 colours.
- **Cars:** opponents, cones and smoke are pictures the SVP pastes in, prepared in 13 sizes. Your own car is Genesis sprites.
- **Copying:** the Genesis can copy about half a picture per screen refresh, while the screen is dark above and below the picture. So
  30 pictures per second is the most it can show at this size.
- **Sound:** the Z80 plays two streams of 4-bit steps at 11 kHz (music; voices, bumps and tyres) and turns the music down while somebody
  speaks. The engine note is 12 sine waves on the FM chip, fitted to the recording.

| | |
|---|---|
| `md/` | Genesis program: `main.c` loop, camera, copying; `race.h` rules and opponents; `hud.h` dashboard; `sound.h` notes to the Z80 |
| `tools/dsp.py` | the SVP's program (`sspasm.py` is its assembler) |
| `tools/sound.py` | recordings, engine note and the Z80's program (`z80.py` is its assembler) |
| `tools/convert.py`, `pack.py`, `shelf.py`, `scene.py` | scenery, track, pictures of cars, cones and smoke |

### Things that cost time to find out

- Sega's real start-up program wants "SV" at 0x1C8 of the header and the start address (word 0x0400) at 0x1CE. PicoDrive does not check.
- Emulators switch the SVP on by the title "Virtua Racing" at 0x150 (exactly that for ares). PicoDrive also wants "OHMP" at 0x810.
- SVP code in ROM runs four times slower than in the 1 KW internal memory. ares models this, PicoDrive does not.
- Writes to the internal memory (mode 0x81C) need bit 15 set in the address (0x8000 up). Emulators ignore it; a Mega EverDrive Pro shows a black screen without it.
- A new horizontal interrupt interval counts only from the interrupt after the next one.
- The Z80 must not read the cartridge while the video chip copies: the 68000 sets a flag for it before every copy.

## Tests

- `python tools/playtest.py` plays whole races without a window and checks them. Set `PICODRIVE` to your `picodrive_libretro` file.
- `python tools/scan.py 0` (to `3`) draws a quarter of the track on a strict model of the chip: faults, and the worst time per
  picture (limit 33 ms). Needs a `gcc` for your computer, or its path in `HOST_GCC`.

## License

The code is under the [MIT License](LICENSE), except for the part based on ares: see [THIRD_PARTY.md](THIRD_PARTY.md). The license
does not cover anything read from the arcade game, so it gives no right to share built games.
