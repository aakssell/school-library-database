# Автор: Кошелева Екатерина
"""ER-диаграмма базы library_network по db/01_schema.sql (рисунок раздела 2.2).

Таблицы — прямоугольники с именем, столбцами и пометками PK/FK; внешние
ключи — ломаные линии от столбца дочерней таблицы к столбцу родителя,
«1» у родителя и «N» у дочерней. Линии идут по свободным каналам между
строками и столбцами сетки раскладки. Вёрстка проверяется программно
(функции check_*): скрипт завершается ошибкой, пока рисунок неполон.
"""
from __future__ import annotations

import logging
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
from matplotlib.patches import Rectangle  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
SCHEMA_PATH = ROOT / 'db' / '01_schema.sql'
OUT_PATH = Path(__file__).resolve().parent / 'er_diagram.png'

# Холст 16,5 × 23 см — вставка на всю ширину полосы набора; координаты в см.
W_CM, H_CM = 16.5, 23.0
DPI = 220  # 16,5 см × 220 ppi = 1429 пкс по ширине (проверка: не меньше 1300)
COL_PT, TITLE_PT, LABEL_PT = 7.5, 8.0, 7.0  # кегли: столбцы, имя таблицы, «1»/«N»
PAD_X, PAD_V = 0.12, 0.07    # поля внутри прямоугольника таблицы
INNER_GAP = 0.25             # зазор между именем столбца и типом с пометкой
MARGIN = 0.5                 # поля холста
MIN_GAP = 0.8                # минимальная ширина канала между строками/столбцами
LANE_STEP = 0.12             # шаг разведения параллельных линий в канале
EPS = 0.02                   # створ прямоугольника при проверке пересечений
MIN_PNG_W = 1300             # минимальная ширина PNG в пикселях

# Раскладка таблиц: (строка, столбец) сетки 5 строк × 3 столбца. Уровни
# сверху вниз: справочники и журнал запусков; карточки книг и читатели;
# экземпляры, выдачи и учётные записи; обмен литературой и уведомления;
# журнал действий. Концентраторы связей (library, app_user) стоят в
# средних столбцах, поэтому линии короткие. Пустые ячейки нижней строки
# (столбцы 1–2) занимает легенда. Чтобы передвинуть таблицу — поменяйте
# пару (строка, столбец) здесь: каналы и маршруты пересчитаются, проверки
# пересечений отловят неудачную раскладку с именем таблицы.
GRID: dict[str, tuple[int, int]] = {
    'author': (0, 0), 'library': (0, 1), 'notification_run': (0, 2),
    'book_author': (1, 0), 'book': (1, 1), 'reader': (1, 2),
    'copy': (2, 0), 'loan': (2, 1), 'app_user': (2, 2),
    'request': (3, 0), 'transfer': (3, 1), 'notification': (3, 2),
    'action_log': (4, 0),
}

# Легенда в пустых ячейках (строка 4, столбцы 1–2).
LEGEND_TITLE = 'Условные обозначения'
LEGEND_LINES = [
    'PK — первичный ключ',
    'FK — внешний ключ',
    '1 — одна строка родителя',
    'N — много строк дочерней таблицы',
    'M:N — многие ко многим (книга — автор)',
]


class CheckError(Exception):
    """Ошибка проверки: рисунок неполон или вёрстка нарушена."""


def split_top_level(body: str) -> list[str]:
    """Разбить тело CREATE TABLE по запятым вне скобок."""
    parts: list[str] = []
    depth, start = 0, 0
    for i, ch in enumerate(body):
        if ch == '(':
            depth += 1
        elif ch == ')':
            depth -= 1
        elif ch == ',' and depth == 0:
            parts.append(body[start:i])
            start = i + 1
    parts.append(body[start:])
    return parts


def parse_schema(text: str) -> tuple[list[dict], list[dict]]:
    """Разобрать таблицы (столбцы, первичные ключи) и внешние ключи."""
    no_comments = '\n'.join(
        line.split('--')[0] if '--' in line else line
        for line in text.splitlines())
    tables: list[dict] = []
    fks: list[dict] = []
    for m in re.finditer(
            r'CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?(\w+)\s*\((.*?)\)\s*ENGINE',
            no_comments, re.S | re.I):
        tname, body = m.group(1), m.group(2)
        cols: list[dict] = []
        pk: set[str] = set()
        for raw in split_top_level(body):
            item = ' '.join(raw.split())
            if not item:
                continue
            head = item.split(None, 1)[0].upper()
            if head == 'PRIMARY':
                inner = re.search(r'\(([^)]*)\)', item)
                pk.update(c.strip() for c in inner.group(1).split(','))
                continue
            if head in ('CONSTRAINT', 'INDEX', 'UNIQUE', 'CHECK', 'KEY',
                        'FOREIGN'):
                fm = re.search(
                    r'FOREIGN\s+KEY\s*\((\w+)\)\s*REFERENCES\s+(\w+)\s*\((\w+)\)',
                    item, re.I)
                if fm:
                    fks.append({'child': tname, 'col': fm.group(1),
                                'parent': fm.group(2), 'pcol': fm.group(3)})
                continue
            cm = re.match(r'(\w+)\s+([A-Za-z]+(?:\s*\([^)]*\))?)', item)
            if cm is None:
                raise CheckError(f'не разобрано определение столбца: {item!r}')
            name, typ = cm.group(1), cm.group(2).replace(' ', '')
            if typ.upper().startswith('ENUM'):
                typ = 'ENUM'  # список значений — в таблице раздела 2.4 записки
            cols.append({'name': name, 'type': typ})
            if 'PRIMARY KEY' in item.upper():
                pk.add(name)
        tables.append({'name': tname, 'cols': cols, 'pk': pk})
    if not tables:
        raise CheckError(f'в {SCHEMA_PATH} не найдено ни одной таблицы')
    return tables, fks


class TextRuler:
    """Измеритель текста: ширина и высота строки в сантиметрах холста."""

    def __init__(self, canvas: FigureCanvasAgg, ax) -> None:
        """Подготовить холст: одна отрисовка создаёт рендер."""
        self._canvas = canvas
        self._ax = ax
        canvas.draw()

    def size(self, text: str, pt: float, bold: bool = False,
             italic: bool = False) -> tuple[float, float]:
        """Измерить (ширина, высота) строки, не оставляя её на холсте."""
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


def build_layout(tables: list[dict], fks: list[dict],
                 ruler: TextRuler) -> dict:
    """Вычислить прямоугольники таблиц и каналы сетки по замерам текста."""
    fk_cols = {f"{f['child']}.{f['col']}" for f in fks}
    for t in tables:
        t['rows'] = []
        for c in t['cols']:
            is_pk = c['name'] in t['pk']
            is_fk = f"{t['name']}.{c['name']}" in fk_cols
            mark = ('PK,FK' if is_pk and is_fk else 'PK' if is_pk
                    else 'FK' if is_fk else '')
            right = ' '.join(p for p in (c['type'], mark) if p)
            name_w, _ = ruler.size(c['name'], COL_PT)
            right_w, _ = ruler.size(right, COL_PT)
            t['rows'].append({'name': c['name'], 'right': right,
                              'name_w': name_w, 'right_w': right_w})
        inner = max(r['name_w'] + INNER_GAP + r['right_w'] for r in t['rows'])
        title_w, title_h = ruler.size(t['name'], TITLE_PT, bold=True)
        t['w'] = max(inner, title_w) + 2 * PAD_X
        t['title_h'] = title_h * 1.7
        t['row_h'] = ruler.size('Ag', COL_PT)[1] * 1.55
        t['h'] = 2 * PAD_V + t['title_h'] + t['row_h'] * len(t['rows'])
    # полнота раскладки — таблиц без позиции быть не может (проверка RED)
    names = {t['name'] for t in tables}
    missing = sorted(names - set(GRID))
    if missing:
        raise CheckError('нет позиции в GRID для таблиц: ' + ', '.join(missing))
    extra = sorted(set(GRID) - names)
    if extra:
        raise CheckError('в GRID есть лишние таблицы: ' + ', '.join(extra))
    by_name = {t['name']: t for t in tables}
    ncols = max(c for _, c in GRID.values()) + 1
    nrows = max(r for r, _ in GRID.values()) + 1
    colw = [max(by_name[n]['w'] for n, cell in GRID.items() if cell[1] == i)
            for i in range(ncols)]
    rowh = [max(by_name[n]['h'] for n, cell in GRID.items() if cell[0] == j)
            for j in range(nrows)]
    gap_x = (W_CM - 2 * MARGIN - sum(colw)) / (ncols - 1)
    gap_y = (H_CM - 2 * MARGIN - sum(rowh)) / (nrows - 1)
    if gap_x < MIN_GAP:
        raise CheckError(f'столбцы не помещаются на холсте: канал {gap_x:.2f} см')
    if gap_y < MIN_GAP:
        raise CheckError(f'строки не помещаются на холсте: канал {gap_y:.2f} см')
    colleft = [MARGIN + sum(colw[:i]) + i * gap_x for i in range(ncols)]
    rowtop = [H_CM - MARGIN - sum(rowh[:j]) - j * gap_y for j in range(nrows)]
    for name, (r, c) in GRID.items():
        t = by_name[name]
        t['x0'] = colleft[c]
        t['x1'] = t['x0'] + t['w']
        yc = rowtop[r] - rowh[r] / 2
        t['y0'], t['y1'] = yc - t['h'] / 2, yc + t['h'] / 2
    # каналы: вертикальные (x) и горизонтальные (y) средние линии зазоров,
    # включая внешние поля холста; по ним маршрутизируются линии
    vx = [MARGIN / 2] + [colleft[i] + colw[i] + gap_x / 2
                         for i in range(ncols - 1)] + [W_CM - MARGIN / 2]
    hy = [H_CM - MARGIN / 2] + [rowtop[j] - rowh[j] - gap_y / 2
                                for j in range(nrows - 1)] + [MARGIN / 2]
    return {'by_name': by_name, 'colw': colw, 'rowh': rowh, 'colleft': colleft,
            'rowtop': rowtop, 'gap_x': gap_x, 'gap_y': gap_y, 'vx': vx,
            'hy': hy, 'ncols': ncols, 'nrows': nrows}


def _port_point(t: dict, side: str, ridx: int, off: float) -> tuple[float, float]:
    """Точка порта на ребре таблицы у строки столбца ridx со сдвигом off."""
    if side == 'top':
        return (t['x0'] + PAD_X + t['rows'][ridx]['name_w'] / 2 + off, t['y1'])
    if side == 'bottom':
        return (t['x0'] + PAD_X + t['rows'][ridx]['name_w'] / 2 + off, t['y0'])
    y = t['y1'] - PAD_V - t['title_h'] - (ridx + 0.5) * t['row_h'] + off
    return (t['x0'], y) if side == 'left' else (t['x1'], y)


def route_all(fks: list[dict], layout: dict) -> list[dict]:
    """Построить ломаные внешних ключей: порты, каналы, поиск пути (BFS)."""
    by_name = layout['by_name']
    vx, hy = layout['vx'], layout['hy']

    # выбор рёбер: линия выходит с ребра дочерней, обращённого к родителю
    for f in fks:
        ch, pa = by_name[f['child']], by_name[f['parent']]
        dx = (pa['x0'] + pa['x1']) / 2 - (ch['x0'] + ch['x1']) / 2
        dy = (pa['y0'] + pa['y1']) / 2 - (ch['y0'] + ch['y1']) / 2
        vertical = abs(dy) >= abs(dx)
        if vertical:
            # ось Y направлена вверх: dy > 0 — родитель выше дочерней таблицы
            f['child_side'] = 'top' if dy > 0 else 'bottom'
            f['parent_side'] = 'bottom' if dy > 0 else 'top'
        else:
            f['child_side'] = 'right' if dx > 0 else 'left'
            f['parent_side'] = 'left' if dx > 0 else 'right'
    # порты; несколько связей к одному столбцу одного ребра разводятся
    groups: dict[tuple[str, str, str], list[tuple[bool, int]]] = {}
    for i, f in enumerate(fks):
        groups.setdefault(
            (f['child_side'], f['child'], f['col']), []).append((False, i))
        groups.setdefault(
            (f['parent_side'], f['parent'], f['pcol']), []).append((True, i))
    for (side, tname, col), members in groups.items():
        t = by_name[tname]
        ridx = next(i for i, r in enumerate(t['rows']) if r['name'] == col)
        for k, (is_parent, i) in enumerate(sorted(members)):
            off = (k - (len(members) - 1) / 2) * 0.26
            p = _port_point(t, side, ridx, off)
            fks[i]['pport' if is_parent else 'cport'] = p
    # канал у каждого порта — продолжение перпендикулярно ребру таблицы
    def channel(name: str, side: str) -> tuple[str, float]:
        r, c = GRID[name]
        if side == 'top':
            return ('h', hy[r])
        if side == 'bottom':
            return ('h', hy[r + 1])
        if side == 'left':
            return ('v', vx[c])
        return ('v', vx[c + 1])

    for f in fks:
        f['cch'] = channel(f['child'], f['child_side'])
        f['pch'] = channel(f['parent'], f['parent_side'])
    # сетка внутренних каналов как граф: узлы — пересечения и точки портов.
    # Внешние поля холста в граф не входят: линия не должна огибать таблицы
    # по краям — это признак неудачной раскладки
    hlines: dict[float, list[float]] = {y: list(vx[1:-1]) for y in hy[1:-1]}
    vlines: dict[float, list[float]] = {x: list(hy[1:-1]) for x in vx[1:-1]}
    for f in fks:
        for kind, port in ((f['cch'], f['cport']), (f['pch'], f['pport'])):
            lines = hlines if kind[0] == 'h' else vlines
            if kind[1] not in lines:
                raise CheckError(
                    f"порт {port} связи {f['child']}.{f['col']} попал на "
                    'внешнее поле холста — измените раскладку GRID')
            lines[kind[1]].append(port[0] if kind[0] == 'h' else port[1])
    for y in hlines:
        hlines[y] = sorted(set(hlines[y]))
    for x in vlines:
        vlines[x] = sorted(set(vlines[x]))
    adj: dict[tuple[float, float], set[tuple[float, float]]] = {}
    for y, xs in hlines.items():
        for a, b in zip(xs, xs[1:]):
            adj.setdefault((a, y), set()).add((b, y))
            adj.setdefault((b, y), set()).add((a, y))
    for x, ys in vlines.items():
        for a, b in zip(ys, ys[1:]):
            adj.setdefault((x, a), set()).add((x, b))
            adj.setdefault((x, b), set()).add((x, a))

    def bfs(start: tuple[float, float],
            goal: tuple[float, float]) -> list[tuple[float, float]]:
        """Кратчайший путь по каналам от порта дочерней к порту родителя."""
        if start not in adj:
            raise CheckError(f'точка {start} не лежит на канале сетки')
        if goal not in adj:
            raise CheckError(f'точка {goal} не лежит на канале сетки')
        prev: dict[tuple[float, float], tuple | None] = {start: None}
        queue = [start]
        while queue:
            cur = queue.pop(0)
            if cur == goal:
                break
            for nxt in sorted(adj[cur]):
                if nxt not in prev:
                    prev[nxt] = cur
                    queue.append(nxt)
        if goal not in prev:
            raise CheckError(f'нет маршрута от {start} до {goal}')
        path, cur = [], goal
        while cur is not None:
            path.append(cur)
            cur = prev[cur]
        return path[::-1]

    for f in fks:
        cport, pport = f['cport'], f['pport']
        if f['cch'][0] == 'h':
            s_ext = (cport[0], f['cch'][1])
        else:
            s_ext = (f['cch'][1], cport[1])
        if f['pch'][0] == 'h':
            e_ext = (pport[0], f['pch'][1])
        else:
            e_ext = (f['pch'][1], pport[1])
        pts = [cport] + bfs(s_ext, e_ext) + [pport]
        # убрать повторы и коллинеарные промежуточные точки
        simp = [pts[0]]
        for p in pts[1:]:
            if p != simp[-1]:
                simp.append(p)
        out = [simp[0]]
        for i in range(1, len(simp) - 1):
            a, b, c = out[-1], simp[i], simp[i + 1]
            if (a[0] == b[0] == c[0]) or (a[1] == b[1] == c[1]):
                continue
            out.append(b)
        out.append(simp[-1])
        f['polyline'] = out
    return fks


def apply_lanes(routes: list[dict], layout: dict) -> None:
    """Развести параллельные линии одного канала по полосам (сдвиг вдоль
    перпендикуляра), чтобы совпадающие отрезки не сливались."""
    vx, hy = layout['vx'], layout['hy']
    seg_list: list[tuple[int, int, tuple, tuple]] = []
    for fi, f in enumerate(routes):
        pts = f['polyline']
        for si in range(len(pts) - 1):
            seg_list.append((fi, si, pts[si], pts[si + 1]))
    offs: dict[tuple[int, int], float] = {}
    for channels, axis in ((vx[1:-1], 0), (hy[1:-1], 1)):
        for ch in channels:
            users = [(fi, si, a, b) for fi, si, a, b in seg_list
                     if (axis == 0 and a[0] == b[0] == ch)
                     or (axis == 1 and a[1] == b[1] == ch)]
            users.sort(key=lambda u: (u[0], u[1]))
            n = len(users)
            step = min(LANE_STEP, 0.8 / n) if n else 0.0
            for k, (fi, si, _a, _b) in enumerate(users):
                offs[(fi, si)] = (k - (n - 1) / 2) * step
    for fi, f in enumerate(routes):
        pts = f['polyline']
        if len(pts) < 2:
            raise CheckError(f"у связи {f['child']}.{f['col']} нет маршрута")
        new = [pts[0]]
        for si in range(len(pts) - 1):
            a, b = pts[si], pts[si + 1]
            off = offs.get((fi, si), 0.0)
            if a[0] == b[0]:  # вертикальный сегмент
                ca, cb = (a[0] + off, a[1]), (b[0] + off, b[1])
            else:  # горизонтальный сегмент
                ca, cb = (a[0], a[1] + off), (b[0], b[1] + off)
            if si > 0:
                prev = new[-1]
                if a[0] == b[0]:  # угол: x — у вертикального, y — у горизонтального
                    new[-1] = (ca[0], prev[1])
                else:
                    new[-1] = (prev[0], ca[1])
            new.append(cb)
        new[0], new[-1] = pts[0], pts[-1]  # порты не смещаются
        f['polyline'] = new


def build_legend(layout: dict, ruler: TextRuler) -> dict:
    """Прямоугольник легенды в пустых ячейках (строка 4, столбцы 1–2)."""
    colleft, rowtop, rowh = layout['colleft'], layout['rowtop'], layout['rowh']
    x0 = colleft[1] + 0.15
    x1 = W_CM - MARGIN - 0.15
    y1 = rowtop[4] - 0.15
    title_h = ruler.size(LEGEND_TITLE, TITLE_PT, bold=True)[1] * 1.7
    row_h = ruler.size('Ag', COL_PT)[1] * 1.55
    y0 = y1 - title_h - row_h * len(LEGEND_LINES) - 2 * PAD_V - 0.1
    if y0 < rowtop[4] - rowh[4]:
        raise CheckError('легенда не помещается в свободные ячейки сетки')
    return {'x0': x0, 'y0': y0, 'x1': x1, 'y1': y1, 'title_h': title_h,
            'row_h': row_h}


def draw_all(fig: Figure, canvas: FigureCanvasAgg, ax, tables: list[dict],
             routes: list[dict], legend: dict, ruler: TextRuler) -> dict:
    """Отрисовать таблицы, связи, подписи и легенду; вернуть данные проверок."""
    artists = {'texts': [], 'labels': []}  # (artist, x0, x1) и artist подписей
    for t in tables:
        ax.add_patch(Rectangle((t['x0'], t['y0']), t['w'], t['h'],
                               facecolor='white', edgecolor='black', lw=0.9))
        sep_y = t['y1'] - PAD_V - t['title_h'] + 0.02
        ax.plot([t['x0'], t['x1']], [sep_y, sep_y], color='black', lw=0.5)
        artists['texts'].append((
            ax.text((t['x0'] + t['x1']) / 2, t['y1'] - PAD_V - t['title_h'] / 2,
                    t['name'], fontsize=TITLE_PT, fontweight='bold',
                    ha='center', va='center'),
            t['x0'] + PAD_X, t['x1'] - PAD_X))
        for i, row in enumerate(t['rows']):
            y = t['y1'] - PAD_V - t['title_h'] - (i + 0.5) * t['row_h']
            artists['texts'].append((
                ax.text(t['x0'] + PAD_X, y, row['name'], fontsize=COL_PT,
                        ha='left', va='center'),
                t['x0'] + PAD_X, t['x0'] + PAD_X + row['name_w']))
            artists['texts'].append((
                ax.text(t['x1'] - PAD_X, y, row['right'], fontsize=COL_PT,
                        ha='right', va='center'),
                t['x1'] - PAD_X - row['right_w'], t['x1'] - PAD_X))
    for f in routes:
        xs = [p[0] for p in f['polyline']]
        ys = [p[1] for p in f['polyline']]
        ax.plot(xs, ys, color='black', lw=0.7, zorder=1)
    # подписи «N» у дочерней и «1» у родительской таблицы
    global _PLACED_LABELS
    _PLACED_LABELS = []
    for f in routes:
        _place_end_label(ax, artists, f['polyline'], 0, 'N', ruler)
        _place_end_label(ax, artists, f['polyline'], len(f['polyline']) - 1,
                         '1', ruler)
    # связь «книга — автор» через book_author — «M:N» у угла таблицы
    ba_rect = next(t for t in tables if t['name'] == 'book_author')
    mw, mh = ruler.size('M:N', LABEL_PT)
    mcenter = (ba_rect['x1'] + 0.28 + mw / 2, ba_rect['y1'] + 0.1)
    _PLACED_LABELS.append((mcenter[0] - mw / 2, mcenter[1] - mh / 2,
                           mcenter[0] + mw / 2, mcenter[1] + mh / 2))
    artists['labels'].append(ax.text(
        mcenter[0], mcenter[1], 'M:N', fontsize=LABEL_PT,
        fontstyle='italic', ha='center', va='center', zorder=4))
    # легенда
    ax.add_patch(Rectangle((legend['x0'], legend['y0']),
                           legend['x1'] - legend['x0'],
                           legend['y1'] - legend['y0'],
                           facecolor='white', edgecolor='black', lw=0.9))
    sep_y = legend['y1'] - PAD_V - legend['title_h'] + 0.02
    ax.plot([legend['x0'], legend['x1']], [sep_y, sep_y], color='black',
            lw=0.5, zorder=3)
    artists['texts'].append((
        ax.text((legend['x0'] + legend['x1']) / 2,
                legend['y1'] - PAD_V - legend['title_h'] / 2, LEGEND_TITLE,
                fontsize=TITLE_PT, fontweight='bold', ha='center',
                va='center'),
        legend['x0'] + PAD_X, legend['x1'] - PAD_X))
    for i, line in enumerate(LEGEND_LINES):
        y = legend['y1'] - PAD_V - legend['title_h'] - (i + 0.5) * legend['row_h']
        w, _ = ruler.size(line, COL_PT)
        artists['texts'].append((
            ax.text(legend['x0'] + PAD_X, y, line, fontsize=COL_PT,
                    ha='left', va='center', zorder=3),
            legend['x0'] + PAD_X, legend['x0'] + PAD_X + w))
    canvas.draw()
    return artists


def _place_end_label(ax, artists: dict, pts: list, idx: int, text: str,
                     ruler: TextRuler) -> None:
    """Подпись «1»/«N» у порта: пробуем обе стороны линии, проверяем вёрстку."""
    w, h = ruler.size(text, LABEL_PT)
    p = pts[idx]
    q = pts[idx + 1] if idx == 0 else pts[idx - 1]
    d = (q[0] - p[0], q[1] - p[1])
    norm = (d[0] ** 2 + d[1] ** 2) ** 0.5
    if norm < 1e-9:
        raise CheckError(f'нулевая длина сегмента у подписи {text!r}')
    d = (d[0] / norm, d[1] / norm)
    for sign in (1, -1):
        n = (-d[1] * sign, d[0] * sign)
        center = (p[0] + d[0] * 0.3 + n[0] * 0.2,
                  p[1] + d[1] * 0.3 + n[1] * 0.2)
        bbox = (center[0] - w / 2, center[1] - h / 2,
                center[0] + w / 2, center[1] + h / 2)
        if _label_fits(bbox):
            _PLACED_LABELS.append(bbox)
            artists['labels'].append(
                ax.text(center[0], center[1], text, fontsize=LABEL_PT,
                        ha='center', va='center', zorder=4))
            return
    raise CheckError(f'нет места для подписи {text!r} у точки '
                     f'({p[0]:.2f}, {p[1]:.2f})')


_LABEL_RECTS: list[dict] = []
_PLACED_LABELS: list[tuple[float, float, float, float]] = []


def _label_fits(bbox: tuple[float, float, float, float]) -> bool:
    """Влезает ли подпись: внутри холста, не задевает таблицы и другие подписи."""
    x0, y0, x1, y1 = bbox
    if x0 < 0 or y0 < 0 or x1 > W_CM or y1 > H_CM:
        return False
    for r in _LABEL_RECTS:
        if not (x1 <= r['x0'] or x0 >= r['x1'] or y1 <= r['y0']
                or y0 >= r['y1']):
            return False
    for b in _PLACED_LABELS:
        if not (x1 <= b[0] or x0 >= b[2] or y1 <= b[1] or y0 >= b[3]):
            return False
    return True


def check_layout(tables: list[dict], routes: list[dict], legend: dict,
                 artists: dict, canvas: FigureCanvasAgg, ax) -> None:
    """Все вёрсточные проверки; при нарушении — CheckError с деталями."""
    rects = [{k: t[k] for k in ('x0', 'y0', 'x1', 'y1')} for t in tables]
    rects.append({k: legend[k] for k in ('x0', 'y0', 'x1', 'y1')})
    # (а) прямоугольники внутри холста и попарно не пересекаются
    for i, r in enumerate(rects):
        if not (0 <= r['x0'] and r['x1'] <= W_CM and 0 <= r['y0']
                and r['y1'] <= H_CM):
            raise CheckError(f'прямоугольник {i} выходит за холст')
        for r2 in rects[i + 1:]:
            if not (r['x1'] <= r2['x0'] or r['x0'] >= r2['x1']
                    or r['y1'] <= r2['y0'] or r['y0'] >= r2['y1']):
                raise CheckError(
                    f'пересечение прямоугольников ({r["x0"]:.1f},'
                    f'{r["y0"]:.1f}) и ({r2["x0"]:.1f},{r2["y0"]:.1f})')
    # (б) сегменты связей не пересекают прямоугольники (со створом EPS)
    for f in routes:
        pts = f['polyline']
        for si in range(len(pts) - 1):
            a, b = pts[si], pts[si + 1]
            for r in rects:
                if _seg_hits_rect(a, b, r):
                    raise CheckError(
                        f"связь {f['child']}.{f['col']} — {f['parent']}"
                        f".{f['pcol']}: сегмент ({a[0]:.1f},{a[1]:.1f}) — "
                        f"({b[0]:.1f},{b[1]:.1f}) пересекает таблицу")
    # (в) тексты не шире прямоугольников (замер рендером)
    renderer = canvas.get_renderer()
    inv = ax.transData.inverted()
    for artist, x_lo, x_hi in artists['texts']:
        bb = artist.get_window_extent(renderer=renderer)
        tx0, _ = inv.transform((bb.x0, bb.y0))
        tx1, _ = inv.transform((bb.x1, bb.y1))
        if tx0 < x_lo - 0.03 or tx1 > x_hi + 0.03:
            raise CheckError(f'текст {artist.get_text()!r} шире отведённого '
                             f'места: {tx1 - tx0:.2f} см из {x_hi - x_lo:.2f}')
    # подписи «1»/«N»/«M:N»: внутри холста, не задевают таблицы и друг друга
    label_boxes: list[tuple] = []
    for artist in artists['labels']:
        bb = artist.get_window_extent(renderer=renderer)
        (bx0, by0), (bx1, by1) = inv.transform((bb.x0, bb.y0)), inv.transform(
            (bb.x1, bb.y1))
        if bx0 < 0 or by0 < 0 or bx1 > W_CM or by1 > H_CM:
            raise CheckError(f'подпись {artist.get_text()!r} выходит за холст')
        hits = any(not (bx1 <= r['x0'] or bx0 >= r['x1'] or by1 <= r['y0']
                        or by0 >= r['y1']) for r in rects)
        if hits:
            raise CheckError(f'подпись {artist.get_text()!r} задевает таблицу')
        label_boxes.append((artist.get_text(), (bx0, by0, bx1, by1)))
    for i in range(len(label_boxes)):
        for j in range(i + 1, len(label_boxes)):
            a, b = label_boxes[i][1], label_boxes[j][1]
            if not (a[2] <= b[0] or a[0] >= b[2] or a[3] <= b[1]
                    or a[1] >= b[3]):
                raise CheckError(f'подписи {label_boxes[i][0]!r} и '
                                 f'{label_boxes[j][0]!r} перекрываются')
    # связи завершены: у каждой есть маршрут из хотя бы двух точек
    short = [f"{f['child']}.{f['col']}" for f in routes
             if len(f['polyline']) < 2]
    if short:
        raise CheckError('связи без маршрута: ' + ', '.join(short))


def _seg_hits_rect(a: tuple, b: tuple, r: dict) -> bool:
    """Пересекает ли осевой сегмент прямоугольник, уменьшенный на EPS."""
    rx0, ry0 = r['x0'] + EPS, r['y0'] + EPS
    rx1, ry1 = r['x1'] - EPS, r['y1'] - EPS
    if a[0] == b[0]:  # вертикальный
        if not (rx0 < a[0] < rx1):
            return False
        lo, hi = sorted((a[1], b[1]))
        return not (hi <= ry0 or lo >= ry1)
    if not (ry0 < a[1] < ry1):
        return False
    lo, hi = sorted((a[0], b[0]))
    return not (hi <= rx0 or lo >= rx1)


def validate_png(path: Path, min_w: int) -> tuple[int, int]:
    """Проверить заголовок PNG и ширину; вернуть (ширина, высота)."""
    data = path.read_bytes()
    if data[:8] != b'\x89PNG\r\n\x1a\n' or data[12:16] != b'IHDR':
        raise CheckError(f'{path.name}: не PNG-файл')
    w, h = struct.unpack('>II', data[16:24])
    if w < min_w:
        raise CheckError(f'{path.name}: ширина {w} пкс меньше {min_w}')
    return w, h


class _LogCatcher(logging.Handler):
    """Собирает записи журнала matplotlib (предупреждения о шрифтах)."""

    def __init__(self) -> None:
        """Инициализация обработчика уровня WARNING."""
        super().__init__(level=logging.WARNING)
        self.records: list[str] = []

    def emit(self, record: logging.LogRecord) -> None:
        """Сохранить текст записи."""
        self.records.append(record.getMessage())


def main() -> int:
    """Собрать диаграмму, проверить вёрстку, сохранить PNG."""
    tables, fks = parse_schema(SCHEMA_PATH.read_text(encoding='utf-8'))
    fig = Figure(figsize=(W_CM / 2.54, H_CM / 2.54), dpi=DPI)
    canvas = FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, W_CM)
    ax.set_ylim(0, H_CM)
    ax.axis('off')
    ruler = TextRuler(canvas, ax)
    layout = build_layout(tables, fks, ruler)
    routes = route_all(fks, layout)
    apply_lanes(routes, layout)
    legend = build_legend(layout, ruler)
    global _LABEL_RECTS
    _LABEL_RECTS = [{k: t[k] for k in ('x0', 'y0', 'x1', 'y1')}
                    for t in tables] + [legend]
    logger = logging.getLogger('matplotlib')
    catcher = _LogCatcher()
    logger.addHandler(catcher)
    try:
        with warnings.catch_warnings(record=True) as wlist:
            warnings.simplefilter('always')
            artists = draw_all(fig, canvas, ax, tables, routes, legend, ruler)
            check_layout(tables, routes, legend, artists, canvas, ax)
            fig.savefig(OUT_PATH, dpi=DPI)
    finally:
        logger.removeHandler(catcher)
    msgs = [str(w.message) for w in wlist] + catcher.records
    font_issues = [m for m in msgs if re.search(r'(?i)glyph|missing|findfont', m)]
    if font_issues:
        raise CheckError('предупреждения о шрифтах: ' + '; '.join(font_issues))
    w, h = validate_png(OUT_PATH, MIN_PNG_W)
    print(f'Таблиц: разобрано {len(tables)}, нарисовано {len(tables)}')
    print(f'Внешних ключей: разобрано {len(fks)}, проведено {len(routes)}')
    print(f'PNG {OUT_PATH.name}: {w} × {h} пкс, файл {OUT_PATH.stat().st_size} '
          'байт — все проверки пройдены')
    return 0


if __name__ == '__main__':
    sys.exit(main())
