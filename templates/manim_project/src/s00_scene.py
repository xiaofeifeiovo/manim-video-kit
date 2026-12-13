# -*- coding: utf-8 -*-
"""Chapter 0 demo scene: Audio-First workflow overview."""
from manim import *  # noqa: F403

from base import CORAL, GOLD, INK, MUTED, SKY, TEAL, Film, arr, box, txt


class S00_Scene(Film):
    idx = 0

    def draw(self):
        title = txt("Audio-First 科普动画流水线", 0, 1.9, 44, INK, 11.5)
        sub = txt("先配音取字级时间戳，再按锚点精确驱动每一帧", 0, 1.15, 25, MUTED, 11.0)
        self.at(1, 0, FadeIn(title, shift=UP * 0.2), FadeIn(sub), d=0.7)

        warn = box("传统痛点：画面与口播错拍", 0, -0.35, w=5.6, h=0.95, c=CORAL, size=26)
        self.at(1, 1, FadeIn(warn, scale=0.95), d=0.65)

        b_tts = box("1. Qwen TTS\n48 kHz 无损人声", -4.1, -0.5, w=3.2, h=1.25, c=SKY, size=22)
        b_ts = box("2. 字级时间戳\ntiming.json 锚点", 0.0, -0.5, w=3.2, h=1.25, c=GOLD, size=22)
        b_manim = box("3. ManimCE\n帧精确同步渲染", 4.1, -0.5, w=3.2, h=1.25, c=TEAL, size=22)
        a1 = arr(-2.4, -0.5, -1.7, -0.5, SKY)
        a2 = arr(1.7, -0.5, 2.4, -0.5, GOLD)

        self.at(2, 0, FadeOut(warn), FadeIn(b_tts, shift=RIGHT * 0.15), d=0.65)
        self.at(2, 1, GrowArrow(a1), FadeIn(b_ts, shift=RIGHT * 0.15), d=0.65)
        self.at(2, 2, GrowArrow(a2), FadeIn(b_manim, shift=RIGHT * 0.15), d=0.7)
