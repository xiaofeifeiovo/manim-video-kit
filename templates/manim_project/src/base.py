# -*- coding: utf-8 -*-
"""Shared Audio-First ManimCE Scene base class and visual helpers."""
from __future__ import annotations

import json
from pathlib import Path

from manim import *  # noqa: F403

from config import FPS, HUD_PREFIX, PROJECT_ROOT

ROOT = PROJECT_ROOT
BG, SKY, TEAL, GOLD, CORAL, VIOLET, PINK, INK, MUTED, FAINT, ORANGE = (
    "#0E1117 #6EA8FE #2EE6C5 #FFC857 #FF7B5C #B392F0 #F778BA #E6EDF3 #9DAEC3 #39465A #F0883E".split()
)


def fit(m, x, y, w):
    if m.width > w:
        m.scale_to_fit_width(w)
    return m.move_to([x, y, 0])


def txt(s, x=0, y=0, size=29, c=INK, w=12):
    return fit(Text(str(s), font="Noto Sans CJK SC", font_size=size, color=c), x, y, w)


def eq(s, x=0, y=0, size=36, c=INK, w=12):
    return fit(MathTex(s, font_size=size, color=c), x, y, w)


def box(s, x, y, w=1.8, h=0.72, c=TEAL, size=26):
    rect = RoundedRectangle(
        width=w,
        height=h,
        corner_radius=min(0.12, h * 0.18),
        color=c,
        stroke_width=2.3,
        fill_color=c,
        fill_opacity=0.12,
    ).move_to([x, y, 0])
    return VGroup(rect, txt(s, x, y, size, c, w - 0.18))


def arr(x1, y1, x2, y2, c=MUTED):
    return Arrow(
        [x1, y1, 0],
        [x2, y2, 0],
        color=c,
        buff=0,
        stroke_width=3,
        tip_length=0.14,
        max_tip_length_to_length_ratio=0.32,
    )


class Film(Scene):
    """Chapter Scene synchronized to build/timing.json word-level anchors.

    Subclasses set `idx = <chapter_index>` and implement `draw(self)`.
    """

    idx: int = 0

    def construct(self):
        timing = json.loads((ROOT / "build" / "timing.json").read_text(encoding="utf-8"))
        chapters = timing["chapters"]
        self.data = chapters[self.idx]
        self.fps = config.frame_rate
        n_ch = len(chapters)
        seg_w = min(0.27, 2.2 / max(1, n_ch))
        start_x = 6.52 - seg_w * n_ch
        self.hud = VGroup(
            txt(HUD_PREFIX, -5.2, 3.53, 19, SKY, 2.6),
            txt(self.data["title"], 0, 3.53, 24, INK, 7.6),
            *[
                Line(
                    [start_x + seg_w * i, 3.53, 0],
                    [start_x + seg_w * (i + 0.78), 3.53, 0],
                    color=GOLD if i == self.idx else TEAL if i < self.idx else FAINT,
                    stroke_width=6,
                )
                for i in range(n_ch)
            ],
            Line([-6.52, 3.13, 0], [6.52, 3.13, 0], color=FAINT, stroke_width=1.2),
        )
        self.add(self.hud)
        self.draw()
        self.hold(self.data["frames"] / FPS)
        print("SYNC", self.idx, round(self.time, 4), self.data["duration"])
        if self.fps == FPS and not self.renderer.skip_animations:
            assert round(self.time * FPS) == self.data["frames"], (
                f"frame drift in chapter {self.idx}: rendered={round(self.time * FPS)} target={self.data['frames']}"
            )

    def draw(self):
        raise NotImplementedError

    def hold(self, t):
        n = round(t * self.fps) - round(self.time * self.fps)
        if n > 0:
            self.wait((n + 0.05) / self.fps, frozen_frame=True)

    def at(self, b, k, *anims, d=0.65, offset=0.0):
        t = self.data["beats"][b - 1]["anchors"]["c" + str(k)] + offset
        if self.time - t > 0.13:
            print("DELAY", b, k, round(self.time - t, 3))
        self.hold(t)
        if anims:
            self.play(*anims, run_time=d)
        for m in self.mobjects:
            if m is self.hud or not m.family_members_with_points():
                continue
            if m.get_bottom()[1] < -2.98 or m.get_top()[1] > 3.11 or abs(m.get_x()) + m.width / 2 > 6.8:
                print("LIMIT", b, k, m.get_center(), round(m.width, 2), round(m.height, 2))

    def wipe(self, b, k=0):
        self.at(b, k, *[FadeOut(m) for m in self.mobjects if m is not self.hud], d=0.4, offset=-0.45)
