# -*- coding: utf-8 -*-
"""Chapter 1 demo scene: MathTex formula + sub/say separation."""
from manim import *  # noqa: F403

from base import GOLD, INK, MUTED, SKY, TEAL, Film, box, eq, txt


class S01_Scene(Film):
    idx = 1

    def draw(self):
        formula = eq(r"\mathrm{Attention}(Q,K,V)=\mathrm{softmax}\!\left(\frac{QK^\top}{\sqrt{d_k}}\right)V", 0, 1.35, 42, INK, 11.8)
        self.at(1, 0, Write(formula), d=0.95)

        scale_tag = box(r"除以 √dₖ：稳定方差", 0, 0.05, w=4.4, h=0.82, c=GOLD, size=25)
        self.at(1, 1, FadeIn(scale_tag, shift=UP * 0.15), d=0.65)

        left = box("屏幕字幕 sub：标准数学符号", -3.1, -1.45, w=5.4, h=0.95, c=SKY, size=23)
        right = box("口播念法 say：自然中文读法", 3.1, -1.45, w=5.4, h=0.95, c=TEAL, size=23)
        note = txt("Qwen ASR 回听校验（qwen-audio-3.1-asr-flash）保障 0 误读", 0, -2.45, 22, MUTED, 11.5)

        self.at(2, 0, FadeIn(left, shift=UP * 0.1), d=0.6)
        self.at(2, 1, FadeIn(right, shift=UP * 0.1), d=0.6)
        self.at(2, 2, FadeIn(note), d=0.6)
