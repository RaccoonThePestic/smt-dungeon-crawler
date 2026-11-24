"""Audio: safe wrapper around pygame.mixer. Never crashes if
audio is unavailable, a file is missing, or the mixer is muted."""
from __future__ import annotations
import logging
import os

log = logging.getLogger("smt.audio")


class AudioManager:
    def __init__(self, assets=None):
        self.assets = assets
        self.enabled = False
        self._sounds = {}
        try:
            import pygame
            if pygame.mixer.get_init() is None:
                pygame.mixer.init()
            self.enabled = True
        except Exception as exc:  # noqa: BLE001
            log.warning("Audio disabled: %s", exc)

    def play_music(self, name="dungeon"):
        if not self.enabled or not self.assets:
            return
        path = self.assets.music.get(name) or next(iter(self.assets.music.values()), None)
        if not path:
            return
        try:
            import pygame
            pygame.mixer.music.load(path)
            pygame.mixer.music.play(-1)
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not play music %s: %s", path, exc)

    def play_sfx(self, name):
        if not self.enabled or not self.assets:
            return
        path = self.assets.sfx.get(name)
        if not path:
            return
        try:
            import pygame
            if name not in self._sounds:
                self._sounds[name] = pygame.mixer.Sound(path)
            self._sounds[name].play()
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not play sfx %s: %s", path, exc)

    def stop_music(self):
        if self.enabled:
            try:
                import pygame
                pygame.mixer.music.stop()
            except Exception:
                pass
