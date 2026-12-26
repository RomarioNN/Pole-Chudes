# -*- coding: utf-8 -*-
"""Поле Чудес — барабан.

Windows 10/11, Python + pygame.
Управление:
  — удерживайте ПРОБЕЛ или ЛКМ на барабане: раскрутка (чем дольше держите, тем сильнее);
  — отпустите ПРОБЕЛ / ЛКМ: барабан плавно тормозит и останавливается на секторе;
  — двойной клик по «СБРОС» справа: все особые сектора снова доступны;
  — клавиша M (или кнопка в углу): включить/выключить звук;
  — клавиша P: полноэкранный режим с сохранением пропорций (Esc — выход);
  — клавиша H: показать/скрыть подсказку.

Особые сектора (выпадают только один раз до сброса):
  ПЛЮС, ШАНС, ПРИЗ, МИЛЛИОН, ЗВОНОК ДРУГУ
Если такой сектор уже выпал и снова оказывается под стрелкой — барабан
докручивается дальше на 1 или 2 сектора.

Порядок 18 секторов — по часовой стрелке:
  ПЛЮС, 5, 10, ШАНС, 5, 20, ПРИЗ, 10, 25, БАНКРОТ,
  5, 15, МИЛЛИОН, 10, 5, ЗВОНОК ДРУГУ, 15, 20
"""

import math
import os
import random
import sys
import tempfile

import pygame

# --------------------------------------------------------------------------- #
#  Конфигурация
# --------------------------------------------------------------------------- #
SCREEN_W, SCREEN_H = 1280, 720
FPS = 60

WHEEL_POS = (640, 402)      # центр барабана на экране
WHEEL_R = 308               # радиус отрисовки барабана
ARROW_GAP = 10              # зазор между остриём стрелки и ободом барабана
DEBUG_MARK = False          # True — показать жёлтую калибровочную метку слева у обода

SECTOR_ANGLE = 360.0 / 18   # 20 градусов на сектор
ANGLE_ADJ = 0.0             # калибровка: подправить, если стрелка «смотрит» не на тот сектор
SECTORS = [
    "5", "10", "ШАНС", "5", "20", "ПРИЗ", "10", "25", "БАНКРОТ",
    "5", "15", "МИЛЛИОН", "10", "5", "ЗВОНОК ДРУГУ", "15", "20", "ПЛЮС",
]
SPECIAL = {"ПЛЮС", "ШАНС", "ПРИЗ", "МИЛЛИОН", "ЗВОНОК ДРУГУ"}

CHARGE_RATE = 0.72          # скорость набора силы при удержании (0→1 примерно за 1.4 с)
MIN_LAUNCH_VEL = 500.0      # минимальная скорость даже при коротком нажатии (~2.4 оборота)
MAX_VEL = 1150.0            # максимальная скорость при полном заряде (~5.7 оборота)
VEL_JITTER = 0.12           # случайный разброс скорости (±12%) для защиты от «заучивания»
DECEL = 0.55                # плавное торможение после отпускания, 1/с
STOP_VEL = 26.0             # порог, ниже которого дотягиваем ровно до центра сектора
SKIP_VEL = 150.0            # скорость короткой «докрутки» на 1–2 сектора

FONT_HINT = [
    "segoeui", "arial", "verdana", "tahoma", "calibri",
    "dejavusans", "liberationsans", "notosans",
]


def resource_path(*parts):
    """Путь к ресурсам с поддержкой запуска из исходников и PyInstaller --onefile."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


ASSETS = resource_path("assets")


# --------------------------------------------------------------------------- #
#  Звуки (генерируются wav-файлы стандартной библиотекой, без numpy)
# --------------------------------------------------------------------------- #
def ensure_sounds(out_dir=None):
    """Создаёт wav-файлы звуков при отсутствии. Возвращает dict {ключ: путь} или False."""
    try:
        import array
        import wave
    except ImportError:
        return False

    if out_dir is None:
        out_dir = os.path.join(ASSETS, "sounds")

    try:
        os.makedirs(out_dir, exist_ok=True)
    except OSError:
        out_dir = os.path.join(tempfile.gettempdir(), "pole_chudes_sounds")
        try:
            os.makedirs(out_dir, exist_ok=True)
        except OSError:
            return False

    SR = 44100

    def clamp16(v):
        return int(max(-32767, min(32767, v * 32767)))

    def click(dur=0.05, vol=0.7):
        n = int(SR * dur)
        samples = array.array("h")
        half = n // 2
        for i in range(n):
            t = i / SR
            env = 1.0 - t / dur
            v = vol * env * (1.0 if i < half else -1.0) * math.sin(2 * math.pi * 1800.0 * t)
            samples.append(clamp16(v))
        return samples

    def write(name, samples, sr=SR):
        path = os.path.join(out_dir, name)
        if os.path.exists(path):
            return path
        try:
            with wave.open(path, "w") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(samples.tobytes())
        except OSError:
            fallback_dir = os.path.join(tempfile.gettempdir(), "pole_chudes_sounds")
            os.makedirs(fallback_dir, exist_ok=True)
            path = os.path.join(fallback_dir, name)
            with wave.open(path, "w") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(sr)
                w.writeframes(samples.tobytes())
        return path

    files = {}
    try:
        # Бесшовное жужжание вращения: 1.5 с, точное целое число циклов (72 Гц и 144 Гц)
        # с плавным 2 Гц вибрато по амплитуде — без щелчка при зацикливании.
        spin = array.array("h")
        dur = 1.5
        n = int(SR * dur)
        for i in range(n):
            t = i / SR
            mod = 0.85 + 0.15 * math.sin(2 * math.pi * 2.0 * t)
            v = mod * (
                0.28 * math.sin(2 * math.pi * 72.0 * t)
                + 0.10 * math.sin(2 * math.pi * 144.0 * t)
                + 0.04 * math.sin(2 * math.pi * 216.0 * t)
            )
            spin.append(clamp16(v))
        files["spin"] = write("spin.wav", spin)

        # Щелчок пересечения сектора
        files["tick"] = write("tick.wav", click(0.045, 0.55))

        # Обычная остановка: мягкий звон
        ding = array.array("h")
        for i in range(int(SR * 0.9)):
            t = i / SR
            env = math.exp(-6.0 * t)
            v = env * (
                0.50 * math.sin(2 * math.pi * 880.0 * t)
                + 0.32 * math.sin(2 * math.pi * 1318.5 * t)
                + 0.22 * math.sin(2 * math.pi * 1760.0 * t)
            )
            ding.append(clamp16(v))
        files["ding"] = write("ding.wav", ding)

        # Особый сектор: торжественное восходящее арпеджио (C5 -> E5 -> G5 -> C6)
        special = array.array("h")
        notes = [(523.25, 0.12), (659.25, 0.12), (783.99, 0.12), (1046.5, 0.65)]
        for freq, ndur in notes:
            nn = int(SR * ndur)
            for i in range(nn):
                t = i / SR
                env = min(1.0, t / 0.01) * math.exp(-3.8 * t / max(ndur, 0.1))
                v = env * (
                    0.45 * math.sin(2 * math.pi * freq * t)
                    + 0.20 * math.sin(2 * math.pi * freq * 2.0 * t)
                )
                special.append(clamp16(v))
        files["special"] = write("special.wav", special)

        # БАНКРОТ: низкий нисходящий тревожный тон
        bankrupt = array.array("h")
        bdur = 1.05
        bn = int(SR * bdur)
        phase = 0.0
        for i in range(bn):
            t = i / SR
            frac = t / bdur
            f = 240.0 * (0.45 ** frac)
            phase += 2 * math.pi * f / SR
            env = (1.0 - frac) ** 0.7
            v = env * (0.42 * math.sin(phase) + 0.18 * math.sin(phase * 1.5))
            bankrupt.append(clamp16(v))
        files["bankrupt"] = write("bankrupt.wav", bankrupt)

        # Сброс: два щелчка
        r = array.array("h")
        r += click(0.05, 0.6)
        r += array.array("h", [0] * int(SR * 0.08))
        r += click(0.06, 0.7)
        files["reset"] = write("reset.wav", r)
    except Exception:
        return False
    return files


# --------------------------------------------------------------------------- #
#  Шрифты с кириллицей
# --------------------------------------------------------------------------- #
def _has_cyrillic(font):
    try:
        surf = font.render("АБВ", True, (255, 255, 255))
        return surf.get_width() > 6 and font.metrics("Я")[0] is not None
    except Exception:
        return False


def load_font(size, bold=False):
    for name in FONT_HINT:
        try:
            path = pygame.font.match_font(name, bold=bold)
            if path:
                f = pygame.font.Font(path, size)
                if f and f.get_height() and _has_cyrillic(f):
                    return f
        except Exception:
            pass
    for root in (r"C:\Windows\Fonts", "/usr/share/fonts"):
        if not os.path.isdir(root):
            continue
        for dirpath, _, filenames in os.walk(root):
            for fn in sorted(filenames):
                if fn.lower().endswith((".ttf", ".otf")):
                    low = fn.lower()
                    if any(bad in low for bad in ("wingding", "webding", "symbol", "marlett")):
                        continue
                    try:
                        f = pygame.font.Font(os.path.join(dirpath, fn), size)
                        if _has_cyrillic(f):
                            return f
                    except Exception:
                        pass
    return pygame.font.Font(None, size)


# --------------------------------------------------------------------------- #
#  Геометрия барабана и масштабирование окна
# --------------------------------------------------------------------------- #
def sector_at(angle):
    """Индекс сектора, на который сейчас указывает стрелка (слева, по центру дуги)."""
    a = (-90.0 - angle + ANGLE_ADJ) % 360.0
    return int(math.floor(a / SECTOR_ANGLE)) % 18


def angle_of_sector(idx):
    """Угол поворота барабана, при котором сектор idx стоит ровно под стрелкой."""
    want = (idx * SECTOR_ANGLE + SECTOR_ANGLE / 2.0) % 360.0
    return (ANGLE_ADJ - 90.0 - want) % 360.0


def next_stop_angle(angle, idx):
    """Ближайший угол >= angle, при котором сектор idx встанет под стрелку."""
    base = angle_of_sector(idx)
    turns = math.floor((angle - base) / 360.0)
    cand = base + 360.0 * turns
    if cand < angle - 1e-9:
        cand += 360.0
    return cand


def resolve_fall(idx, used_special):
    """Если выпавший special уже использован — барабан уходит ДАЛЬШЕ ПО ХОДУ (по часовой).

    Вращение вперёд = рост angle = индекс сектора под стрелкой УМЕНЬШАЕТСЯ,
    поэтому шаг «вперёд» — это минус.
    """
    cur = idx
    for _ in range(40):
        name = SECTORS[cur]
        if name in SPECIAL and name in used_special:
            cur = (cur - random.randint(1, 2)) % 18
            continue
        return cur
    return cur


def get_viewport(dw, dh):
    """Возвращает (scale, off_x, off_y, target_w, target_h) с сохранением 16:9."""
    scale = min(dw / SCREEN_W, dh / SCREEN_H)
    tw = max(1, int(round(SCREEN_W * scale)))
    th = max(1, int(round(SCREEN_H * scale)))
    ox = (dw - tw) // 2
    oy = (dh - th) // 2
    return scale, ox, oy, tw, th


# --------------------------------------------------------------------------- #
#  Частицы конфетти (для особых секторов)
# --------------------------------------------------------------------------- #
class Confetti:
    COLORS = [
        (255, 215, 70), (255, 95, 95), (90, 215, 255),
        (130, 245, 130), (255, 165, 60), (225, 130, 255),
    ]

    def __init__(self):
        self.items = []

    def burst(self, cx, cy, count=75):
        for _ in range(count):
            ang = random.uniform(0, 2 * math.pi)
            spd = random.uniform(160, 520)
            self.items.append({
                "x": cx,
                "y": cy,
                "vx": math.cos(ang) * spd,
                "vy": math.sin(ang) * spd - random.uniform(80, 220),
                "w": random.randint(6, 12),
                "h": random.randint(4, 8),
                "color": random.choice(self.COLORS),
                "life": random.uniform(1.1, 2.2),
                "age": 0.0,
            })

    def update(self, dt):
        alive = []
        for p in self.items:
            p["age"] += dt
            if p["age"] >= p["life"]:
                continue
            p["vy"] += 480.0 * dt
            p["vx"] *= 0.99
            p["x"] += p["vx"] * dt
            p["y"] += p["vy"] * dt
            alive.append(p)
        self.items = alive

    def draw(self, surf):
        for p in self.items:
            alpha = max(0, min(255, int(255 * (1.0 - p["age"] / p["life"]))))
            r = pygame.Surface((p["w"], p["h"]), pygame.SRCALPHA)
            r.fill((*p["color"], alpha))
            surf.blit(r, (int(p["x"]), int(p["y"])))


# --------------------------------------------------------------------------- #
#  Кнопка «СБРОС» (справа сбоку)
# --------------------------------------------------------------------------- #
class ResetButton:
    def __init__(self, x, y, w, h, font_big, font_small):
        self.rect = pygame.Rect(x, y, w, h)
        self.font_big = font_big
        self.font_small = font_small
        self.hover = False
        self.pressed_at = 0.0
        self.show_off = False
        self.confirm_until = 0.0

    def hit(self, pos):
        return self.rect.collidepoint(pos)

    def draw(self, surf, used_special, img_off=None, img_on=None, now=0.0):
        awaiting_confirm = now < self.confirm_until

        if self.hover or awaiting_confirm:
            glow_rect = self.rect.inflate(14, 14)
            glow = pygame.Surface(glow_rect.size, pygame.SRCALPHA)
            color = (255, 195, 70, 95) if awaiting_confirm else (255, 235, 160, 55)
            pygame.draw.rect(glow, color, glow.get_rect(), border_radius=22)
            pygame.draw.rect(glow, (*color[:3], 180), glow.get_rect(), width=2, border_radius=22)
            surf.blit(glow, glow_rect.topleft)

        img = img_off if self.show_off else img_on
        if img:
            surf.blit(img, self.rect)
        else:
            color = (230, 78, 60) if self.hover else (214, 64, 50)
            pygame.draw.rect(surf, color, self.rect, border_radius=18)

        label_text = "ЕЩЁ РАЗ" if awaiting_confirm else "СБРОС"
        label_color = (255, 224, 120) if awaiting_confirm else (255, 255, 255)
        label = self.font_big.render(label_text, True, label_color)
        surf.blit(label, label.get_rect(center=(self.rect.centerx, self.rect.bottom + 34)))

        if awaiting_confirm:
            tag_text = "нажмите для сброса"
            tag_color = (255, 224, 120)
        else:
            tag_text = "особых осталось: %d" % (len(SPECIAL) - len(used_special))
            tag_color = (235, 235, 235)
        tag = self.font_small.render(tag_text, True, tag_color)
        surf.blit(tag, tag.get_rect(center=(self.rect.centerx, self.rect.bottom + 68)))


# --------------------------------------------------------------------------- #
#  Вспомогательная отрисовка
# --------------------------------------------------------------------------- #
def load_asset_image(names, max_w=None, max_h=None, exact_size=None):
    """Загружает первую найденную картинку из списка имён."""
    if isinstance(names, str):
        names = [names]
    path = None
    for name in names:
        cand = os.path.join(ASSETS, name)
        if os.path.exists(cand):
            path = cand
            break
    if not path:
        return None
    img = pygame.image.load(path).convert_alpha()
    if exact_size:
        if img.get_size() != exact_size:
            img = pygame.transform.smoothscale(img, exact_size)
        return img
    w, h = img.get_size()
    if max_w or max_h:
        scale = 1.0
        if max_w and w > max_w:
            scale = min(scale, max_w / w)
        if max_h and h > max_h:
            scale = min(scale, max_h / h)
        if scale < 1.0:
            img = pygame.transform.smoothscale(img, (int(w * scale), int(h * scale)))
    return img


def draw_power_bar(surf, ratio):
    """Аккуратная шкала силы раскрутки слева снизу под стрелкой / у барабана."""
    bw, bh = 220, 14
    bx = 36
    by = SCREEN_H - 70
    bg = pygame.Surface((bw + 4, bh + 4), pygame.SRCALPHA)
    pygame.draw.rect(bg, (15, 20, 36, 195), bg.get_rect(), border_radius=9)
    pygame.draw.rect(bg, (255, 226, 150, 140), bg.get_rect(), width=1, border_radius=9)
    surf.blit(bg, (bx - 2, by - 2))

    fill_w = max(0, int(bw * min(1.0, max(0.0, ratio))))
    if fill_w > 0:
        if ratio < 0.45:
            col = (80, 215, 115)
        elif ratio < 0.8:
            col = (245, 200, 70)
        else:
            col = (245, 85, 70)
        pygame.draw.rect(surf, col, pygame.Rect(bx, by, fill_w, bh), border_radius=7)

def draw_bell_icon(surf, rect, muted=False, hover=False):
    """Компактная кнопка-колокольчик в правом верхнем углу."""
    bg_surf = pygame.Surface(rect.size, pygame.SRCALPHA)
    if muted:
        bg_col = (135, 42, 42, 210 if hover else 175)
        border_col = (255, 130, 120, 180 if hover else 120)
        icon_col = (255, 195, 185)
    else:
        bg_col = (26, 36, 62, 215 if hover else 175)
        border_col = (255, 226, 150, 200 if hover else 125)
        icon_col = (255, 232, 160)
    pygame.draw.rect(bg_surf, bg_col, bg_surf.get_rect(), border_radius=12)
    pygame.draw.rect(bg_surf, border_col, bg_surf.get_rect(), width=1, border_radius=12)
    surf.blit(bg_surf, rect.topleft)

    cx, cy = rect.centerx, rect.centery
    # Петелька сверху
    pygame.draw.circle(surf, icon_col, (cx, cy - 11), 3, width=2)
    # Купол колокольчика
    dome = pygame.Rect(cx - 8, cy - 9, 16, 15)
    pygame.draw.ellipse(surf, icon_col, dome)
    # Расширенная нижняя часть
    flared = [
        (cx - 8, cy - 1),
        (cx + 8, cy - 1),
        (cx + 12, cy + 7),
        (cx - 12, cy + 7),
    ]
    pygame.draw.polygon(surf, icon_col, flared)
    # Нижний ободок
    pygame.draw.line(surf, icon_col, (cx - 13, cy + 7), (cx + 13, cy + 7), 2)
    # Язычок
    pygame.draw.circle(surf, icon_col, (cx, cy + 10), 3)

    if muted:
        # Диагональная перечёркивающая линия
        pygame.draw.line(surf, (45, 12, 12), (cx - 13, cy - 12), (cx + 13, cy + 12), 5)
        pygame.draw.line(surf, (255, 105, 95), (cx - 13, cy - 12), (cx + 13, cy + 12), 3)



# --------------------------------------------------------------------------- #
#  Главный цикл
# --------------------------------------------------------------------------- #
def main():
    pygame.init()
    try:
        pygame.mixer.init(frequency=44100, size=-16, channels=1, buffer=512)
    except Exception:
        pass

    fullscreen = False
    display = pygame.display.set_mode((SCREEN_W, SCREEN_H))
    pygame.display.set_caption("Поле Чудес")
    try:
        _icon_path = os.path.join(ASSETS, "icon.png")
        if not os.path.exists(_icon_path):
            _icon_path = os.path.join(ASSETS, "icon.ico")
        if os.path.exists(_icon_path):
            pygame.display.set_icon(pygame.image.load(_icon_path).convert_alpha())
    except Exception:
        pass
    screen = pygame.Surface((SCREEN_W, SCREEN_H)).convert_alpha()
    clock = pygame.time.Clock()

    def to_logical(pos):
        """Координаты мыши (пиксели реального окна) → логические 1280×720."""
        dw, dh = display.get_size()
        if dw == SCREEN_W and dh == SCREEN_H:
            return pos
        scale, ox, oy, _, _ = get_viewport(dw, dh)
        return ((pos[0] - ox) / scale, (pos[1] - oy) / scale)

    def in_wheel(pos):
        dx = pos[0] - WHEEL_POS[0]
        dy = pos[1] - WHEEL_POS[1]
        return dx * dx + dy * dy <= WHEEL_R * WHEEL_R

    f_status = load_font(28, bold=True)
    f_banner = load_font(54, bold=True)
    f_hint = load_font(20)
    f_small = load_font(18)

    # ширина верхней плашки — вплотную по самому длинному сообщению
    _bar_w = f_status.render("Выпало: особый сектор ЗВОНОК ДРУГУ!", True, (255, 255, 255)).get_width() + 28

    # --- картинки ----------------------------------------------------------- #
    img_fon = load_asset_image(["fon.jpg", "fon.png"], exact_size=(SCREEN_W, SCREEN_H))
    img_wheel = load_asset_image("baraban.png", exact_size=(WHEEL_R * 2, WHEEL_R * 2))
    img_arrow = load_asset_image("strelka.png", max_h=256)

    button = ResetButton(1072, 322, 162, 196, load_font(36, bold=True), f_small)
    img_lever_off = load_asset_image("switch_off.png", exact_size=(button.rect.w, button.rect.h))
    img_lever_on = load_asset_image("switch_on.png", exact_size=(button.rect.w, button.rect.h))

    mute_rect = pygame.Rect(SCREEN_W - 56, 12, 44, 44)

    # --- звук --------------------------------------------------------------- #
    sound_files = ensure_sounds()
    sounds = {}
    if sound_files and pygame.mixer.get_init():
        for key, path in sound_files.items():
            try:
                sounds[key] = pygame.mixer.Sound(path)
            except Exception:
                pass
    SOUND_OK = bool(sounds)
    muted = False

    def play(key, loops=0):
        if muted or not SOUND_OK or key not in sounds:
            return
        try:
            if loops == -1:
                sounds[key].play(loops=-1)
            else:
                sounds[key].play()
        except Exception:
            pass

    def stop_sound(key):
        if SOUND_OK and key in sounds:
            try:
                sounds[key].stop()
            except Exception:
                pass

    def start_spin():
        nonlocal spinning, stopped, skipping, target_angle, charge
        if not spinning and not coasting:
            spinning = True
            stopped = False
            skipping = False
            target_angle = None
            charge = 0.0

    def release_spin():
        nonlocal spinning, coasting, vel, charge
        if spinning:
            spinning = False
            coasting = True
            # Честный запуск: даже короткое нажатие даёт минимум ~2+ оборота
            base_vel = MIN_LAUNCH_VEL + charge * (MAX_VEL - MIN_LAUNCH_VEL)
            vel = base_vel * random.uniform(1.0 - VEL_JITTER, 1.0 + VEL_JITTER)
            vel = max(MIN_LAUNCH_VEL * 0.92, min(MAX_VEL * 1.12, vel))
            charge = 0.0
            play("spin", loops=-1)

    # --- состояние ---------------------------------------------------------- #
    angle = 0.0
    vel = 0.0
    charge = 0.0
    spinning = False
    mouse_spinning = False
    coasting = False
    skipping = False
    stopped = True
    target_angle = None
    message = "Раскрутить ПРОБЕЛ или ЛКМ"
    used_special = set()
    last_sector_tick = -1
    tick_time = 0.0

    confetti = Confetti()
    banner_text = ""
    banner_color = (255, 236, 150)
    banner_until = 0.0
    flash_color = None
    flash_until = 0.0
    shake_until = 0.0

    sound_toast_text = ""
    sound_toast_until = 0.0
    hint_until = pygame.time.get_ticks() / 1000.0 + 6.0
    current_cursor = None

    running = True
    while running:
        dt = min(clock.tick(FPS) / 1000.0, 0.05)
        now = pygame.time.get_ticks() / 1000.0

        # --- события -------------------------------------------------------- #
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                running = False
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_p:
                fullscreen = not fullscreen
                display = pygame.display.set_mode(
                    (0, 0) if fullscreen else (SCREEN_W, SCREEN_H),
                    pygame.FULLSCREEN if fullscreen else 0,
                )
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE and fullscreen:
                fullscreen = False
                display = pygame.display.set_mode((SCREEN_W, SCREEN_H))
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_m:
                muted = not muted
                if muted:
                    stop_sound("spin")
                sound_toast_text = "Звук выключен" if muted else "Звук включён"
                sound_toast_until = now + 1.8
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_h:
                hint_until = 0.0 if now < hint_until else now + 6.0
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_SPACE:
                start_spin()
            elif ev.type == pygame.KEYUP and ev.key == pygame.K_SPACE:
                release_spin()
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                pos = to_logical(ev.pos)
                if mute_rect.collidepoint(pos):
                    muted = not muted
                    if muted:
                        stop_sound("spin")
                    sound_toast_text = "Звук выключен" if muted else "Звук включён"
                    sound_toast_until = now + 1.8
                elif button.hit(pos):
                    if now < button.confirm_until:
                        used_special.clear()
                        spinning = False
                        mouse_spinning = False
                        coasting = False
                        skipping = False
                        vel = 0.0
                        charge = 0.0
                        stopped = True
                        target_angle = None
                        stop_sound("spin")
                        play("reset")
                        message = "Сброс: все сектора снова доступны."
                        button.show_off = True
                        button.pressed_at = now
                        button.confirm_until = 0.0
                        banner_until = 0.0
                    else:
                        button.confirm_until = now + 1.6
                elif in_wheel(pos) and not spinning and not coasting:
                    mouse_spinning = True
                    start_spin()
            elif ev.type == pygame.MOUSEBUTTONUP and ev.button == 1:
                if mouse_spinning:
                    mouse_spinning = False
                    release_spin()

        # --- hover и курсор ------------------------------------------------- #
        mpos = to_logical(pygame.mouse.get_pos())
        button.hover = button.hit(mpos)
        hover_interactive = button.hover or mute_rect.collidepoint(mpos) or (in_wheel(mpos) and not coasting)
        want_cursor = pygame.SYSTEM_CURSOR_HAND if hover_interactive else pygame.SYSTEM_CURSOR_ARROW
        if want_cursor != current_cursor:
            try:
                pygame.mouse.set_cursor(want_cursor)
                current_cursor = want_cursor
            except Exception:
                pass

        # --- физика --------------------------------------------------------- #
        if spinning:
            charge = min(1.0, charge + CHARGE_RATE * dt)
        elif coasting:
            vel *= math.exp(-DECEL * dt)
            if target_angle is None:
                angle += vel * dt
            if vel < STOP_VEL and target_angle is None:
                raw_idx = sector_at(angle)
                final_idx = resolve_fall(raw_idx, used_special)
                if final_idx != raw_idx:
                    skipping = True
                    target_angle = next_stop_angle(angle, final_idx)
                else:
                    target_angle = next_stop_angle(angle, raw_idx)
            if target_angle is not None:
                remaining = (target_angle - angle) % 360.0
                if remaining > 350.0:
                    remaining = 0.0
                if skipping:
                    max_step = 1.2 * SECTOR_ANGLE
                    smooth_cap = vel * dt * 2.0 + 1.5
                    if remaining > 2.0:
                        step = max(SKIP_VEL * (remaining / 40.0), 6.0) * dt
                    else:
                        step = remaining
                    step = max(0.0, min(step, smooth_cap, max_step, remaining))
                    angle += step
                    remaining = (target_angle - angle) % 360.0
                    if remaining > 350.0:
                        remaining = 0.0
                else:
                    max_step = 1.2 * SECTOR_ANGLE
                    step = remaining * (1.0 - math.exp(-4.2 * dt))
                    step = max(0.0, min(max(step, remaining * 0.02), max_step))
                    angle += step
                if remaining < 0.25:
                    angle = target_angle
                    vel = 0.0
                    coasting = False
                    skipping = False
                    stopped = True
                    final_idx = sector_at(angle)
                    name = SECTORS[final_idx]
                    stop_sound("spin")
                    banner_text = name
                    banner_until = now + 2.2
                    if name == "БАНКРОТ":
                        message = "Выпало: БАНКРОТ!"
                        banner_color = (255, 110, 95)
                        flash_color = (210, 30, 30)
                        flash_until = now + 0.55
                        shake_until = now + 0.40
                        play("bankrupt")
                    elif name in SPECIAL:
                        if name not in used_special:
                            used_special.add(name)
                            message = "Выпало: особый сектор %s!" % name
                        else:
                            message = "Выпало: %s." % name
                        banner_color = (255, 224, 100)
                        flash_color = (255, 210, 80)
                        flash_until = now + 0.40
                        confetti.burst(WHEEL_POS[0], WHEEL_POS[1], count=80)
                        play("special")
                    else:
                        message = "Выпало: %s." % name
                        banner_color = (240, 248, 255)
                        play("ding")

        # тиканье при пересечении границы сектора (не чаще ~7 раз/с)
        if coasting and SOUND_OK and not muted:
            cur_tick = int(angle / SECTOR_ANGLE)
            if cur_tick != last_sector_tick and now - tick_time > 0.14:
                last_sector_tick = cur_tick
                tick_time = now
                play("tick")

        confetti.update(dt)

        # --- отрисовка ------------------------------------------------------ #
        if img_fon:
            screen.blit(img_fon, (0, 0))
        else:
            screen.fill((16, 22, 42))

        shake_x = shake_y = 0
        if now < shake_until:
            amp = int(8 * ((shake_until - now) / 0.40))
            shake_x = random.randint(-amp, amp)
            shake_y = random.randint(-amp, amp)

        # барабан (без лишнего smoothscale каждый кадр)
        if img_wheel:
            rot = pygame.transform.rotozoom(img_wheel, -angle, 1.0)
            rrect = rot.get_rect(center=(WHEEL_POS[0] + shake_x, WHEEL_POS[1] + shake_y))
            screen.blit(rot, rrect)
            if DEBUG_MARK:
                mx = WHEEL_POS[0] - WHEEL_R * 0.97
                my = WHEEL_POS[1]
                pygame.draw.circle(screen, (255, 240, 180), (int(mx), int(my)), 7)

        # стрелка слева сбоку, остриём к барабану
        if img_arrow:
            arect = img_arrow.get_rect()
            arect.right = WHEEL_POS[0] - WHEEL_R - ARROW_GAP + shake_x
            arect.centery = WHEEL_POS[1] + shake_y
            screen.blit(img_arrow, arect)

        # кнопка «СБРОС» справа сбоку
        if button.show_off and now - button.pressed_at > 1.0:
            button.show_off = False
        button.draw(screen, used_special, img_lever_off, img_lever_on, now)

        # верхняя полупрозрачная плашка (строго по ширине самого длинного сообщения, чуть левее центра)
        bar = pygame.Rect((SCREEN_W - _bar_w) // 2 - 22, 68, _bar_w, 50)
        bar_surf = pygame.Surface(bar.size, pygame.SRCALPHA)
        pygame.draw.rect(bar_surf, (18, 24, 44, 215), bar_surf.get_rect(), border_radius=14)
        pygame.draw.rect(bar_surf, (255, 224, 140, 130), bar_surf.get_rect(), width=1, border_radius=14)
        screen.blit(bar_surf, bar.topleft)
        status = f_status.render(message, True, (255, 255, 255))
        screen.blit(status, status.get_rect(center=bar.center))

        # иконка колокольчика (звук вкл/выкл) в самом правом верхнем углу
        draw_bell_icon(screen, mute_rect, muted=muted, hover=mute_rect.collidepoint(mpos))
        if now < sound_toast_until and sound_toast_text:
            rem = sound_toast_until - now
            t_alpha = int(255 * min(1.0, rem / 0.45))
            t_surf = f_small.render(sound_toast_text, True, (255, 240, 200))
            t_box = pygame.Surface((t_surf.get_width() + 20, t_surf.get_height() + 10), pygame.SRCALPHA)
            pygame.draw.rect(t_box, (18, 24, 44, int(t_alpha * 0.85)), t_box.get_rect(), border_radius=8)
            pygame.draw.rect(t_box, (255, 224, 140, int(t_alpha * 0.6)), t_box.get_rect(), width=1, border_radius=8)
            t_surf.set_alpha(t_alpha)
            t_box.blit(t_surf, (10, 5))
            t_rect = t_box.get_rect(topright=(mute_rect.right, mute_rect.bottom + 8))
            screen.blit(t_box, t_rect)

        # шкала силы раскрутки (во время удержания ПРОБЕЛа / ЛКМ)
        if spinning:
            draw_power_bar(screen, charge)
            pwr_lbl = f_small.render("Сила: %d%%" % int(round(charge * 100)), True, (240, 235, 210))
            screen.blit(pwr_lbl, (36, SCREEN_H - 96))

        # конфетти и короткая вспышка экрана
        confetti.draw(screen)
        if flash_color and now < flash_until:
            frac = (flash_until - now) / 0.55
            alpha = int(max(0, min(110, 110 * frac)))
            fl = pygame.Surface((SCREEN_W, SCREEN_H), pygame.SRCALPHA)
            fl.fill((*flash_color, alpha))
            screen.blit(fl, (0, 0))

        # всплывающий баннер результата
        if now < banner_until and banner_text:
            rem = banner_until - now
            alpha = int(255 * min(1.0, rem / 0.55))
            b_surf = f_banner.render(banner_text, True, banner_color)
            pad_x, pad_y = 32, 14
            box = pygame.Surface((b_surf.get_width() + pad_x * 2, b_surf.get_height() + pad_y * 2), pygame.SRCALPHA)
            pygame.draw.rect(box, (14, 18, 34, int(alpha * 0.85)), box.get_rect(), border_radius=18)
            pygame.draw.rect(box, (*banner_color, int(alpha * 0.9)), box.get_rect(), width=3, border_radius=18)
            b_surf.set_alpha(alpha)
            box.blit(b_surf, (pad_x, pad_y))
            screen.blit(box, box.get_rect(center=WHEEL_POS))

        # список использованных особых секторов — под «особых осталось» справа с отступом
        if used_special:
            ordered = sorted(used_special, key=lambda s: SECTORS.index(s) if s in SECTORS else 99)
            cx = button.rect.centerx
            max_line_w = min((SCREEN_W - cx - 10) * 2, (cx - (WHEEL_POS[0] + WHEEL_R + 18)) * 2)
            max_line_w = max(160, max_line_w)
            lines = []
            cur_line = "Уже выпали:"
            for item in ordered:
                sep = " " if cur_line.endswith(":") else ", "
                cand = cur_line + sep + item
                if f_small.render(cand, True, (242, 200, 120)).get_width() <= max_line_w:
                    cur_line = cand
                else:
                    lines.append(cur_line)
                    cur_line = item
            lines.append(cur_line)
            y_pos = button.rect.bottom + 102
            for ln in lines:
                mark = f_small.render(ln, True, (242, 200, 120))
                screen.blit(mark, mark.get_rect(center=(cx, y_pos)))
                y_pos += mark.get_height() + 4

        # подсказка внизу (показывается при старте 6 с или по клавише H)
        if now < hint_until:
            hint = f_hint.render(
                "ПРОБЕЛ / ЛКМ по колесу — крутить · двойной клик «СБРОС» — вернуть сектора · "
                "M — звук · P — полный экран · H — подсказка",
                True, (230, 230, 230),
            )
            screen.blit(hint, hint.get_rect(center=(SCREEN_W // 2, SCREEN_H - 18)))

        # вывод в окно с сохранением пропорций (letterboxing)
        dw, dh = display.get_size()
        if (dw, dh) == (SCREEN_W, SCREEN_H):
            display.blit(screen, (0, 0))
        else:
            _, ox, oy, tw, th = get_viewport(dw, dh)
            display.fill((0, 0, 0))
            display.blit(pygame.transform.smoothscale(screen, (tw, th)), (ox, oy))
        pygame.display.flip()

    pygame.quit()
    sys.exit(0)


if __name__ == "__main__":
    main()