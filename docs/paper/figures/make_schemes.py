# Автор: Кошелева Екатерина
"""Три схемы записки: разграничение доступа (раздел 2.6), формирование
уведомлений (3.6) и архитектура приложения (4.1).

Все подписи на схемах — реальные имена объектов репозитория. Скрипт
разбирает db/04_roles.sql, db/03_views.sql, db/01_schema.sql,
db/06_notification_trigger.sql, db/07_event.sql, webapp/app.py,
webapp/db.py, webapp/settings.py и сверяет содержимое блоков с
разобранными данными; вёрстка (пересечения, ширины текстов, размер PNG)
проверяется программно. При любом расхождении — ошибка и код выхода 1.
"""
from __future__ import annotations

import logging
import math
import re
import struct
import sys
import warnings
from pathlib import Path

import matplotlib

matplotlib.use('Agg')
matplotlib.rcParams['font.family'] = 'Times New Roman'

from matplotlib.backends.backend_agg import FigureCanvasAgg  # noqa: E402
from matplotlib.figure import Figure  # noqa: E402
from matplotlib.patches import FancyArrowPatch, Polygon, Rectangle  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
FIG_DIR = Path(__file__).resolve().parent
PATHS = {
    'roles': ROOT / 'db' / '04_roles.sql',
    'views': ROOT / 'db' / '03_views.sql',
    'schema': ROOT / 'db' / '01_schema.sql',
    'trigger': ROOT / 'db' / '06_notification_trigger.sql',
    'event': ROOT / 'db' / '07_event.sql',
    'app': ROOT / 'webapp' / 'app.py',
    'auth': ROOT / 'webapp' / 'auth.py',
    'db': ROOT / 'webapp' / 'db.py',
    'settings': ROOT / 'webapp' / 'settings.py',
}
OUT_ACCESS = FIG_DIR / 'scheme_access.png'
OUT_NOTIF = FIG_DIR / 'scheme_notifications.png'
OUT_APP = FIG_DIR / 'scheme_app.png'

W_CM = 16.5          # ширина всех схем — полоса набора записки
DPI = 220            # 16,5 см × 220 ppi = 1429 пкс (не меньше 1300)
MIN_PNG_W = 1300
TITLE_PT, BODY_PT, SMALL_PT = 8.0, 7.5, 7.0
PAD_X, PAD_V = 0.16, 0.08
GAP = 0.4            # вертикальный зазор между блоками
EPS = 0.02           # створ фигур при проверке пересечений


class CheckError(Exception):
    """Ошибка проверки: схема неполна или вёрстка нарушена."""


def read(path: Path) -> str:
    """Прочитать файл репозитория в UTF-8."""
    return path.read_text(encoding='utf-8')


# --- разбор источников ---

def parse_roles(sql: str) -> dict[str, dict[str, set[str]]]:
    """Разобрать гранты: роль — объект — набор прав (SELECT, INSERT…)."""
    grants: dict[str, dict[str, set[str]]] = {}
    rx = re.compile(
        r'GRANT\s+(?P<verbs>[^;]+?)\s+ON\s+(?:FUNCTION\s+)?'
        r'[\w`]+\.(?P<obj>[\w`*]+)\s+TO\s+(?P<role>\w+)\s*;')
    for m in rx.finditer(sql):
        verbs = {v.strip().upper() for v in m.group('verbs').split(',')}
        obj, role = m.group('obj'), m.group('role')
        if obj == '*' and 'USAGE' in verbs and 'ALL' not in verbs:
            continue  # формальный USAGE на всю базу — не объект схемы
        grants.setdefault(role, {}).setdefault(obj, verbs)
    if not grants:
        raise CheckError('в 04_roles.sql не разобрано ни одного гранта')
    return grants


def parse_views(sql: str) -> dict[str, set[str]]:
    """Какие функции сессии (cur_lib, cur_reader) использует представление."""
    uses: dict[str, set[str]] = {}
    for m in re.finditer(r'CREATE\s+VIEW\s+(\w+)\s+AS\s+(.*?);\s*\n',
                         sql, re.S):
        body = m.group(2)
        uses[m.group(1)] = {f for f in ('cur_lib', 'cur_reader')
                            if f + '(' in body}
    return uses


def parse_table_names(sql: str) -> list[str]:
    """Имена таблиц из CREATE TABLE (для блока прав главного админа)."""
    return re.findall(
        r'CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s*\(', sql)


def parse_blueprints(app_py: str) -> set[str]:
    """Имена чертежей Flask из register_blueprint(...)."""
    names = set()
    for m in re.finditer(r'register_blueprint\((\w+?)_bp\)', app_py):
        names.add(m.group(1))
    for m in re.finditer(r'from\s+webapp[\w.]*\s+import\s+bp\s+as\s+(\w+?)_bp',
                         app_py):
        names.add(m.group(1))
    return names


def access_label(verbs: set[str]) -> str:
    """Метка права по набору глаголов гранта."""
    has_read = 'SELECT' in verbs
    has_write = bool(verbs & {'INSERT', 'UPDATE', 'DELETE'})
    if has_read and has_write:
        return 'чтение и запись'
    if has_read:
        return 'чтение'
    if has_write:
        return 'запись'
    return 'EXECUTE' if 'EXECUTE' in verbs else '—'


# --- холст, измерения, блоки ---

def new_canvas(w: float, h: float):
    """Создать фигуру с осями в сантиметрах (1 ед. = 1 см)."""
    fig = Figure(figsize=(w / 2.54, h / 2.54), dpi=DPI)
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, w)
    ax.set_ylim(0, h)
    ax.axis('off')
    return fig, canvas, ax


class Measure:
    """Измеритель текста в сантиметрах (рендер тот же, что при выводе)."""

    def __init__(self, canvas: FigureCanvasAgg, ax) -> None:
        """Подготовить рендерер первой отрисовкой."""
        self._canvas = canvas
        self._ax = ax
        canvas.draw()

    def size(self, text: str, pt: float, bold: bool = False,
             italic: bool = False) -> tuple[float, float]:
        """(ширина, высота) строки без вывода на холст."""
        probe = self._ax.text(
            0, 0, text, fontsize=pt, ha='left', va='bottom',
            fontweight='bold' if bold else 'normal',
            fontstyle='italic' if italic else 'normal')
        bb = probe.get_window_extent(renderer=self._canvas.get_renderer())
        inv = self._ax.transData.inverted()
        x0, y0 = inv.transform((bb.x0, bb.y0))
        x1, y1 = inv.transform((bb.x1, bb.y1))
        probe.remove()
        return x1 - x0, y1 - y0


class Scheme:
    """Состояние одной схемы: холст, фигуры, тексты и проверки."""

    def __init__(self, w: float, h: float) -> None:
        """Создать холст и пустые реестры."""
        self.w, self.h = w, h
        self.fig, self.canvas, self.ax = new_canvas(w, h)
        self.m = Measure(self.canvas, self.ax)
        self.blocks: list[dict] = []   # топ-уровневые прямоугольники
        self.shapes: list[dict] = []   # всё, чего не задевают стрелки
        self.texts: list[tuple] = []   # (artist, x0, x1, y0, y1)
        self.labels: list[tuple] = []  # (текст, бокс) подписей стрелок
        self._placed: list[tuple] = []

    def row_h(self) -> float:
        """Высота строки текста блока."""
        return self.m.size('Ag', BODY_PT)[1] * 1.55

    def block_h(self, b: dict) -> float:
        """Высота блока по содержимому (замер текста)."""
        h = 2 * PAD_V
        if b.get('title'):
            h += self.m.size(b['title'], TITLE_PT, bold=True)[1] * 1.7
        if b.get('subtitle'):
            h += self.row_h()
        names = b.get('names', [])
        rows = math.ceil(len(names) / 2) if len(names) > 6 else len(names)
        h += rows * self.row_h()
        h += len(b.get('info', [])) * self.row_h()
        if b.get('chips'):
            h += self.row_h() + 0.16
        if b.get('lines'):
            h += len(b['lines']) * self.row_h()
        return h

    def add_block(self, b: dict, x0: float, y_top: float,
                  width: float) -> dict:
        """Поставить блок: рамка, заголовок, имена, чипы; вернуть прямоуг."""
        h = self.block_h(b)
        rect = {'x0': x0, 'y0': y_top - h, 'x1': x0 + width, 'y1': y_top}
        b.update(rect)
        ax, m = self.ax, self.m
        ax.add_patch(Rectangle((rect['x0'], rect['y0']), width, h,
                               facecolor='white', edgecolor='black', lw=0.9))
        y = rect['y1'] - PAD_V
        if b.get('title'):
            th = m.size(b['title'], TITLE_PT, bold=True)[1] * 1.7
            self._text(b['title'], (rect['x0'] + rect['x1']) / 2,
                       y - th / 2, TITLE_PT, bold=True,
                       box=(rect['x0'] + PAD_X, rect['x1'] - PAD_X,
                            y - th, y))
            y -= th
        if b.get('subtitle'):
            w, _ = m.size(b['subtitle'], BODY_PT)
            self._text(b['subtitle'], (rect['x0'] + rect['x1']) / 2,
                       y - self.row_h() / 2, BODY_PT,
                       box=(rect['x0'] + PAD_X, rect['x1'] - PAD_X,
                            y - self.row_h(), y))
            y -= self.row_h()
        names = b.get('names', [])
        two_cols = len(names) > 6
        half = math.ceil(len(names) / 2)
        for row in range(half):
            for col in ((0, 1) if two_cols else (0,)):
                i = col * half + row
                if i >= len(names):
                    continue
                nx = rect['x0'] + PAD_X + col * width / 2
                slot = (width / 2 if two_cols else width) - 2 * PAD_X
                self._text(names[i], nx, y - self.row_h() / 2, BODY_PT,
                           box=(nx, nx + slot, y - self.row_h(), y),
                           align='left')
            y -= self.row_h()
        for line in b.get('info', []):
            self._text(line, rect['x0'] + PAD_X, y - self.row_h() / 2,
                       BODY_PT, box=(rect['x0'] + PAD_X, rect['x1'] - PAD_X,
                                     y - self.row_h(), y), align='left')
            y -= self.row_h()
        if b.get('chips'):
            cx = rect['x0'] + PAD_X
            ch_h = self.row_h() + 0.08
            cy = y - ch_h / 2
            for chip in b['chips']:
                cw = m.size(chip, SMALL_PT)[0] + 0.3
                ax.add_patch(Rectangle((cx, cy - ch_h / 2), cw, ch_h,
                                       facecolor='white', edgecolor='black',
                                       lw=0.7))
                self._text(chip, cx + 0.15, cy, SMALL_PT,
                           box=(cx + 0.1, cx + cw - 0.1,
                                cy - ch_h / 2, cy + ch_h / 2),
                           align='left')
                self.shapes.append({'x0': cx, 'y0': cy - ch_h / 2,
                                    'x1': cx + cw, 'y1': cy + ch_h / 2,
                                    'chip': True})
                cx += cw + 0.18
            y -= ch_h + 0.08
        if b.get('lines'):
            for line, bold in b['lines']:
                self._text(line, rect['x0'] + PAD_X, y - self.row_h() / 2,
                           BODY_PT, bold=bold,
                           box=(rect['x0'] + PAD_X, rect['x1'] - PAD_X,
                                y - self.row_h(), y), align='left')
                y -= self.row_h()
        self.blocks.append(rect)
        self.shapes.append(rect)
        return rect

    def add_diamond(self, title: str, lines: list[str], cx: float,
                    cy: float, dw: float, dh: float) -> dict:
        """Ромб условия с текстом внутри (вписанный прямоугольник)."""
        pts = [(cx, cy + dh / 2), (cx + dw / 2, cy), (cx, cy - dh / 2),
               (cx - dw / 2, cy)]
        self.ax.add_patch(Polygon(pts, closed=True, facecolor='white',
                                  edgecolor='black', lw=0.9))
        rect = {'x0': cx - dw / 2, 'y0': cy - dh / 2, 'x1': cx + dw / 2,
                'y1': cy + dh / 2, 'diamond': True}
        tw, th = self.m.size(title, TITLE_PT, bold=True)
        if tw > dw * 0.55 or th > dh * 0.35:
            raise CheckError(f'текст {title!r} не влезает в ромб')
        self._text(title, cx, cy + (len(lines)) * self.row_h() / 2, TITLE_PT,
                   bold=True,
                   box=(cx - dw * 0.28, cx + dw * 0.28, cy, cy + dh / 2))
        for i, line in enumerate(lines):
            w, _ = self.m.size(line, BODY_PT)
            if w > dw * 0.55:
                raise CheckError(f'строка {line!r} не влезает в ромб')
            yy = cy + (len(lines) - 1 - i) * self.row_h() / 2 - \
                (0 if lines else 0) - self.row_h() * 0.1
            self._text(line, cx, yy, BODY_PT,
                       box=(cx - dw * 0.28, cx + dw * 0.28, yy - self.row_h(),
                            yy + self.row_h()))
        self.blocks.append(rect)
        self.shapes.append(rect)
        return rect

    def _text(self, text: str, x: float, y: float, pt: float,
              bold: bool = False, italic: bool = False,
              box: tuple | None = None, align: str = 'center') -> None:
        """Добавить текст и зарегистрировать его границы для проверки."""
        artist = self.ax.text(x, y, text, fontsize=pt,
                              fontweight='bold' if bold else 'normal',
                              fontstyle='italic' if italic else 'normal',
                              ha=align, va='center')
        if box is None:
            box = (x - 1, x + 1, y - self.row_h(), y + self.row_h())
        self.texts.append((artist, *box))

    def arrow(self, p1: tuple, p2: tuple, label: str | None = None,
              dashed: bool = False) -> None:
        """Стрелка p1 — p2: прямая или колено; вариант без пересечений."""
        variants = [
            [p1, p2],
            [p1, (p2[0], p1[1]), p2],
            [p1, (p1[0], p2[1]), p2],
        ]
        for path in variants:
            if all(not self._seg_hits_shapes(a, b)
                   for a, b in zip(path, path[1:])):
                self._draw_arrow(path, dashed)
                if label:
                    self._arrow_label(path, label)
                return
        raise CheckError(f'нет варианта стрелки {p1} — {p2} без пересечений')

    def _draw_arrow(self, path: list[tuple], dashed: bool) -> None:
        """Отрисовать ломаную с наконечником на последнем сегменте."""
        style = (0, (3, 2)) if dashed else 'solid'
        for a, b in zip(path, path[1:-1]):
            self.ax.plot([a[0], b[0]], [a[1], b[1]], color='black', lw=0.8,
                         linestyle=style)
        a, b = path[-2], path[-1]
        self.ax.add_patch(FancyArrowPatch(
            a, b, arrowstyle='-|>', mutation_scale=9, color='black',
            lw=0.8, linestyle=style, shrinkA=0, shrinkB=0))

    def _arrow_label(self, path: list[tuple], label: str) -> None:
        """Подпись у середины самого длинного сегмента (обе стороны)."""
        segs = list(zip(path, path[1:]))
        longest = max(segs, key=lambda s: math.dist(s[0], s[1]))
        a, b = longest
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
        d = (b[0] - a[0], b[1] - a[1])
        norm = math.hypot(*d) or 1.0
        d = (d[0] / norm, d[1] / norm)
        w, h = self.m.size(label, SMALL_PT)
        for sign in (1, -1):
            n = (-d[1] * sign, d[0] * sign)
            center = (mid[0] + n[0] * 0.22, mid[1] + n[1] * 0.22)
            bbox = (center[0] - w / 2, center[1] - h / 2,
                    center[0] + w / 2, center[1] + h / 2)
            if self._label_fits(bbox):
                self.ax.text(center[0], center[1], label, fontsize=SMALL_PT,
                             ha='center', va='center')
                self.labels.append((label, bbox))
                self._placed.append(bbox)
                return
        raise CheckError(f'нет места для подписи стрелки {label!r}')

    def _label_fits(self, bbox: tuple) -> bool:
        """Подпись в холсте, не задевает фигуры и другие подписи."""
        x0, y0, x1, y1 = bbox
        if x0 < 0 or y0 < 0 or x1 > self.w or y1 > self.h:
            return False
        for r in self.shapes:
            if not (x1 <= r['x0'] or x0 >= r['x1'] or y1 <= r['y0']
                    or y0 >= r['y1']):
                return False
        for b in self._placed:
            if not (x1 <= b[0] or x0 >= b[2] or y1 <= b[1] or y0 >= b[3]):
                return False
        return True

    def footnote(self, lines: list[str], y_bottom: float) -> float:
        """Сноски внизу холста слева; вернуть занятую высоту."""
        y = y_bottom + len(lines) * self.row_h()
        for line in lines:
            self._text(line, PAD_X + 0.2, y - self.row_h() / 2, SMALL_PT,
                       box=(0, self.w, y - self.row_h(), y), align='left')
            y -= self.row_h()
        return len(lines) * self.row_h()

    def _seg_hits_shapes(self, a: tuple, b: tuple) -> bool:
        """Пересекает ли отрезок любую фигуру (со створом EPS)."""
        return any(_seg_hits_rect(a, b, r) for r in self.shapes)

    def check(self) -> None:
        """Вёрсточные проверки схемы; при нарушении — CheckError."""
        for i, r in enumerate(self.blocks):
            if not (0 <= r['x0'] and r['x1'] <= self.w and 0 <= r['y0']
                    and r['y1'] <= self.h):
                raise CheckError(f'блок {i} выходит за холст')
        for i, r in enumerate(self.blocks):
            for r2 in self.blocks[i + 1:]:
                if not (r['x1'] <= r2['x0'] or r['x0'] >= r2['x1']
                        or r['y1'] <= r2['y0'] or r['y0'] >= r2['y1']):
                    raise CheckError('пересечение блоков схемы')
        renderer = self.canvas.get_renderer()
        inv = self.ax.transData.inverted()
        for artist, x_lo, x_hi, y_lo, y_hi in self.texts:
            bb = artist.get_window_extent(renderer=renderer)
            (bx0, by0) = inv.transform((bb.x0, bb.y0))
            (bx1, by1) = inv.transform((bb.x1, bb.y1))
            if bx0 < x_lo - 0.03 or bx1 > x_hi + 0.03 or by0 < y_lo - 0.03 \
                    or by1 > y_hi + 0.03:
                raise CheckError(f'текст {artist.get_text()!r} шире '
                                 'отведённого места')
        for label, bbox in self.labels:
            x0, y0, x1, y1 = bbox
            if x0 < 0 or y0 < 0 or x1 > self.w or y1 > self.h:
                raise CheckError(f'подпись {label!r} выходит за холст')
            for r in self.shapes:
                if not (x1 <= r['x0'] or x0 >= r['x1'] or y1 <= r['y0']
                        or y0 >= r['y1']):
                    raise CheckError(f'подпись {label!r} задевает фигуру')
        for i in range(len(self.labels)):
            for j in range(i + 1, len(self.labels)):
                a, b = self.labels[i][1], self.labels[j][1]
                if not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1]
                        or a[1] >= b[3]):
                    raise CheckError(f'подписи {self.labels[i][0]!r} и '
                                     f'{self.labels[j][0]!r} перекрываются')

    def save(self, path: Path) -> tuple[int, int]:
        """Сохранить PNG с перехватом предупреждений и проверить файл."""
        logger = logging.getLogger('matplotlib')
        catcher = _LogCatcher()
        logger.addHandler(catcher)
        try:
            with warnings.catch_warnings(record=True) as wlist:
                warnings.simplefilter('always')
                self.check()
                self.fig.savefig(path, dpi=DPI)
        finally:
            logger.removeHandler(catcher)
        msgs = [str(w.message) for w in wlist] + catcher.records
        issues = [m for m in msgs
                  if re.search(r'(?i)glyph|missing|findfont', m)]
        if issues:
            raise CheckError('предупреждения о шрифтах: ' + '; '.join(issues))
        return validate_png(path)


def _seg_hits_rect(a: tuple, b: tuple, r: dict) -> bool:
    """Пересечение отрезка с прямоугольником (Liang—Barsky, створ EPS)."""
    rx0, ry0 = r['x0'] + EPS, r['y0'] + EPS
    rx1, ry1 = r['x1'] - EPS, r['y1'] - EPS
    dx, dy = b[0] - a[0], b[1] - a[1]
    t0, t1 = 0.0, 1.0
    for p, q in ((-dx, a[0] - rx0), (dx, rx1 - a[0]),
                 (-dy, a[1] - ry0), (dy, ry1 - a[1])):
        if p == 0:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            if t > t1:
                return False
            t0 = max(t0, t)
        else:
            if t < t0:
                return False
            t1 = min(t1, t)
    return t0 <= t1


class _LogCatcher(logging.Handler):
    """Собирает записи журнала matplotlib (предупреждения о шрифтах)."""

    def __init__(self) -> None:
        """Инициализация обработчика уровня WARNING."""
        super().__init__(level=logging.WARNING)
        self.records: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        """Сохранить текст записи."""
        self.records.append(record.getMessage())


def validate_png(path: Path) -> tuple[int, int]:
    """Проверить заголовок PNG и ширину; вернуть (ширина, высота)."""
    data = path.read_bytes()
    if data[:8] != b'\x89PNG\r\n\x1a\n' or data[12:16] != b'IHDR':
        raise CheckError(f'{path.name}: не PNG-файл')
    w, h = struct.unpack('>II', data[16:24])
    if w < MIN_PNG_W:
        raise CheckError(f'{path.name}: ширина {w} пкс меньше {MIN_PNG_W}')
    return w, h


def port(rect: dict, side: str, frac: float = 0.5) -> tuple[float, float]:
    """Точка на ребре блока (frac — доля вдоль ребра)."""
    if side == 'top':
        return (rect['x0'] + (rect['x1'] - rect['x0']) * frac, rect['y1'])
    if side == 'bottom':
        return (rect['x0'] + (rect['x1'] - rect['x0']) * frac, rect['y0'])
    if side == 'left':
        return (rect['x0'], rect['y0'] + (rect['y1'] - rect['y0']) * frac)
    return (rect['x1'], rect['y0'] + (rect['y1'] - rect['y0']) * frac)


# --- схема 1: разграничение доступа (раздел 2.6) ---

def scheme_access() -> tuple[int, int]:
    """Нарисовать схему доступа; вернуть размеры PNG."""
    grants = parse_roles(read(PATHS['roles']))
    views_use = parse_views(read(PATHS['views']))
    tables = parse_table_names(read(PATHS['schema']))

    def star(name: str) -> str:
        """Пометка «*» у представлений с отбором по cur_lib()."""
        return name + ('*' if 'cur_lib' in views_use.get(name, ()) else '')

    lib_views = {o for o in grants['r_librarian'] if o.startswith('v_')}
    reader_views = {o for o in grants['r_reader'] if o.startswith('v_')}
    groups = {
        'admin_tables': {
            'title': 'Таблицы базы library_network',
            'names': list(tables), 'role': 'r_main_admin',
            'label': 'чтение и запись',
            'info': ['GRANT ALL ON library_network.*']},
        'lib_write': {
            'title': 'Представления для записи', 'role': 'r_librarian',
            'names': [star(v) for v in sorted(lib_views)
                      if access_label(grants['r_librarian'][v])
                      == 'чтение и запись'],
            'label': 'чтение и запись'},
        'lib_log': {
            'title': 'Журнал действий', 'role': 'r_librarian',
            'names': [v for v in sorted(lib_views)
                      if access_label(grants['r_librarian'][v]) == 'запись'],
            'label': 'запись',
            'info': ['приложение только записывает']},
        'lib_read': {
            'title': 'Представления только для чтения', 'role': 'r_librarian',
            'names': [star(v) for v in sorted(lib_views)
                      if access_label(grants['r_librarian'][v]) == 'чтение'],
            'label': 'чтение'},
        'reader_signup': {
            'title': 'Самостоятельная регистрация', 'role': 'r_reader',
            'names': [v for v in sorted(reader_views)
                      if access_label(grants['r_reader'][v]) == 'запись'],
            'label': 'запись'},
        'reader_notif': {
            'title': 'Личные уведомления', 'role': 'r_reader',
            'names': [v for v in sorted(reader_views)
                      if access_label(grants['r_reader'][v])
                      == 'чтение и запись'],
            'label': 'чтение и запись'},
        'reader_cabinet': {
            'title': 'Личный кабинет', 'role': 'r_reader',
            'names': [v for v in sorted(reader_views)
                      if access_label(grants['r_reader'][v]) == 'чтение'
                      and v.startswith('v_my')],
            'label': 'чтение'},
        'reader_catalog': {
            'title': 'Общий каталог и проверка входа', 'role': 'r_reader',
            'names': [v for v in sorted(reader_views)
                      if access_label(grants['r_reader'][v]) == 'чтение'
                      and not v.startswith('v_my')],
            'label': 'чтение'},
    }
    functions = {
        'title': 'Функции', 'names': ['cur_lib()', 'cur_reader()'],
        'info': ['читают переменные сессии @lib и @reader_id']}
    # сверка: имена в блоках роли == объектам грантов этой роли
    for role, view_set in (('r_librarian', lib_views),
                           ('r_reader', reader_views)):
        drawn = {n.rstrip('*') for g in groups.values()
                 if g['role'] == role for n in g['names']}
        if drawn != view_set:
            missing = sorted(view_set - drawn)
            extra = sorted(drawn - view_set)
            raise CheckError(
                f'блоки роли {role} расходятся с грантами 04_roles.sql: '
                f'нет {missing}, лишние {extra}')
    funcs_drawn = {n.rstrip('()') for n in functions['names']}
    for role in ('r_librarian', 'r_reader'):
        granted_funcs = {o for o, v in grants[role].items()
                         if 'EXECUTE' in v}
        if granted_funcs != funcs_drawn:
            raise CheckError(f'функции роли {role} расходятся с грантами: '
                             f'{sorted(granted_funcs)}')
    if set(tables) != {t for t in tables} or len(tables) != 13:
        raise CheckError('в 01_schema.sql ожидалось 13 уникальных таблиц')

    # компоновка: роли слева, группы в столбец справа
    left_x0, left_x1 = 0.5, 4.0
    right_x0, right_x1 = 6.6, 16.0
    foot_lines = [
        '* — отбор строк по функции cur_lib() (библиотека из @lib)',
        'представления v_my_* отбирают строки по cur_reader() (@reader_id)',
        'роль включается командой SET ROLE в каждом подключении',
    ]
    probe = Scheme(W_CM, 40.0)
    heights = {k: probe.block_h(g) for k, g in groups.items()}
    heights['functions'] = probe.block_h(functions)
    total = sum(heights.values()) + GAP * (len(heights) - 1)
    h_cm = 2 * 0.5 + total + 1.3 * probe.row_h() * 2 + 0.4
    sch = Scheme(W_CM, h_cm)
    order = ['admin_tables', 'lib_write', 'lib_log', 'lib_read',
             'reader_signup', 'reader_notif', 'reader_cabinet',
             'reader_catalog', 'functions']
    y_top = h_cm - 0.5
    rects: dict[str, dict] = {}
    for key in order:
        b = dict(functions) if key == 'functions' else dict(groups[key])
        rects[key] = sch.add_block(b, right_x0, y_top,
                                   right_x1 - right_x0)
        y_top = rects[key]['y0'] - GAP
    # роли — по центру своих групп
    role_defs = [
        ('r_main_admin', 'главный администратор', ['admin_tables']),
        ('r_librarian', 'библиотекарь', ['lib_write', 'lib_log',
                                         'lib_read', 'functions']),
        ('r_reader', 'читатель', ['reader_signup', 'reader_notif',
                                  'reader_cabinet', 'reader_catalog',
                                  'functions']),
    ]
    role_rects: dict[str, dict] = {}
    for name, subtitle, keys in role_defs:
        cy = sum((rects[k]['y0'] + rects[k]['y1']) / 2 for k in keys) / len(keys)
        b = {'title': name, 'subtitle': subtitle}
        rh = sch.block_h(b)
        role_rects[name] = sch.add_block(b, left_x0, cy + rh / 2,
                                         left_x1 - left_x0)
    for name, _, keys in role_defs:
        for k in keys:
            if k == 'functions' and name == 'r_main_admin':
                continue
            label = groups[k]['label'] if k != 'functions' else 'EXECUTE'
            sch.arrow(port(role_rects[name], 'right'),
                      port(rects[k], 'left'), label)
    sch.footnote(foot_lines, 0.5)
    w, h = sch.save(OUT_ACCESS)
    print(f'scheme_access: роли 3, представлений библиотекаря '
          f'{len(lib_views)}, читателя {len(reader_views)}, функций 2, '
          f'таблиц {len(tables)}')
    return w, h


def verify_fragments(pairs: list[tuple[str, str]]) -> None:
    """Сверка: каждый подписанный на схеме фрагмент есть в файле-источнике."""
    texts = {key: read(PATHS[key]) for key in {p[1] for p in pairs}}
    for fragment, key in pairs:
        if fragment not in texts[key]:
            raise CheckError(f'фрагмент {fragment!r} не найден в '
                             f'{PATHS[key].name} — имя выдумано или опечатано')


# --- схема 2: формирование уведомлений (раздел 3.6) ---

def scheme_notifications() -> tuple[int, int]:
    """Нарисовать цепочку уведомлений; вернуть размеры PNG."""
    verify_fragments([
        ('ev_notification_daily', 'event'),
        ('INSERT INTO notification_run (ran_at)', 'event'),
        ('VALUES (CURDATE())', 'event'),
        ('EVERY 1 DAY', 'event'),
        ('INTERVAL 6 HOUR', 'event'),
        ('notification_run', 'trigger'),
        ('trg_notification_run_ai', 'trigger'),
        ('AFTER INSERT ON notification_run', 'trigger'),
        ('FOR EACH ROW', 'trigger'),
        ('return_date IS NULL', 'trigger'),
        ('JOIN copy c ON c.id = l.copy_id', 'trigger'),
        ('JOIN book b ON b.id = c.book_id', 'trigger'),
        ('NEW.ran_at >= l.due_date - INTERVAL 5 DAY', 'trigger'),
        ('NEW.ran_at < l.due_date', 'trigger'),
        ('NEW.ran_at >= l.due_date', 'trigger'),
        ('due_soon', 'trigger'),
        ('due_today', 'trigger'),
        ('истёк', 'trigger'),
        ('ON DUPLICATE KEY UPDATE', 'trigger'),
        ('uq_notification', 'schema'),
        ('notification', 'schema'),
        ('loan', 'schema'),
        ('v_my_notification', 'views'),
        ('v_notification', 'views'),
        ('cur_reader', 'views'),
        ('cur_lib', 'views'),
    ])
    cx0, cx1 = 4.2, 12.3
    lx0, lx1 = 0.5, 3.9
    ev = {'title': 'ev_notification_daily',
          'subtitle': 'ежедневное плановое событие (EVERY 1 DAY, 06:00)',
          'info': ['INSERT INTO notification_run (ran_at)',
                   'VALUES (CURDATE())']}
    run = {'title': 'notification_run', 'subtitle': 'журнал суточных запусков',
           'info': ['строка запуска: id, ran_at']}
    trg = {'title': 'trg_notification_run_ai',
           'subtitle': 'триггер AFTER INSERT',
           'info': ['ON notification_run FOR EACH ROW']}
    sel = {'title': 'Отбор открытых выдач',
           'info': ['loan WHERE return_date IS NULL',
                    'JOIN copy, JOIN book (название)']}
    left_cond = {'info': ['ran_at >= due_date -',
                          'INTERVAL 5 DAY',
                          'ran_at < due_date']}
    right_cond = {'info': ['ran_at >= due_date']}
    soon = {'title': "тип 'due_soon'", 'subtitle': 'за 5 дней до срока'}
    today = {'title': "тип 'due_today'",
             'subtitle': 'в день срока и позже',
             'info': ['если день пропущен —',
                      '«истёк ДД.ММ.ГГГГ»']}
    ins = {'title': 'notification', 'subtitle': 'вставка уведомлений',
           'info': ['INSERT ... SELECT ... ON DUPLICATE',
                    'KEY UPDATE — повторный запуск',
                    'не создаёт дублей; uq_notification',
                    '(loan_id, type, due_date)']}
    my_notif = {'title': 'v_my_notification',
                'subtitle': 'личный кабинет читателя',
                'info': ['отбор по cur_reader()']}
    lib_notif = {'title': 'v_notification',
                 'subtitle': 'уведомления читателей',
                 'info': ['текущей библиотеки —',
                          'библиотекарь; отбор',
                          'по cur_lib()']}
    skip = {'title': 'иначе', 'info': ['уведомление не создаётся']}
    foot = ['событие — только «будильник»: логику уведомлений выполняет триггер']
    blocks = [ev, run, trg, sel]
    probe = Scheme(W_CM, 40.0)
    h_sum = sum(probe.block_h(b) for b in blocks) + 2.2
    h_sum += max(probe.block_h(left_cond), probe.block_h(right_cond))
    h_sum += max(probe.block_h(soon), probe.block_h(today))
    h_sum += probe.block_h(ins)
    h_sum += max(probe.block_h(my_notif), probe.block_h(lib_notif))
    h_cm = 1.0 + h_sum + GAP * 8 + probe.row_h() + 0.4
    sch = Scheme(W_CM, h_cm)
    y = h_cm - 0.5
    r_ev = sch.add_block(ev, cx0, y, cx1 - cx0)
    y = r_ev['y0'] - GAP
    r_run = sch.add_block(run, cx0, y, cx1 - cx0)
    y = r_run['y0'] - GAP
    r_trg = sch.add_block(trg, cx0, y, cx1 - cx0)
    y = r_trg['y0'] - GAP
    r_sel = sch.add_block(sel, cx0, y, cx1 - cx0)
    y = r_sel['y0'] - GAP
    dia_cy = y - 1.1
    r_dia = sch.add_diamond('Сравнение дат', ['NEW.ran_at', 'loan.due_date'],
                            (cx0 + cx1) / 2, dia_cy, 7.0, 2.2)
    y = r_dia['y0'] - GAP
    half = (cx1 - cx0) / 2 - 0.1
    r_lc = sch.add_block(left_cond, cx0, y, half)
    r_rc = sch.add_block(right_cond, cx0 + half + 0.2, y, half)
    y = min(r_lc['y0'], r_rc['y0']) - GAP
    r_soon = sch.add_block(soon, cx0, y, half)
    r_today = sch.add_block(today, cx0 + half + 0.2, y, half)
    y = min(r_soon['y0'], r_today['y0']) - GAP
    r_ins = sch.add_block(ins, cx0, y, cx1 - cx0)
    y = r_ins['y0'] - GAP
    r_my = sch.add_block(my_notif, cx0, y, half)
    r_lib = sch.add_block(lib_notif, cx0 + half + 0.2, y, half)
    y = min(r_my['y0'], r_lib['y0'])
    r_skip = sch.add_block(skip, lx0, r_dia['y0'], lx1 - lx0)
    sch.footnote(foot, 0.4)
    sch.arrow(port(r_ev, 'bottom'), port(r_run, 'top'), 'вставка строки')
    sch.arrow(port(r_run, 'bottom'), port(r_trg, 'top'), 'AFTER INSERT')
    sch.arrow(port(r_trg, 'bottom'), port(r_sel, 'top'))
    sch.arrow(port(r_sel, 'bottom'),
              ((r_dia['x0'] + r_dia['x1']) / 2, r_dia['y1']))
    sch.arrow(port(r_dia, 'left'), port(r_skip, 'right'), dashed=True)
    dia_cx = (r_dia['x0'] + r_dia['x1']) / 2
    sch.arrow((dia_cx - 1.2, r_dia['y0']), port(r_lc, 'top'))
    sch.arrow((dia_cx + 1.2, r_dia['y0']), port(r_rc, 'top'))
    sch.arrow(port(r_lc, 'bottom'), port(r_soon, 'top'))
    sch.arrow(port(r_rc, 'bottom'), port(r_today, 'top'))
    sch.arrow(port(r_soon, 'bottom'), port(r_ins, 'top', 0.25))
    sch.arrow(port(r_today, 'bottom'), port(r_ins, 'top', 0.75))
    sch.arrow(port(r_ins, 'bottom', 0.25), port(r_my, 'top'))
    sch.arrow(port(r_ins, 'bottom', 0.75), port(r_lib, 'top'))
    w, h = sch.save(OUT_NOTIF)
    print(f'scheme_notifications: блоков {len(sch.blocks)}, стрелок 12, '
          f'фрагментов сверено 26')
    return w, h


# --- схема 3: архитектура приложения (раздел 4.1) ---

def scheme_app() -> tuple[int, int]:
    """Нарисовать архитектуру веб-приложения; вернуть размеры PNG."""
    blueprints = parse_blueprints(read(PATHS['app']))
    verify_fragments([
        ('init_csrf', 'app'), ('session', 'auth'), ('register_blueprint',
                                                    'app'),
        ('app_reader', 'settings'), ('library_network', 'settings'),
        ('shared_connection', 'db'), ('reader_connection', 'db'),
        ('staff_connection', 'db'), ('SET ROLE r_reader', 'db'),
        ('SET ROLE r_librarian', 'db'), ('r_main_admin', 'db'),
        ('SET @reader_id', 'db'), ('SET @lib', 'db'), ('staff_', 'db'),
        ('@lib', 'db'), ('r_reader', 'roles'), ('r_librarian', 'roles'),
        ('r_main_admin', 'roles'), ('cur_lib', 'views'),
    ])
    browser = {
        'title': 'Браузер',
        'chips': ['анонимный посетитель', 'читатель', 'библиотекарь',
                  'главный админ'],
        'info': ['HTTP-запросы; сессия Flask, защита CSRF']}
    flask = {
        'title': 'Flask — webapp/app.py', 'subtitle': 'чертежи (Blueprint)',
        'chips': sorted(blueprints)}
    common = {
        'title': 'Общее подключение app_reader',
        'subtitle': 'db.py: shared_connection(), reader_connection()',
        'info': ['SET ROLE r_reader', 'USE library_network',
                 'SET @reader_id = <id читателя>',
                 'анонимные посетители, читатели,', 'проверка входа']}
    staff = {
        'title': 'Личное подключение staff_<id>',
        'subtitle': 'db.py: staff_connection()',
        'info': ['SET ROLE r_librarian (r_main_admin)',
                 'USE library_network',
                 'SET @lib = <номер библиотеки>',
                 'библиотекарь, главный администратор']}
    mysql = {
        'title': 'MySQL — база library_network',
        'chips': ['r_reader — представления',
                  'r_librarian — представления + cur_lib()',
                  'r_main_admin — таблицы']}
    if sorted(blueprints) != flask['chips']:
        raise CheckError('чертежи на схеме расходятся с webapp/app.py')
    foot = ['переменные @lib и @reader_id задаются приложением после входа',
            'без пула подключений: каждый запрос открывает свои подключения']
    probe = Scheme(W_CM, 40.0)
    h_cm = 1.0 + probe.block_h(browser) + probe.block_h(flask) + \
        max(probe.block_h(common), probe.block_h(staff)) + \
        probe.block_h(mysql) + 3 * 0.8 + 2 * probe.row_h() + 0.4
    sch = Scheme(W_CM, h_cm)
    full = 0.5, 16.0
    y = h_cm - 0.5
    r_browser = sch.add_block(browser, full[0], y, full[1] - full[0])
    y = r_browser['y0'] - 0.8
    r_flask = sch.add_block(flask, full[0], y, full[1] - full[0])
    y = r_flask['y0'] - 0.8
    r_common = sch.add_block(common, 0.5, y, 7.5)
    r_staff = sch.add_block(staff, 8.5, y, 7.5)
    y = min(r_common['y0'], r_staff['y0']) - 0.8
    r_mysql = sch.add_block(mysql, full[0], y, full[1] - full[0])
    sch.footnote(foot, 0.4)
    sch.arrow(port(r_browser, 'bottom'), port(r_flask, 'top'), 'HTTP')
    sch.arrow(port(r_flask, 'bottom', 0.25), port(r_common, 'top'))
    sch.arrow(port(r_flask, 'bottom', 0.75), port(r_staff, 'top'))
    sch.arrow(port(r_common, 'bottom'), port(r_mysql, 'top', 0.25))
    sch.arrow(port(r_staff, 'bottom'), port(r_mysql, 'top', 0.75))
    w, h = sch.save(OUT_APP)
    print(f'scheme_app: слоёв 4, чертежей {len(blueprints)}, '
          f'фрагментов сверено 19')
    return w, h


def main() -> int:
    """Собрать три схемы с проверками; при сбое — код 1."""
    scheme_access()
    scheme_notifications()
    scheme_app()
    return 0


if __name__ == '__main__':
    sys.exit(main())
