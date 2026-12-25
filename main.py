# -*- coding: utf-8 -*-
"""Поле Чудес — барабан.

Windows 10/11, Python + pygame.
Управление:
  — удерживайте ПРОБЕЛ: барабан раскручивается (чем дольше держите, тем сильнее);
  — отпустите ПРОБЕЛ: барабан плавно тормозит и останавливается на секторе;
  — кнопка «СБРОС» справа сбоку: все особые сектора снова доступны (и останавливает крутку).

Особые сектора (выпадают только один раз до сброса):
  ПЛЮС, ШАНС, ПРИЗ, МИЛЛИОН, ЗВОНОК ДРУГУ
Если такой сектор уже выпал и снова оказывается под стрелкой — барабан
докручивается дальше на 1 или 2 сектора.

Порядок 18 секторов — как в задании, по часовой стрелке:
  ПЛЮС, 5, 10, ШАНС, 5, 20, ПРИЗ, 10, 25, БАНКРОТ,
  5, 15, МИЛЛИОН, 10, 5, ЗВОНОК ДРУГУ, 15, 20
"""

import math
import os
import random
import sys

import pygame

# --------------------------------------------------------------------------- #
#  Конфигурация
# --------------------------------------------------------------------------- #
SCREEN_W, SCREEN_H = 1280, 720
FPS = 60

WHEEL_POS = (640, 402)      # центр барабана на экране
WHEEL_R = 308               # радиус отрисовки барабана
ARROW_GAP = 10              # зазор между остриём стрелки и ободом барабана

SECTOR_ANGLE = 360.0 / 18   # 20 градусов на сектор
ANGLE_ADJ = 0.0             # калибровка: подправить, если стрелка «смотрит» не на тот сектор
SECTORS = [
    "5", "10", "ШАНС", "5", "20", "ПРИЗ", "10", "25", "БАНКРОТ",
    "5", "15", "МИЛЛИОН", "10", "5", "ЗВОНОК ДРУГУ", "15", "20", "ПЛЮС",
]
SPECIAL = {"ПЛЮС", "ШАНС", "ПРИЗ", "МИЛЛИОН", "ЗВОНОК ДРУГУ"}

ACCEL = 520.0       # разгон, град/с^2 (пока удерживается ПРОБЕЛ) — мягче
MAX_VEL = 1150.0     # потолок скорости, град/с — ниже, чтобы выбег не был резким
DECEL = 0.55         # плавное торможение после отпускания, 1/с — МЕДЛЕННЕЕ (было 2.4)
STOP_VEL = 26.0      # порог, ниже которого дотягиваем ровно до центра сектора — ниже
SKIP_VEL = 150.0     # скорость короткой «докрутки» на 1-2 сектора — мягче

ASSETS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "assets")
FONT_HINT = ["segoeui", "arial", "verdana", "tahoma", "calibri"]


# --------------------------------------------------------------------------- #
#  Звуки (генерируются wav-файлы стандартной библиотекой, без numpy)
# --------------------------------------------------------------------------- #
def ensure_sounds():
    """Создаёт assets/sounds/*.wav при первом запуске. Возвращает True, если звук готов."""
    try:
        import wave
        import struct
        import array
    except ImportError:
        return False

    out_dir = os.path.join(ASSETS, "sounds")
    os.makedirs(out_dir, exist_ok=True)

    SR = 44100

    def tone(freq, dur, vol=0.5, decay=True, vibrato=0.0):
        n = int(SR * dur)
        samples = array.array("h")
        for i in range(n):
            t = i / SR
            f = freq * (1.0 + vibrato * math.sin(2 * math.pi * 5.0 * t))
            env = (1.0 - t / dur) if decay else 1.0
            v = vol * env * math.sin(2 * math.pi * f * t)
            samples.append(int(max(-32767, min(32767, v * 32767))))
        return samples

    def click(dur=0.05, vol=0.7):
        n = int(SR * dur)
        samples = array.array("h")
        half = n // 2
        for i in range(n):
            t = i / SR
            env = 1.0 - t / dur
            v = vol * env * (1.0 if i < half else -1.0) * math.sin(2 * math.pi * 1800.0 * t)
            samples.append(int(max(-32767, min(32767, v * 32767))))
        return samples

    def write(name, samples, sr=SR):
        path = os.path.join(out_dir, name)
        if os.path.exists(path):
            return path
        with wave.open(path, "w") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sr)
            w.writeframes(samples.tobytes())
        return path

    files = {}
    try:
        # Жужжание вращения: низкий тон 95-55 Гц с вибрато, 2 с, зацикливается.
        spin = array.array("h")
        n = int(SR * 2.0)
        for i in range(n):
            t = i / SR
            f = 95.0 - 40.0 * (t / 2.0)
            v = 0.34 * math.sin(2 * math.pi * f * t) + 0.10 * math.sin(2 * math.pi * f * 2.01 * t)
            v *= 1.0 - 0.9 * (t / 2.0) * 0.0  # ровный уровень
            spin.append(int(max(-32767, min(32767, v * 32767))))
        files["spin"] = write("spin.wav", spin)
        files["tick"] = write("tick.wav", click(0.045, 0.55))
        # Звон остановки: три затухающих тона.
        ding = array.array("h")
        for i in range(int(SR * 0.9)):
            t = i / SR
            env = math.exp(-6.0 * t)
            v = env * (0.5 * math.sin(2 * math.pi * 880.0 * t)
                       + 0.32 * math.sin(2 * math.pi * 1318.5 * t)
                       + 0.22 * math.sin(2 * math.pi * 1760.0 * t))
            ding.append(int(max(-32767, min(32767, v * 32767))))
        files["ding"] = write("ding.wav", ding)
        # Сброс: два щелчка.
        r = array.array("h")
        r += click(0.05, 0.6)
        pad = array.array("h", [0] * int(SR * 0.08))
        r += pad
        r += click(0.06, 0.7)
        files["reset"] = write("reset.wav", r)
    except Exception:
        return False
    return files


# --------------------------------------------------------------------------- #
#  Шрифты с кириллицей (на Windows берём системный TTF)
# --------------------------------------------------------------------------- #
def load_font(size, bold=False):
    for name in FONT_HINT:
        for cand in (name, name + ".ttf"):
            try:
                f = pygame.font.SysFont(cand, size, bold=bold)
                if f and f.get_height():
                    return f
            except Exception:
                pass
    for root in (r"C:\Windows\Fonts", "/usr/share/fonts"):
        try:
            for fn in os.listdir(root):
                if fn.lower().endswith(".ttf"):
                    try:
                        f = pygame.font.Font(os.path.join(root, fn), size)
                        return f
                    except Exception:
                        pass
        except Exception:
            pass
    return pygame.font.Font(None, size)


# --------------------------------------------------------------------------- #
#  Геометрия барабана
# --------------------------------------------------------------------------- #
def sector_at(angle):
    """Индекс сектора, на который сейчас указывает стрелка (слева, по центру дуги)."""
    a = (-90.0 - angle + ANGLE_ADJ) % 360.0
    return int(math.floor(a / SECTOR_ANGLE)) % 18


def angle_of_sector(idx):
    """Угол поворота барабана, при котором сектор idx стоит ровно под стрелкой."""
    want = (idx * SECTOR_ANGLE + SECTOR_ANGLE / 2.0) % 360.0
    base = (ANGLE_ADJ - 90.0 - want) % 360.0
    return base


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

    Вращение вперёд = рост angle = индекс сектора под стрелкой УМЕНЬШАЕТСЯ
    (sector_at(0)=13 «5», sector_at(20)=12 «10»), поэтому шаг «вперёд» — это минус.
    """
    seen = set()
    cur = idx
    guard = 0
    while guard < 40:
        name = SECTORS[cur]
        if name in SPECIAL and name in used_special:
            seen.add(cur)
            cur = (cur - random.randint(1, 2)) % 18
            guard += 1
            continue
        if cur in seen:  # защита от зацикливания: идём вперёд по ходу до свободного
            cur = (cur - 1) % 18
            guard += 1
            continue
        return cur
    return cur


# --------------------------------------------------------------------------- #
#  Кнопка «СБРОС» (справа сбоку)
# --------------------------------------------------------------------------- #
class ResetButton:
    def __init__(self, x, y, w, h, font_big, font_small):
        self.rect = pygame.Rect(x, y, w, h)
        self.font_big = font_big
        self.font_small = font_small
        self.hover = False

    def hit(self, pos):
        return self.rect.collidepoint(pos)

    def draw(self, surf, used_special, img=None):
        if img:
            surf.blit(img, self.rect)
            if self.hover:
                glow = pygame.Surface(self.rect.size, pygame.SRCALPHA)
                glow.fill((255, 232, 140, 100))
                surf.blit(glow, self.rect)
                bigger = pygame.transform.smoothscale(img, (int(self.rect.w * 1.06), int(self.rect.h * 1.06)))
                brect = bigger.get_rect(center=self.rect.center)
                surf.blit(bigger, brect)
            plate = pygame.Surface((self.rect.w, 104), pygame.SRCALPHA)
            plate.fill((8, 12, 24, 165))
            surf.blit(plate, (self.rect.x, self.rect.centery - 52))
            pygame.draw.rect(surf, (255, 224, 160), self.rect, width=3, border_radius=16)
        else:
            color = (214, 64, 50) if not self.hover else (242, 92, 78)
            pygame.draw.rect(surf, color, self.rect, border_radius=18)
            pygame.draw.rect(surf, (255, 232, 200), self.rect, width=3, border_radius=18)
        label = self.font_big.render("СБРОС", True, (255, 255, 255))
        lrect = label.get_rect(center=(self.rect.centerx, self.rect.centery - 14))
        surf.blit(label, lrect)
        hint = self.font_small.render("вернуть все сектора", True, (255, 242, 220))
        surf.blit(hint, hint.get_rect(center=(self.rect.centerx, self.rect.centery + 26)))
        # счётчик использованных особых секторов
        n = len(used_special)
        tag = self.font_small.render("особых осталось: %d" % (5 - n), True, (255, 255, 255))
        surf.blit(tag, tag.get_rect(center=(self.rect.centerx, self.rect.bottom + 22)))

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
    pygame.display.set_caption("Поле Чудес — барабан")
    screen = pygame.Surface((SCREEN_W, SCREEN_H)).convert_alpha()
    clock = pygame.time.Clock()

    def to_logical(pos):
        """Координаты мыши (пиксели реального окна) → логические 1280×720."""
        dw, dh = display.get_size()
        if dw == SCREEN_W and dh == SCREEN_H:
            return pos
        return (pos[0] * SCREEN_W / dw, pos[1] * SCREEN_H / dh)

    f_title = load_font(46, bold=True)
    f_status = load_font(30, bold=True)
    f_hint = load_font(22)
    f_small = load_font(18)

    # --- картинки ----------------------------------------------------------- #
    def load_img(name, max_w=None, max_h=None):
        path = os.path.join(ASSETS, name)
        img = pygame.image.load(path).convert_alpha()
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

    img_fon = load_img("fon.png", max_w=SCREEN_W)
    img_fon = pygame.transform.smoothscale(img_fon, (SCREEN_W, SCREEN_H))
    img_wheel = load_img("baraban.png", max_w=WHEEL_R * 2, max_h=WHEEL_R * 2)
    img_arrow = load_img("strelka.png", max_h=256)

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

    def play(key, loops=0):
        if SOUND_OK and key in sounds:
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

    # --- состояние ---------------------------------------------------------- #
    angle = 0.0            # накопленный угол поворота (по часовой стрелке)
    vel = 0.0              # текущая скорость, град/с
    spinning = False       # пробел удерживается
    coasting = False       # отпускаем — тормозим
    skipping = False       # докрутка на 1-2 сектора
    stopped = True         # стоим на секторе
    target_angle = None    # угол финальной остановки
    fall_idx = None        # итоговый выпавший сектор
    message = "Удерживайте ПРОБЕЛ — барабан раскрутится. Отпустите — остановится."
    used_special = set()
    last_sector_tick = -1
    tick_time = 0.0

    button = ResetButton(1106, 258, 162, 196, load_font(40, bold=True), f_small)

    # --- картинки «рычаг СБРОСА» (два положения одной картинки) ---------------- #
    # switch_off.png — ручка внизу (сброс не показан), switch_on.png — ручка вверху.
    # Используются как рычаг кнопки СБРОС справа; полноэкранный режим — только клавиша P.
    try:
        img_lever_off = pygame.image.load(os.path.join(ASSETS, "switch_off.png")).convert_alpha()
        img_lever_on = pygame.image.load(os.path.join(ASSETS, "switch_on.png")).convert_alpha()
        img_lever_off = pygame.transform.smoothscale(img_lever_off, (button.rect.w, button.rect.h))
        img_lever_on = pygame.transform.smoothscale(img_lever_on, (button.rect.w, button.rect.h))
    except Exception:
        img_lever_off = img_lever_on = None

    running = True
    while running:
        dt = min(clock.tick(FPS) / 1000.0, 0.05)

        # --- события -------------------------------------------------------- #
        for ev in pygame.event.get():
            if ev.type == pygame.QUIT:
                running = False
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_p:
                fullscreen = not fullscreen
                display = pygame.display.set_mode(
                    (0, 0) if fullscreen else (SCREEN_W, SCREEN_H),
                    pygame.FULLSCREEN if fullscreen else 0)
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_ESCAPE and fullscreen:
                fullscreen = False
                display = pygame.display.set_mode((SCREEN_W, SCREEN_H))
            elif ev.type == pygame.KEYDOWN and ev.key == pygame.K_SPACE:
                if not spinning and not coasting:
                    spinning = True
                    stopped = False
                    skipping = False
                    fall_idx = None
                    target_angle = None
                    play("spin", loops=-1)
            elif ev.type == pygame.KEYUP and ev.key == pygame.K_SPACE:
                if spinning:
                    spinning = False
                    coasting = True
                    stop_sound("spin")
            elif ev.type == pygame.MOUSEBUTTONDOWN and ev.button == 1:
                pos = to_logical(ev.pos)
                if button.hit(pos):
                    used_special.clear()
                    spinning = False
                    coasting = False
                    skipping = False
                    vel = 0.0
                    stopped = True
                    fall_idx = None
                    target_angle = None
                    stop_sound("spin")
                    play("reset")
                    message = "Сброс: все сектора снова доступны."

        # --- физика --------------------------------------------------------- #
        if spinning:
            vel = min(vel + ACCEL * dt, MAX_VEL)
            angle += vel * dt
        elif coasting:
            vel *= math.exp(-DECEL * dt)
            # пока идёт дотягивание до цели, движением управляет блок ниже (шаг),
            # coast-смещение не добавляется — иначе на стыке был бы скачок
            if target_angle is None:
                angle += vel * dt
            if vel < STOP_VEL and target_angle is None:
                raw_idx = sector_at(angle)
                final_idx = resolve_fall(raw_idx, used_special)
                if final_idx != raw_idx:
                    # «барабан крутится дальше на 1 или 2 сектора» — показываем это
                    skipping = True
                    target_angle = next_stop_angle(angle, final_idx)
                else:
                    target_angle = next_stop_angle(angle, raw_idx)
            if target_angle is not None:
                # дотягиваем ровно до центра сектора (плавно, без рывка).
                # remaining — расстояние ВПЕРЁД по ходу вращения (0..360), цель всегда впереди;
                # назад не ходим и при «перескоке» цели в кадре решения (coast-шага) не телепортируемся.
                remaining = (target_angle - angle) % 360.0
                if remaining > 350.0:
                    remaining = 0.0
                if skipping:
                    # короткая докрутка: скорость гаснет к концу; шаг неотрицательный,
                    # ограничен 1.2 сектора и плавно стыкуется с текущей скоростью —
                    # в момент включения докрутки не может быть скачка (рывок «полбарабана» невозможен).
                    max_step = 1.2 * SECTOR_ANGLE
                    smooth_cap = vel * dt * 2.0 + 1.5
                    if remaining > 2.0:
                        step = max(SKIP_VEL * (remaining / 40.0), 6.0) * dt
                    else:
                        step = remaining
                    if step > smooth_cap:
                        step = smooth_cap
                    if step > max_step:
                        step = max_step
                    if step > remaining:
                        step = remaining
                    if step < 0.0:
                        step = 0.0
                    angle += step
                    remaining = (target_angle - angle) % 360.0
                    if remaining > 350.0:
                        remaining = 0.0
                else:
                    # мягкое дотягивание: скорость строго пропорциональна остатку
                    max_step = 1.2 * SECTOR_ANGLE
                    step = remaining * (1.0 - math.exp(-4.2 * dt))
                    if step < remaining * 0.02:
                        step = remaining * 0.02
                    if step > max_step:
                        step = max_step
                    if step < 0.0:
                        step = 0.0
                    angle += step
                if remaining < 0.25:
                    # финальная фиксация строго в центре сектора; vel обнуляем,
                    # чтобы следующий кадр не добавил coast-смещение поверх цели
                    angle = target_angle
                    vel = 0.0
                    coasting = False
                    skipping = False
                    stopped = True
                    final_idx = sector_at(angle)
                    name = SECTORS[final_idx]
                    if name in SPECIAL:
                        if name not in used_special:
                            used_special.add(name)
                            message = "Выпало: %s! (особый сектор — больше не выпадет до сброса)" % name
                        else:
                            message = "Выпало: %s." % name
                    else:
                        message = "Выпало: %s." % name
                    stop_sound("spin")
                    play("ding")

        # тиканье при пересечении границы сектора (при быстром вращении — не чаще 7 раз/с)
        if (spinning or coasting) and SOUND_OK:
            cur_tick = int(angle / SECTOR_ANGLE)
            now = pygame.time.get_ticks() / 1000.0
            if cur_tick != last_sector_tick and now - tick_time > 0.14:
                last_sector_tick = cur_tick
                tick_time = now
                play("tick")

        # --- отрисовка ------------------------------------------------------ #
        screen.blit(img_fon, (0, 0))

        # барабан (вращается по часовой стрелке)
        if img_wheel:
            base = pygame.transform.smoothscale(img_wheel, (WHEEL_R * 2, WHEEL_R * 2))
            rot = pygame.transform.rotozoom(base, -angle, 1.0)
            rrect = rot.get_rect(center=WHEEL_POS)
            screen.blit(rot, rrect)
            # тонкая метка у обода слева — где «смотрит» стрелка
            mx = WHEEL_POS[0] - WHEEL_R * 0.97
            my = WHEEL_POS[1]
            pygame.draw.circle(screen, (255, 240, 180), (int(mx), int(my)), 7)

        # стрелка слева сбоку, остриём к барабану
        if img_arrow:
            arect = img_arrow.get_rect()
            arect.right = WHEEL_POS[0] - WHEEL_R - ARROW_GAP
            arect.centery = WHEEL_POS[1]
            screen.blit(img_arrow, arect)

        # кнопка «СБРОС» справа сбоку (рычаг: switch_on/off — два положения одной картинки)
        button.hover = button.hit(to_logical(pygame.mouse.get_pos()))
        button.draw(screen, used_special, img_lever_on if used_special else img_lever_off)

        # верхняя плашка
        title = f_title.render("ПОЛЕ ЧУДЕС", True, (255, 236, 180))
        screen.blit(title, (22, 14))
        bar = pygame.Rect(0, 84, SCREEN_W, 52)
        pygame.draw.rect(screen, (20, 26, 44), bar)
        status = f_status.render(message, True, (255, 255, 255))
        srect = status.get_rect(center=(SCREEN_W // 2, bar.centery))
        screen.blit(status, srect)

        # подсказка внизу (активация полного экрана — клавиша P, без пояснений в UI)
        hint = f_hint.render(
            "Удерживайте ПРОБЕЛ — раскрутить · отпустите — остановить · "
            "«СБРОС» справа — вернуть все сектора",
            True, (230, 230, 230))
        screen.blit(hint, hint.get_rect(center=(SCREEN_W // 2, SCREEN_H - 10)))

        # список использованных особых секторов (справа под кнопкой уже счётчик;
        # здесь мелко под барабаном — какие именно выпали)
        if used_special:
            names = ", ".join(sorted(used_special, key=lambda s: SECTORS.index(s) if s in SECTORS else 99))
            mark = f_small.render("Уже выпали (до сброса): %s" % names, True, (242, 200, 120))
            screen.blit(mark, mark.get_rect(center=(WHEEL_POS[0], SCREEN_H - 60)))

        if display.get_size() != (SCREEN_W, SCREEN_H):
            display.blit(pygame.transform.smoothscale(screen, display.get_size()), (0, 0))
        else:
            display.blit(screen, (0, 0))
        pygame.display.flip()

    pygame.quit()
    sys.exit(0)


if __name__ == "__main__":
    main()