"""Pygame control panel for RC Audio TX."""

from __future__ import annotations

import pygame

from protocol import NUM_CHANNELS, PWM_CENTER, PWM_MAX, PWM_MIN

BG = (18, 22, 28)
PANEL = (28, 34, 44)
TEXT = (220, 225, 235)
DIM = (120, 130, 145)
BAR_BG = (40, 48, 58)
BAR_FILL = (72, 168, 255)
BAR_FAILSAFE = (255, 180, 72)
CENTER_LINE = (90, 100, 115)
ARMED = (72, 200, 120)
DISARMED = (220, 90, 90)
APM = (100, 200, 255)
REGULAR = (255, 190, 80)
BTN_ON = (100, 220, 140)


class ControlPanel:
    WIDTH = 760
    ROW_H = 34
    HEADER_H = 100
    FOOTER_H = 56
    FPS = 30

    def __init__(self, channel_names: list[str]) -> None:
        n = max(NUM_CHANNELS, len(channel_names))
        self.HEIGHT = self.HEADER_H + n * self.ROW_H + self.FOOTER_H
        pygame.display.init()
        self.screen = pygame.display.set_mode((self.WIDTH, self.HEIGHT))
        pygame.display.set_caption("RC Audio TX")
        self.font = pygame.font.SysFont("consolas", 16)
        self.font_sm = pygame.font.SysFont("consolas", 13)
        self.font_lg = pygame.font.SysFont("consolas", 22, bold=True)
        self.clock = pygame.time.Clock()
        self.channel_names = channel_names[:NUM_CHANNELS]
        while len(self.channel_names) < NUM_CHANNELS:
            self.channel_names.append(f"ch{len(self.channel_names) + 1}")
        self.armed = False
        self.link_mode = "regular"
        self.channels_us: list[int] = [PWM_CENTER] * NUM_CHANNELS
        self.active_buttons: list[str] = []
        self.status = ""
        self.audio_device = ""

    def set_state(
        self,
        *,
        armed: bool,
        channels_us: list[int],
        link_mode: str = "regular",
        active_buttons: list[str] | None = None,
        status: str = "",
        audio_device: str = "",
    ) -> None:
        self.armed = armed
        self.link_mode = link_mode
        self.channels_us = list(channels_us[:NUM_CHANNELS])
        while len(self.channels_us) < NUM_CHANNELS:
            self.channels_us.append(PWM_CENTER)
        if active_buttons is not None:
            self.active_buttons = active_buttons
        if status:
            self.status = status
        if audio_device:
            self.audio_device = audio_device

    def _draw_bar(self, y: int, name: str, us: int, active: bool) -> None:
        x, w, h = 16, self.WIDTH - 32, 28
        label = self.font_sm.render(f"{name:18s}", True, TEXT)
        self.screen.blit(label, (x, y + 6))

        bx = 170
        bw = w - 230
        rect = pygame.Rect(bx, y + 4, bw, h)
        pygame.draw.rect(self.screen, BAR_BG, rect, border_radius=3)

        frac = (us - PWM_MIN) / (PWM_MAX - PWM_MIN)
        frac = max(0.0, min(1.0, frac))
        fill_w = max(2, int(bw * frac))
        color = BAR_FILL if active else BAR_FAILSAFE
        pygame.draw.rect(self.screen, color, pygame.Rect(bx, y + 4, fill_w, h), border_radius=3)

        cx = bx + bw // 2
        pygame.draw.line(self.screen, CENTER_LINE, (cx, y + 2), (cx, y + h + 6), 1)

        val = self.font_sm.render(f"{us:4d}", True, TEXT)
        self.screen.blit(val, (bx + bw + 8, y + 6))

    def draw(self) -> None:
        self.screen.fill(BG)

        title = self.font_lg.render("RC Audio TX", True, TEXT)
        self.screen.blit(title, (16, 12))

        mode_text = "APM CONTROL" if self.link_mode == "apm" else "REGULAR RC"
        mode_color = APM if self.link_mode == "apm" else REGULAR
        mode = self.font_lg.render(mode_text, True, mode_color)
        self.screen.blit(mode, (200, 12))

        state_text = "ARMED" if self.armed else "DISARMED"
        state_color = ARMED if self.armed else DISARMED
        state = self.font_lg.render(state_text, True, state_color)
        self.screen.blit(state, (self.WIDTH - state.get_width() - 16, 12))

        hint = self.font_sm.render(
            "SPACE=arm TX  M or Mode btn=Regular/APM  ESC=quit",
            True,
            DIM,
        )
        self.screen.blit(hint, (16, 42))

        if self.audio_device:
            dev = self.font_sm.render(f"Out: {self.audio_device}", True, DIM)
            self.screen.blit(dev, (16, 62))

        pygame.draw.line(self.screen, PANEL, (16, 84), (self.WIDTH - 16, 84), 1)

        y0 = self.HEADER_H
        for i, name in enumerate(self.channel_names):
            active = self.armed and (self.link_mode == "apm" or i < 4)
            self._draw_bar(y0 + i * self.ROW_H, name, self.channels_us[i], active)

        btn_y = self.HEIGHT - self.FOOTER_H + 8
        if self.active_buttons:
            txt = "Buttons: " + ", ".join(self.active_buttons[:8])
            if len(self.active_buttons) > 8:
                txt += f" (+{len(self.active_buttons) - 8})"
            lbl = self.font_sm.render(txt, True, BTN_ON if self.link_mode == "apm" else DIM)
        else:
            lbl = self.font_sm.render("Buttons: (none)", True, DIM)
        self.screen.blit(lbl, (16, btn_y))

        if self.status:
            st = self.font_sm.render(self.status, True, DIM)
            self.screen.blit(st, (16, btn_y + 20))

        pygame.display.flip()

    def poll(self) -> tuple[bool, bool, bool]:
        """Returns (should_quit, toggle_arm, toggle_link_mode)."""
        quit_req = False
        toggle_arm = False
        toggle_mode = False
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                quit_req = True
            elif event.type == pygame.KEYDOWN:
                if event.key == pygame.K_ESCAPE:
                    quit_req = True
                elif event.key == pygame.K_SPACE:
                    toggle_arm = True
                elif event.key == pygame.K_m:
                    toggle_mode = True
        self.draw()
        self.clock.tick(self.FPS)
        return quit_req, toggle_arm, toggle_mode

    def close(self) -> None:
        pygame.display.quit()
