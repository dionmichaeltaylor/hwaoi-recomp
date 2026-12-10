"""HWAoI Launcher: build from your own game files, pick graphics presets (Auto included), manage mods and play.

A Longshot-style front end over the HWAoI compiler (compiler/backend.py) and the runtime's settings file
(hwaoi.ini, read by runtime/cfg.c). The launcher never touches game data beyond what the compiler already does: it
writes settings, merges the player's own RomFS mods into one folder, and starts the build and the game.
"""
