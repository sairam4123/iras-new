import math

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QTimer
from PySide6.QtGui import (
    QColor,
    QCursor,
    QFont,
    QFontMetricsF,
    QGuiApplication,
    QInputDevice,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QShortcut,
    QTransform,
)
from PySide6.QtWidgets import (
    QApplication,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QToolButton,
    QToolTip,
    QVBoxLayout,
    QWidget,
)

from .about import BrandCard
from .icons import icon, set_icon
from .stations import nsg_label, search_stations, station_name
from .theme import current_theme, theme_stylesheet

# (highest nsg value in tier, dot radius in px), drawn with THEMES[...]["tiers"]
TIERS = [
    (3, 4.0),  # NSG 1-3, major stations
    (6, 2.5),  # NSG 4-6
    (99, 2.0),  # suburban, halts and unknown
]
TIER_MIN_SCALE = [0, 0, 140]  # px per degree before a tier shows up
TIER_LABEL_SCALE = [0, 260, 700]  # px per degree before a tier gets names
FULL_SIZE_SCALE = 60  # below this, minor dots shrink so the network reads as lines
SMALL_DOT_RADIUS = 1.2

INDIA_BOUNDS = (68.0, 6.5, 97.5, 37.0)  # min lng, min lat, max lng, max lat
OVERVIEW_SCALE = 40  # px per degree of the low-res India drawn behind everything
MIN_SCALE = 12  # px per degree
MAX_SCALE = 12000
WHEEL_ZOOM = 1.2  # per mouse wheel notch
TOUCHPAD_ZOOM = 1.01  # per px of ⌘ + two-finger scroll
DOUBLE_CLICK_ZOOM = 2.0
SMART_ZOOM = 2.5  # two-finger double tap
FLY_TO_SCALE = 700  # close enough to see the station's neighbours by name

CLICK_RADIUS = 9  # px
ZOOM_ICON = QSize(18, 18)
RUNNING_BADGE = 22  # px, the speaker over a station announcing now
RUNNING_BADGE_GAP = 6  # px between it and the station's dot
DRAG_THRESHOLD = 4  # px, less than this is a click
SETTLE_MS = 80  # redraw sharp + lay out labels once moving stops for this long
SEARCH_DELAY_MS = 120
LABEL_CELL = 4  # px, grid used to keep labels off dots, lines and each other
HALO = 1.5  # px the label's outline reaches past its letters
HALO_OFFSETS = [
    (dx, dy) for dx in (-HALO, 0, HALO) for dy in (-HALO, 0, HALO) if dx or dy
]


def merc_y(lat: float) -> float:
    # web mercator in degrees, negated because screen y grows downwards
    return -math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))


def station_tier(stn: dict) -> int:
    nsg = stn["nsg"] or 99
    for tier, (max_nsg, _) in enumerate(TIERS):
        if nsg <= max_nsg:
            return tier
    return len(TIERS) - 1


def rect_cells(
    x0: float, y0: float, x1: float, y1: float, grid: tuple[float, float]
) -> list[tuple[int, int]]:
    # grid is where the cells start on screen, it moves with the map so a pan
    # puts everything in the same cells and the labels stay where they are
    gx, gy = grid
    return [
        (cx, cy)
        for cx in range(int((x0 - gx) // LABEL_CELL), int((x1 - gx) // LABEL_CELL) + 1)
        for cy in range(int((y0 - gy) // LABEL_CELL), int((y1 - gy) // LABEL_CELL) + 1)
    ]


def rings_path(rings: list) -> QPainterPath:
    path = QPainterPath()
    path.setFillRule(Qt.FillRule.OddEvenFill)
    for ring in rings:
        path.addPolygon(QPolygonF([QPointF(lng, merc_y(lat)) for lng, lat in ring]))
        path.closeSubpath()
    return path


def lines_path(lines: list) -> QPainterPath:
    path = QPainterPath()
    for line in lines:
        path.moveTo(line[0][0], merc_y(line[0][1]))
        for lng, lat in line[1:]:
            path.lineTo(lng, merc_y(lat))
    return path


class MapView(QWidget):
    # Draws the map into a cached image once it settles, and while you pinch / pan /
    # scroll only moves and scales that image, so every frame is one cheap copy.
    # The view is a centre point (cx, cy) in scene coords plus a scale in px/degree,
    # scene x = longitude, scene y = merc_y(latitude).

    def __init__(self, stations: dict[str, dict], layers: dict[str, list], on_click):
        super().__init__()
        self.stations = stations
        self.on_click = on_click  # called with a station code, or None for empty map
        self.theme = current_theme()
        self.scale = float(MIN_SCALE)
        self.cx, self.cy = 0.0, 0.0
        self.user_moved = False  # until then, resizing keeps all of India in view
        self.selected: str | None = None
        self.running: set[str] = set()  # stations announcing now, marked and named
        self.hover: str | None = None
        self.press_pos: QPointF | None = None
        self.last_pos = QPointF()
        self.dragging = False
        self.native_pinch = False  # macOS sends both native and Qt pinches, use one
        self.labels = []  # (scene point, px offset, text, tier, is_selected)
        # station code -> spot its label is in now, tried first at the next layout
        self.label_spots: dict[str, int] = {}
        self.blocked_rects = []  # QRects in our px covered by search box, cards
        self.label_pixmaps: dict[tuple[str, bool], QPixmap] = {}

        self.cache: QPixmap | None = None  # sharp map at the last settled view
        self.cache_rect = QRectF()  # the scene area it covers
        self.overview: QPixmap | None = None  # low-res India behind the cache
        self.overview_rect = QRectF()

        # (code, scene x, scene y, tier), minor tiers first so majors draw on top
        self.points = sorted(
            (
                (code, stn["lng"], merc_y(stn["lat"]), station_tier(stn))
                for code, stn in stations.items()
                if stn["lat"] is not None
            ),
            key=lambda point: -point[3],
        )
        self.tier_points = [
            QPolygonF([QPointF(x, y) for _, x, y, t in self.points if t == tier])
            for tier in range(len(TIERS))
        ]
        self.land_path = rings_path(layers["outline"])
        self.border_path = rings_path(layers["states"])
        self.rail_path = lines_path(layers["rail_lines"])
        # rail lines in scene coords with their bounding box, to keep labels off them
        self.rail_lines = []
        for line in layers["rail_lines"]:
            pts = [(lng, merc_y(lat)) for lng, lat in line]
            xs, ys = [p[0] for p in pts], [p[1] for p in pts]
            bounds = QRectF(min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
            self.rail_lines.append((bounds, pts))

        self.label_font = QFont(self.font())
        self.label_font.setPointSizeF(max(self.font().pointSizeF() - 1, 10))
        self.major_font = QFont(self.label_font)
        self.major_font.setWeight(QFont.Weight.DemiBold)

        self.settle_timer = QTimer(self)
        self.settle_timer.setSingleShot(True)
        self.settle_timer.setInterval(SETTLE_MS)
        self.settle_timer.timeout.connect(self.settle)

        self.setMouseTracking(True)
        self.setAttribute(Qt.WidgetAttribute.WA_OpaquePaintEvent)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.grabGesture(Qt.GestureType.PinchGesture)

    # ---- coordinates ----

    def to_screen(self, x: float, y: float) -> tuple[float, float]:
        return (
            (x - self.cx) * self.scale + self.width() / 2,
            (y - self.cy) * self.scale + self.height() / 2,
        )

    def to_scene(self, px: float, py: float) -> tuple[float, float]:
        return (
            self.cx + (px - self.width() / 2) / self.scale,
            self.cy + (py - self.height() / 2) / self.scale,
        )

    def view_transform(self) -> QTransform:
        t = QTransform()
        t.translate(self.width() / 2, self.height() / 2)
        t.scale(self.scale, self.scale)
        t.translate(-self.cx, -self.cy)
        return t

    def screen_rect(self, scene_rect: QRectF) -> QRectF:
        x0, y0 = self.to_screen(scene_rect.left(), scene_rect.top())
        x1, y1 = self.to_screen(scene_rect.right(), scene_rect.bottom())
        return QRectF(QPointF(x0, y0), QPointF(x1, y1))

    def dot_radius(self, tier: int) -> float:
        if tier > 0 and self.scale < FULL_SIZE_SCALE:
            return SMALL_DOT_RADIUS
        return TIERS[tier][1]

    # ---- moving the view ----

    def fit_india(self):
        min_lng, min_lat, max_lng, max_lat = INDIA_BOUNDS
        top, bottom = merc_y(max_lat), merc_y(min_lat)
        fit = min(self.width() / (max_lng - min_lng), self.height() / (bottom - top))
        self.scale = max(fit * 0.95, MIN_SCALE)
        self.cx, self.cy = (min_lng + max_lng) / 2, (top + bottom) / 2
        self.settle()

    def zoom_at(self, pos: QPointF, factor: float):
        new_scale = min(max(self.scale * factor, MIN_SCALE), MAX_SCALE)
        if abs(new_scale / self.scale - 1) < 1e-4:
            return
        x, y = self.to_scene(pos.x(), pos.y())
        self.scale = new_scale
        # keep the point under the fingers / cursor where it is
        self.cx = x - (pos.x() - self.width() / 2) / new_scale
        self.cy = y - (pos.y() - self.height() / 2) / new_scale
        self.moved()

    def zoom(self, factor: float, under_mouse=True):
        pos = QPointF(self.mapFromGlobal(QCursor.pos()))
        if not under_mouse or not self.rect().contains(pos.toPoint()):
            pos = QPointF(self.width() / 2, self.height() / 2)
        self.zoom_at(pos, factor)

    def pan_by(self, dx: float, dy: float):
        self.cx -= dx / self.scale
        self.cy -= dy / self.scale
        self.moved()

    def fly_to(self, code: str):
        stn = self.stations[code]
        if stn["lat"] is None:
            return  # search-only station, nothing to fly to
        self.scale = max(self.scale, FLY_TO_SCALE)
        self.cx, self.cy = stn["lng"], merc_y(stn["lat"])
        self.user_moved = True
        self.settle()

    def moved(self):
        # cheap: repaint from the cached images, the sharp redraw waits for a pause
        self.user_moved = True
        self.update()
        self.settle_timer.start()

    def settle(self):
        self.settle_timer.stop()
        if self.overview is None:
            self.render_overview()
        self.render_cache()
        self.layout_labels()
        self.update()

    def select(self, code: str | None):
        self.selected = code
        self.layout_labels()
        self.update()

    def set_running(self, codes: list[str]):
        self.running = set(codes)
        self.layout_labels()
        self.update()

    def pinned(self) -> set[str]:
        # named at every zoom, ahead of the others
        return {self.selected} | self.running

    def apply_theme(self, theme: dict):
        self.theme = theme
        self.overview = None
        self.label_pixmaps.clear()  # drawn in the old colours
        if self.width() > 0:
            self.settle()

    # ---- drawing ----

    def draw_map(self, painter: QPainter, t: QTransform, scale: float):
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setTransform(t)
        painter.fillPath(self.land_path, QColor(self.theme["land"]))
        border_pen = QPen(QColor(self.theme["border"]), 1)
        border_pen.setCosmetic(True)
        painter.strokePath(self.border_path, border_pen)
        rail_pen = QPen(QColor(self.theme["rail"]), 1.0 if scale < FULL_SIZE_SCALE else 1.6)
        rail_pen.setCosmetic(True)
        rail_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        rail_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.strokePath(self.rail_path, rail_pen)
        # dots in pixels, a round cap on drawPoints stretches under a big zoom
        painter.resetTransform()
        for tier in reversed(range(len(TIERS))):
            if scale < TIER_MIN_SCALE[tier]:
                continue
            radius = SMALL_DOT_RADIUS if tier > 0 and scale < FULL_SIZE_SCALE else TIERS[tier][1]
            dot_pen = QPen(QColor(self.theme["tiers"][tier]), radius * 2)
            dot_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(dot_pen)
            painter.drawPoints(t.map(self.tier_points[tier]))

    def render_cache(self):
        w, h = self.width(), self.height()
        if w <= 0 or h <= 0:
            return
        dpr = self.devicePixelRatioF()
        pixmap = QPixmap(int(w * dpr), int(h * dpr))
        pixmap.setDevicePixelRatio(dpr)
        pixmap.fill(QColor(self.theme["sea"]))
        painter = QPainter(pixmap)
        self.draw_map(painter, self.view_transform(), self.scale)
        painter.end()
        self.cache = pixmap
        x0, y0 = self.to_scene(0, 0)
        x1, y1 = self.to_scene(w, h)
        self.cache_rect = QRectF(QPointF(x0, y0), QPointF(x1, y1))

    def render_overview(self):
        # all of India at a fixed small scale, shown wherever the cache doesn't reach
        # yet (the edges uncovered while pinching out)
        min_lng, min_lat, max_lng, max_lat = INDIA_BOUNDS
        rect = QRectF(
            QPointF(min_lng - 4, merc_y(max_lat) - 4),
            QPointF(max_lng + 4, merc_y(min_lat) + 4),
        )
        pixmap = QPixmap(int(rect.width() * OVERVIEW_SCALE), int(rect.height() * OVERVIEW_SCALE))
        pixmap.fill(QColor(self.theme["sea"]))
        t = QTransform()
        t.scale(OVERVIEW_SCALE, OVERVIEW_SCALE)
        t.translate(-rect.left(), -rect.top())
        painter = QPainter(pixmap)
        self.draw_map(painter, t, OVERVIEW_SCALE)
        painter.end()
        self.overview, self.overview_rect = pixmap, rect

    def paintEvent(self, event):
        painter = QPainter(self)
        x0, y0 = self.to_scene(0, 0)
        x1, y1 = self.to_scene(self.width(), self.height())
        visible = QRectF(QPointF(x0, y0), QPointF(x1, y1))
        if self.cache is None or not self.cache_rect.contains(visible):
            # edges the sharp image doesn't reach yet: sea, then the low-res India
            painter.fillRect(self.rect(), QColor(self.theme["sea"]))
            self.draw_part(painter, self.overview, self.overview_rect, visible)
        self.draw_part(painter, self.cache, self.cache_rect, visible)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        self.draw_ring(painter, self.hover, 7, 2)
        self.draw_ring(painter, self.selected, 9, 3)
        for code in self.running:
            self.draw_running(painter, code)
        self.draw_labels(painter)

    def draw_part(self, painter, pixmap: QPixmap | None, rect: QRectF, visible: QRectF):
        # copy only the part of a cached image that's on screen, scaling the
        # whole thing every frame is what made pinching slow
        part = rect.intersected(visible)
        if pixmap is None or part.isEmpty():
            return
        sx = pixmap.width() / rect.width()  # device px per scene unit
        sy = pixmap.height() / rect.height()
        source = QRectF(
            (part.left() - rect.left()) * sx,
            (part.top() - rect.top()) * sy,
            part.width() * sx,
            part.height() * sy,
        )
        painter.drawPixmap(self.screen_rect(part), pixmap, source)

    def draw_ring(self, painter: QPainter, code: str | None, radius: float, width: float):
        if code is None or self.stations[code]["lat"] is None:
            return
        stn = self.stations[code]
        sx, sy = self.to_screen(stn["lng"], merc_y(stn["lat"]))
        painter.setPen(QPen(QColor(self.theme["accent"]), width))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawEllipse(QPointF(sx, sy), radius, radius)

    def running_badge(self, code: str) -> QRectF | None:
        # the speaker above a running station's dot, in our px
        stn = self.stations[code]
        if stn["lat"] is None:
            return None
        sx, sy = self.to_screen(stn["lng"], merc_y(stn["lat"]))
        size = RUNNING_BADGE
        return QRectF(sx - size / 2, sy - size - RUNNING_BADGE_GAP, size, size)

    def draw_running(self, painter: QPainter, code: str):
        badge = self.running_badge(code)
        if badge is None:
            return
        self.draw_ring(painter, code, 9, 3)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(self.theme["accent"]))
        painter.drawEllipse(badge)
        speaker = icon("volume").pixmap(int(badge.width() * 0.6))
        if not speaker.isNull():
            inner = badge.adjusted(
                badge.width() * 0.2, badge.height() * 0.2,
                -badge.width() * 0.2, -badge.height() * 0.2,
            )
            painter.drawPixmap(inner.toRect(), speaker)

    def label_pixmap(self, text: str, major: bool) -> QPixmap:
        # each label is drawn once and then just copied
        key = (text, major)
        if key not in self.label_pixmaps:
            font = self.major_font if major else self.label_font
            metrics = QFontMetricsF(font)
            dpr = self.devicePixelRatioF()
            w, h = metrics.horizontalAdvance(text) + 4, metrics.height() + 2
            pixmap = QPixmap(int(w * dpr) + 1, int(h * dpr) + 1)
            pixmap.setDevicePixelRatio(dpr)
            pixmap.fill(Qt.GlobalColor.transparent)
            origin = QPointF(2, metrics.ascent() + 1)
            painter = QPainter(pixmap)
            painter.setFont(font)
            # the halo is the text drawn shifted all round it, ~14x faster than
            # stroking the text's outline (1 ms a name, too slow for a new area)
            painter.setPen(QColor(self.theme["land"]))
            for dx, dy in HALO_OFFSETS:
                painter.drawText(origin + QPointF(dx, dy), text)
            painter.setPen(QColor(self.theme["text" if major else "muted"]))
            painter.drawText(origin, text)
            painter.end()
            self.label_pixmaps[key] = pixmap
        return self.label_pixmaps[key]

    def draw_labels(self, painter: QPainter):
        for scene_pos, offset, text, tier, selected in self.labels:
            if not selected and self.scale < TIER_LABEL_SCALE[tier]:
                continue  # zoomed out past it, hidden until the next layout
            sx, sy = self.to_screen(scene_pos.x(), scene_pos.y())
            painter.drawPixmap(
                QPointF(sx, sy - 1) + offset, self.label_pixmap(text, tier == 0 or selected)
            )

    # ---- labels ----

    def layout_labels(self):
        # placed in screen space after every settle, so they stay clear of dots,
        # rail lines, the cards and each other at whatever zoom we're at
        scale = self.scale
        w, h = self.width(), self.height()
        gx, gy = self.to_screen(0, 0)
        grid = (gx % LABEL_CELL, gy % LABEL_CELL)
        occupied: set[tuple[int, int]] = set()  # cards, dots, labels: never cover
        rail_cells: set[tuple[int, int]] = set()  # only major stations may cover
        for rect in self.blocked_rects:  # a label under a card can't be read
            occupied.update(
                rect_cells(
                    rect.left() - 4,
                    rect.top() - 4,
                    rect.right() + 4,
                    rect.bottom() + 4,
                    grid,
                )
            )

        pinned = self.pinned()
        for code in self.running:  # labels go round the speaker, not over it
            badge = self.running_badge(code)
            if badge is not None:
                occupied.update(
                    rect_cells(
                        badge.left(), badge.top(), badge.right(), badge.bottom(), grid
                    )
                )

        visible = []  # (code, sx, sy, tier, radius)
        for code, x, y, tier in self.points:
            if scale < TIER_MIN_SCALE[tier] and code not in pinned:
                continue
            sx, sy = self.to_screen(x, y)
            if -20 <= sx <= w + 20 and -20 <= sy <= h + 20:
                r = self.dot_radius(tier)
                visible.append((code, sx, sy, tier, r))
                occupied.update(rect_cells(sx - r, sy - r, sx + r, sy + r, grid))

        view_rect = self.cache_rect
        for bounds, line in self.rail_lines:
            if not bounds.intersects(view_rect):
                continue
            for (x1, y1), (x2, y2) in zip(line, line[1:]):
                ax, ay = self.to_screen(x1, y1)
                bx, by = self.to_screen(x2, y2)
                if max(ax, bx) < 0 or min(ax, bx) > w or max(ay, by) < 0 or min(ay, by) > h:
                    continue
                steps = min(int(max(abs(bx - ax), abs(by - ay)) / (LABEL_CELL / 2)) + 1, 4000)
                for i in range(steps + 1):
                    px, py = ax + (bx - ax) * i / steps, ay + (by - ay) * i / steps
                    rail_cells.add(
                        (
                            int((px - grid[0]) // LABEL_CELL),
                            int((py - grid[1]) // LABEL_CELL),
                        )
                    )

        candidates = [
            v for v in visible if scale >= TIER_LABEL_SCALE[v[3]] or v[0] in pinned
        ]
        # selected and running first, then major stations, then the ones already
        # showing so a station coming into view can't push them off, then by NSG
        shown = self.label_spots
        candidates.sort(
            key=lambda v: (
                v[0] not in pinned,
                v[3],
                v[0] not in shown,
                self.stations[v[0]]["nsg"] or 99,
            )
        )

        self.labels = []
        self.label_spots = {}
        for code, sx, sy, tier, r in candidates:
            text = station_name(self.stations[code])
            metrics = QFontMetricsF(self.major_font if tier == 0 else self.label_font)
            tw, th = metrics.horizontalAdvance(text) + 4, metrics.height()
            own = set(rect_cells(sx - r, sy - r, sx + r, sy + r, grid))
            spots = [  # right, left, above, below
                (r + 4, -th / 2),
                (-r - 4 - tw, -th / 2),
                (-tw / 2, -r - 3 - th),
                (-tw / 2, r + 3),
                # then the corners, a diagonal line crosses all four above
                (r + 2, -r - 1 - th),  # up right
                (r + 2, r + 1),  # down right
                (-r - 2 - tw, -r - 1 - th),  # up left
                (-r - 2 - tw, r + 1),  # down left
            ]
            # the spot it had stays first, zooming in only makes room around it
            order = list(range(len(spots)))
            if code in shown:
                order.remove(shown[code])
                order.insert(0, shown[code])
            # clear of rail lines first; at a busy junction a major station's
            # name may sit over the lines (the halo keeps it readable)
            passes = (True, False) if tier == 0 else (True,)
            spot = None
            for avoid_rails in passes:
                for i in order:
                    ox, oy = spots[i]
                    x0, y0 = sx + ox, sy + oy
                    if x0 < 0 or y0 < 0 or x0 + tw > w or y0 + th > h:
                        continue  # would be cut off by the window edge
                    cells = rect_cells(x0, y0, x0 + tw, y0 + th, grid)
                    if all(
                        (c not in occupied or c in own)
                        and not (avoid_rails and c in rail_cells)
                        for c in cells
                    ):
                        spot = i
                        break
                if spot is not None:
                    break
            if spot is None:
                if code not in pinned:
                    continue  # no room, zooming in will make some
                spot = 0
            self.label_spots[code] = spot
            ox, oy = spots[spot]
            occupied.update(
                rect_cells(
                    sx + ox - 2, sy + oy - 1, sx + ox + tw + 2, sy + oy + th + 1, grid
                )
            )
            stn = self.stations[code]
            scene_pos = QPointF(stn["lng"], merc_y(stn["lat"]))
            self.labels.append(
                (scene_pos, QPointF(ox, oy), text, tier, code in pinned)
            )
            self.label_pixmap(text, tier == 0 or code in pinned)  # not mid-pinch

    # ---- mouse, trackpad, gestures ----

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if not self.user_moved:
            self.fit_india()
        else:
            self.settle_timer.start()

    def event(self, event) -> bool:
        kind = event.type()
        # pinches zoom around the pointer; read it from the cursor because the
        # gesture's own position isn't in the same coordinates on every path
        pointer = QPointF(self.mapFromGlobal(QCursor.pos()))
        if kind == QEvent.Type.NativeGesture:
            gesture = event.gestureType()
            if gesture == Qt.NativeGestureType.ZoomNativeGesture:
                self.native_pinch = True
                self.zoom_at(pointer, 1 + event.value())
            elif gesture == Qt.NativeGestureType.SmartZoomNativeGesture:
                self.zoom_at(pointer, SMART_ZOOM)
            elif gesture == Qt.NativeGestureType.EndNativeGesture:
                self.settle()  # fingers up, no need to wait for the timer
            return True  # also accepts Begin, so the rest of the gesture arrives
        if kind == QEvent.Type.Gesture:
            pinch = event.gesture(Qt.GestureType.PinchGesture)
            if pinch is not None and not self.native_pinch:
                self.zoom_at(pointer, pinch.scaleFactor())
                if pinch.state() == Qt.GestureState.GestureFinished:
                    self.settle()
            return True
        return super().event(event)

    def wheelEvent(self, event):
        touchpad = event.device().type() == QInputDevice.DeviceType.TouchPad
        zoom_key = event.modifiers() & (
            Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.MetaModifier
        )  # ⌘ on macOS arrives as Control
        if touchpad and not zoom_key:
            delta = event.pixelDelta()
            self.pan_by(delta.x(), delta.y())  # two fingers move the map
        elif touchpad:
            self.zoom_at(event.position(), TOUCHPAD_ZOOM ** event.pixelDelta().y())
        else:
            self.zoom_at(event.position(), WHEEL_ZOOM ** (event.angleDelta().y() / 120))
        event.accept()

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.press_pos = event.position()
        self.last_pos = event.position()
        self.dragging = False
        self.set_hover(None)

    def mouseMoveEvent(self, event):
        pos = event.position()
        if self.press_pos is None:
            self.set_hover(self.station_at(pos), pos)
            return
        moved = math.dist((pos.x(), pos.y()), (self.press_pos.x(), self.press_pos.y()))
        if not self.dragging and moved < DRAG_THRESHOLD:
            return
        if not self.dragging:
            self.dragging = True
            self.setCursor(Qt.CursorShape.ClosedHandCursor)
        delta = pos - self.last_pos
        self.last_pos = pos
        self.pan_by(delta.x(), delta.y())

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.press_pos is None:
            return
        if self.dragging:
            self.unsetCursor()
            self.settle()
        else:
            self.on_click(self.station_at(event.position()))
        self.press_pos = None
        self.dragging = False

    def mouseDoubleClickEvent(self, event):
        if self.station_at(event.position()) is None:
            self.zoom_at(event.position(), DOUBLE_CLICK_ZOOM)

    def leaveEvent(self, event):
        self.set_hover(None)
        super().leaveEvent(event)

    def station_at(self, pos: QPointF) -> str | None:
        nearest, nearest_d2 = None, CLICK_RADIUS**2
        half_w, half_h = self.width() / 2, self.height() / 2
        for code, x, y, tier in self.points:
            if self.scale < TIER_MIN_SCALE[tier]:
                continue
            ex = (x - self.cx) * self.scale + half_w - pos.x()
            if ex * ex >= nearest_d2:
                continue  # cheap reject before the full distance
            ey = (y - self.cy) * self.scale + half_h - pos.y()
            if ex * ex + ey * ey < nearest_d2:
                nearest, nearest_d2 = code, ex * ex + ey * ey
        return nearest

    def set_hover(self, code: str | None, pos: QPointF | None = None):
        if code == self.hover:
            return
        self.hover = code
        self.update()
        if code is None:
            self.unsetCursor()
            QToolTip.hideText()
            return
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        stn = self.stations[code]
        QToolTip.showText(
            self.mapToGlobal(pos.toPoint()), f"{station_name(stn)} · {code}", self
        )


class MapPicker(QWidget):
    def __init__(self, stations: dict[str, dict], layers: dict[str, list], on_pick):
        super().__init__()
        self.stations = stations
        self.on_pick = on_pick  # called with (stn_code, stn_name)
        self.on_resume = None  # shows the dashboard again, set once there is one
        self.on_stop = None  # stops the announcements, set with on_resume
        self.results: list[str] = []
        self.selected: str | None = None
        self.running: list[str] = []  # stations announcing now, set by the dashboard

        self.view = MapView(stations, layers, self.on_map_click)
        self.view.setParent(self)

        self.search_card = QFrame(self, objectName="card")
        self.search = QLineEdit(
            placeholderText="Search station name or code", objectName="search"
        )
        self.result_list = QListWidget(objectName="results")
        self.result_list.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # typing stays in search
        self.result_list.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self.result_list.hide()
        layout = QVBoxLayout(self.search_card)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(6)
        layout.addWidget(self.search)
        layout.addWidget(self.result_list)
        self.search_card.setFixedWidth(360)

        self.station_card = QFrame(self, objectName="card")
        self.card_title = QLabel(objectName="title")
        self.card_detail = QLabel(objectName="detail")
        self.start_btn = QPushButton("Start announcements", objectName="primary")
        # in its place where it's already announcing
        self.stop_btn = QPushButton("Stop announcements", objectName="secondary")
        self.return_btn = QPushButton("Return", objectName="primary")
        self.return_btn.setToolTip("Back to the announcements")
        cancel_btn = QPushButton("Cancel", objectName="secondary")
        self.start_btn.clicked.connect(self.start)
        self.stop_btn.clicked.connect(self.stop)
        self.return_btn.clicked.connect(lambda: self.on_resume())
        cancel_btn.clicked.connect(self.deselect)
        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        buttons.addWidget(self.stop_btn)
        buttons.addWidget(self.return_btn)
        buttons.addWidget(self.start_btn)
        buttons.addWidget(cancel_btn)
        buttons.addStretch()
        layout = QVBoxLayout(self.station_card)
        layout.setContentsMargins(18, 14, 18, 14)
        layout.addWidget(self.card_title)
        layout.addWidget(self.card_detail)
        layout.addSpacing(6)
        layout.addLayout(buttons)
        self.station_card.hide()

        # where announcements are running, and the way back to them
        self.running_card = QFrame(self, objectName="card")
        self.running_name = QPushButton(objectName="secondary")
        self.running_name.setIcon(icon("volume"))
        self.running_name.setToolTip("Show it on the map")
        self.running_name.clicked.connect(
            lambda: self.running and self.view.fly_to(self.running[0])
        )
        return_btn = QPushButton("Return", objectName="primary")
        return_btn.setToolTip("Back to the announcements")
        return_btn.setIcon(icon("return"))
        # the card only shows once the dashboard is up and on_resume is set
        return_btn.clicked.connect(lambda: self.on_resume())
        stop_btn = QPushButton("Stop", objectName="secondary")
        stop_btn.setIcon(icon("stop"))
        stop_btn.setToolTip("Stop the announcements")
        stop_btn.clicked.connect(self.stop)
        layout = QHBoxLayout(self.running_card)
        layout.setContentsMargins(10, 10, 10, 10)
        layout.setSpacing(8)
        layout.addWidget(self.running_name)
        layout.addWidget(stop_btn)
        layout.addWidget(return_btn)
        self.running_card.hide()

        self.brand_card = BrandCard(self)

        self.controls = QFrame(self, objectName="controls")
        layout = QVBoxLayout(self.controls)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)
        for name, text, tip, action in (
            (
                "zoom_in",
                "Zoom in",
                "Zoom in",
                lambda: self.view.zoom(WHEEL_ZOOM**2, under_mouse=False),
            ),
            (
                "zoom_out",
                "Zoom out",
                "Zoom out",
                lambda: self.view.zoom(WHEEL_ZOOM**-2, under_mouse=False),
            ),
            ("fit_india", "India", "Show all of India", self.view.fit_india),
        ):
            btn = QToolButton(toolTip=tip, objectName="zoom")
            btn.setIconSize(ZOOM_ICON)
            set_icon(btn, name, text)
            btn.clicked.connect(action)
            layout.addWidget(btn)

        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(SEARCH_DELAY_MS)
        self.search_timer.timeout.connect(self.run_search)
        self.search.textChanged.connect(lambda _: self.search_timer.start())
        self.result_list.itemClicked.connect(
            lambda item: self.choose(self.result_list.row(item))
        )
        self.search.installEventFilter(self)

        zoom_in = lambda: self.view.zoom(WHEEL_ZOOM, under_mouse=False)  # noqa: E731
        zoom_out = lambda: self.view.zoom(1 / WHEEL_ZOOM, under_mouse=False)  # noqa: E731
        shortcuts = (
            (QKeySequence.StandardKey.Find, self.focus_search),
            (QKeySequence(Qt.Key.Key_Escape), self.on_escape),
            (QKeySequence(Qt.Key.Key_Return), self.on_return),
            (QKeySequence(Qt.Key.Key_Enter), self.on_return),
            (QKeySequence(Qt.Key.Key_Plus), zoom_in),
            (QKeySequence(Qt.Key.Key_Equal), zoom_in),
            (QKeySequence(Qt.Key.Key_Minus), zoom_out),
        )
        for key, action in shortcuts:
            QShortcut(key, self).activated.connect(action)

        hints = QGuiApplication.styleHints()
        hints.colorSchemeChanged.connect(lambda _: self.apply_theme())
        self.apply_theme()

    # ---- layout and theme ----

    def apply_theme(self):
        theme = current_theme()
        QApplication.instance().setStyleSheet(theme_stylesheet(theme))
        self.view.apply_theme(theme)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.view.setGeometry(0, 0, self.width(), self.height())
        self.place_overlays()

    def place_overlays(self):
        w, h = self.width(), self.height()
        self.search_card.adjustSize()
        self.search_card.move(16, 16)
        self.brand_card.adjustSize()
        self.brand_card.move(
            w - self.brand_card.width() - 16, h - self.brand_card.height() - 16
        )
        self.controls.adjustSize()
        self.controls.move(
            w - self.controls.width() - 16,
            self.brand_card.y() - self.controls.height() - 12,  # above the brand
        )
        self.station_card.adjustSize()
        self.station_card.move(
            (w - self.station_card.width()) // 2, h - self.station_card.height() - 40
        )
        self.running_card.adjustSize()
        self.running_card.move(w - self.running_card.width() - 16, 16)
        overlays = (
            self.search_card,
            self.controls,
            self.station_card,
            self.running_card,
            self.brand_card,
        )
        for overlay in overlays:
            overlay.raise_()
        self.view.blocked_rects = [o.geometry() for o in overlays if o.isVisible()]
        self.view.layout_labels()
        self.view.update()

    # ---- search ----

    def focus_search(self):
        self.search.setFocus()
        self.search.selectAll()

    def run_search(self):
        self.results = search_stations(self.search.text(), self.stations)
        self.result_list.clear()
        for code in self.results:
            stn = self.stations[code]
            note = "" if stn["lat"] is not None else "  ·  not on map"
            self.result_list.addItem(f"{station_name(stn)}  ·  {code}{note}")
        if self.results:
            self.result_list.setCurrentRow(0)
            rows = self.result_list.sizeHintForRow(0) * len(self.results)
            self.result_list.setFixedHeight(rows + 4)
            self.result_list.show()
        else:
            self.result_list.hide()
        self.place_overlays()

    def move_result(self, step: int):
        if self.results:
            row = (self.result_list.currentRow() + step) % len(self.results)
            self.result_list.setCurrentRow(row)

    def choose(self, row: int):
        if not 0 <= row < len(self.results):
            return
        code = self.results[row]
        self.hide_results()
        self.view.fly_to(code)
        self.select(code)

    def hide_results(self):
        self.results = []
        self.result_list.hide()
        self.place_overlays()

    def eventFilter(self, obj, event) -> bool:
        if obj is self.search and event.type() == QEvent.Type.KeyPress:
            if event.key() == Qt.Key.Key_Down:
                self.move_result(1)
                return True
            if event.key() == Qt.Key.Key_Up:
                self.move_result(-1)
                return True
        return super().eventFilter(obj, event)

    def on_return(self):
        if self.search_timer.isActive():
            self.search_timer.stop()
            self.run_search()  # Enter pressed before the delayed search ran
        if self.search.hasFocus() and self.results:
            self.choose(self.result_list.currentRow())
        elif self.selected:
            self.start()

    def on_escape(self):
        if self.results:
            self.hide_results()
        elif self.search.hasFocus() and self.search.text():
            self.search.clear()
        else:
            self.deselect()

    # ---- selection ----

    def on_map_click(self, code: str | None):
        self.hide_results()
        self.view.setFocus()  # out of the search box
        if code:
            self.select(code)
        else:
            self.deselect()

    def select(self, code: str):
        self.selected = code
        stn = self.stations[code]
        details = [code, nsg_label(stn["nsg"]), stn.get("state")]
        if stn["lat"] is None:
            details.append("location unknown")
        self.card_title.setText(station_name(stn))
        self.card_detail.setText("  ·  ".join(d for d in details if d))
        # where it's already announcing, stop it or go back to it
        running = code in self.running
        self.start_btn.setVisible(not running)
        self.stop_btn.setVisible(running)
        self.return_btn.setVisible(running)
        self.station_card.show()
        self.place_overlays()
        self.view.select(code)

    def deselect(self):
        self.selected = None
        self.station_card.hide()
        self.place_overlays()
        self.view.select(None)

    def set_running(self, codes: list[str]):
        # the dashboard says where it's announcing before it shows the map
        self.running = [code for code in codes if code in self.stations]
        self.view.set_running(self.running)
        if self.running:
            names = ", ".join(
                f"{station_name(self.stations[code])} ({code})" for code in self.running
            )
            self.running_name.setText(f"Announcing at {names}")
            self.running_card.show()
            self.view.fly_to(self.running[0])
        else:
            self.running_card.hide()
        self.place_overlays()

    def stop(self):
        # the buttons only show while something runs, so on_stop is set by then
        self.on_stop()
        self.set_running([])
        if self.selected:
            self.select(self.selected)  # its card goes back to Start

    def start(self):
        if self.selected:
            self.on_pick(self.selected, self.stations[self.selected]["name"])
