# -*- coding: utf-8 -*-
"""
AP Toos - Dividir Polígono
© Alessandro Pimentel 2026, Especialista em Geoprocessamento

Divide cada feição de uma camada de polígonos por seis métodos:
quadrículas, áreas iguais, faixas paralelas, Voronoi, porcentagem e
divisão irregular (linhas de corte / zonas).

Os cálculos são feitos em metros: se a camada estiver em um SRC projetado
em metros ele é usado; caso contrário (ex.: SIRGAS 2000 geográfico) usa-se
uma projeção Azimutal Equivalente de Lambert centrada na camada, que
preserva as áreas. O resultado volta ao SRC da camada de entrada.
"""

import math

from qgis.core import (
    QgsProcessingAlgorithm,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterEnum,
    QgsProcessingParameterNumber,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterString,
    QgsProcessingParameterField,
    QgsProcessingParameterFeatureSink,
    QgsProcessingLayerPostProcessorInterface,
    QgsProcessingException,
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsCsException,
    QgsFeature,
    QgsFields,
    QgsGeometry,
    QgsPointXY,
    QgsRectangle,
    QgsVectorLayer,
    QgsLineSymbol,
    QgsArrowSymbolLayer,
    QgsSingleSymbolRenderer,
)
from qgis.PyQt.QtCore import QCoreApplication
from qgis.PyQt.QtGui import QColor

from ..compat import (
    FIELD_TYPE_INT,
    FIELD_TYPE_DOUBLE,
    FIELD_TYPE_STRING,
    SOURCE_TYPE_VECTOR_POLYGON,
    SOURCE_TYPE_VECTOR_POINT,
    SOURCE_TYPE_VECTOR_LINE,
    NUMBER_DOUBLE,
    NUMBER_INTEGER,
    WKB_MULTIPOLYGON,
    WKB_LINESTRING,
    GEOM_TYPE_POLYGON,
    DISTANCE_METERS,
    SINK_FAST_INSERT,
    SAFE_NULL,
    is_null,
    create_qgs_field,
)

# Métodos (ordem do parâmetro METHOD)
M_GRID, M_EQUAL_AREA, M_STRIPS, M_VORONOI, M_PERCENT, M_IRREGULAR = range(6)
METHOD_NAMES = ('QUADRICULAS', 'AREAS_IGUAIS', 'FAIXAS', 'VORONOI', 'PORCENTAGEM', 'IRREGULAR')

MAX_PARTS = 10000          # limite de partes por feição (áreas iguais, %, Voronoi, faixas)
MAX_GRID_CELLS = 250000    # limite de células avaliadas por feição (quadrículas)
MIN_PIECE_AREA = 1e-6      # m²: abaixo disso o pedaço é ruído numérico
BISECTION_STEPS = 64


# ---------------------------------------------------------------------------
# Geometria
# ---------------------------------------------------------------------------
def _flatten_polygons(geom, out):
    """Acrescenta em `out` as partes poligonais (simples) de qualquer geometria."""
    if geom is None or geom.isEmpty():
        return
    if not geom.isMultipart():
        if geom.type() == GEOM_TYPE_POLYGON:
            out.append(geom)
        return
    for part in geom.asGeometryCollection():
        _flatten_polygons(part, out)


def polygonal(geom, min_area=MIN_PIECE_AREA):
    """Retorna só a parte poligonal de `geom` (descarta linhas, pontos e lascas) ou None."""
    parts = []
    _flatten_polygons(geom, parts)
    parts = [p for p in parts if p.area() > min_area]
    if not parts:
        return None
    if len(parts) == 1:
        return QgsGeometry(parts[0])
    return QgsGeometry.collectGeometry(parts)


class Frame:
    """Sistema local (s, t): s ao longo do azimute, t perpendicular (90° à direita).

    Azimute em graus a partir do Norte, sentido horário. Para azimute 0 o eixo s
    aponta para o Norte e t para o Leste; para 90, s aponta para o Leste e t para o Sul.
    """

    def __init__(self, azimuth_deg, origin):
        a = math.radians(azimuth_deg)
        self.dx, self.dy = math.sin(a), math.cos(a)
        self.nx, self.ny = math.cos(a), -math.sin(a)
        self.ox, self.oy = origin.x(), origin.y()

    def st(self, x, y):
        rx, ry = x - self.ox, y - self.oy
        return rx * self.dx + ry * self.dy, rx * self.nx + ry * self.ny

    def xy(self, s, t):
        return QgsPointXY(self.ox + s * self.dx + t * self.nx,
                          self.oy + s * self.dy + t * self.ny)

    def extent(self, geom):
        smin = tmin = float('inf')
        smax = tmax = float('-inf')
        for v in geom.vertices():
            s, t = self.st(v.x(), v.y())
            smin, smax = min(smin, s), max(smax, s)
            tmin, tmax = min(tmin, t), max(tmax, t)
        return smin, smax, tmin, tmax

    def rect(self, s1, s2, t1, t2):
        ring = [self.xy(s1, t1), self.xy(s2, t1), self.xy(s2, t2), self.xy(s1, t2), self.xy(s1, t1)]
        return QgsGeometry.fromPolygonXY([ring])


def _prepared(geom):
    engine = QgsGeometry.createGeometryEngine(geom.constGet())
    engine.prepareGeometry()
    return engine


def split_by_targets(geom, azimuth, targets, feedback=None):
    """Corta `geom` por linhas paralelas ao azimuto, em sequência ao longo do eixo t,
    de modo que cada pedaço tenha a área de `targets` (m²). O último pedaço recebe o
    que sobrar. Retorna a lista de pedaços na ordem (podem conter None)."""
    if len(targets) <= 1:
        return [geom]
    frame = Frame(azimuth, geom.boundingBox().center())
    smin, smax, tmin, tmax = frame.extent(geom)
    pad = max(smax - smin, tmax - tmin) * 0.05 + 1.0
    s1, s2, t_lo, t_hi = smin - pad, smax + pad, tmin - pad, tmax + pad
    tol = max(geom.area() * 1e-9, 1e-6)

    pieces = []
    remaining = geom
    t_prev = tmin
    for target in targets[:-1]:
        if feedback is not None and feedback.isCanceled():
            break
        if remaining is None:
            pieces.append(None)
            continue
        lo, hi = t_prev, tmax
        piece = None
        cut = hi
        for _step in range(BISECTION_STEPS):
            cut = (lo + hi) / 2.0
            piece = remaining.intersection(frame.rect(s1, s2, t_lo, cut))
            area = piece.area()
            if abs(area - target) <= tol:
                break
            if area < target:
                lo = cut
            else:
                hi = cut
        pieces.append(polygonal(piece))
        remaining = polygonal(remaining.intersection(frame.rect(s1, s2, cut, t_hi)))
        t_prev = cut
    pieces.append(remaining)
    return pieces


def split_blocks(geom, azimuth, targets, feedback=None):
    """Áreas definidas em `targets` arranjadas em blocos compactos: primeiro faixas
    ao longo do azimute, depois cada faixa cortada na perpendicular (zigue-zague)."""
    n = len(targets)
    if n <= 1:
        return [geom]
    frame = Frame(azimuth, geom.boundingBox().center())
    smin, smax, tmin, tmax = frame.extent(geom)
    length = max(smax - smin, 1e-9)
    width = max(tmax - tmin, 1e-9)
    k = int(round(math.sqrt(n * width / length)))
    k = max(1, min(n, k))
    base, extra = divmod(n, k)
    groups, start = [], 0
    for i in range(k):
        size = base + (1 if i < extra else 0)
        groups.append(targets[start:start + size])
        start += size

    strips = split_by_targets(geom, azimuth, [sum(g) for g in groups], feedback)
    result = []
    for idx, (strip, group) in enumerate(zip(strips, groups)):
        if strip is None:
            result.extend([None] * len(group))
            continue
        # Zigue-zague: faixas ímpares numeradas no sentido oposto
        sub_az = azimuth + 90.0 if idx % 2 == 0 else azimuth - 90.0
        result.extend(split_by_targets(strip, sub_az, group, feedback))
    return result


def split_grid(geom, azimuth, cell_w, cell_h, keep_partial=True,
               ncols=None, nrows=None, feedback=None):
    """Quadrículas cell_w (perpendicular ao azimute) x cell_h (ao longo do azimute),
    alinhadas ao canto da extensão da feição, numeradas por linhas."""
    frame = Frame(azimuth, geom.boundingBox().center())
    smin, smax, tmin, tmax = frame.extent(geom)
    if ncols is None:
        ncols = max(1, int(math.ceil((tmax - tmin) / cell_w - 1e-9)))
    if nrows is None:
        nrows = max(1, int(math.ceil((smax - smin) / cell_h - 1e-9)))
    if ncols * nrows > MAX_GRID_CELLS:
        raise ValueError(ncols * nrows)
    engine = _prepared(geom)
    cell_area = cell_w * cell_h
    pieces = []
    for r in range(nrows):
        if feedback is not None and feedback.isCanceled():
            break
        s_top = smax - r * cell_h
        for c in range(ncols):
            t_left = tmin + c * cell_w
            cell = frame.rect(s_top - cell_h, s_top, t_left, t_left + cell_w)
            if not engine.intersects(cell.constGet()):
                continue
            if engine.contains(cell.constGet()):
                pieces.append(cell)
                continue
            piece = polygonal(geom.intersection(cell))
            if piece is None:
                continue
            if not keep_partial and piece.area() < cell_area * (1.0 - 1e-6):
                continue
            pieces.append(piece)
    return pieces


def split_strips(geom, azimuth, width=None, count=None, feedback=None):
    """Faixas paralelas ao azimute, de largura fixa ou em número definido (largura igual)."""
    frame = Frame(azimuth, geom.boundingBox().center())
    smin, smax, tmin, tmax = frame.extent(geom)
    span = tmax - tmin
    if count:
        width = span / count
    else:
        count = max(1, int(math.ceil(span / width - 1e-9)))
    if count > MAX_PARTS:
        raise ValueError(count)
    pad = max(smax - smin, span) * 0.05 + 1.0
    engine = _prepared(geom)
    pieces = []
    for i in range(count):
        if feedback is not None and feedback.isCanceled():
            break
        band = frame.rect(smin - pad, smax + pad, tmin + i * width, tmin + (i + 1) * width)
        if not engine.intersects(band.constGet()):
            continue
        piece = polygonal(geom.intersection(band))
        if piece is not None:
            pieces.append(piece)
    return pieces


def _dedupe(points, tol=1e-6):
    seen, out = set(), []
    for p in points:
        key = (round(p.x() / tol), round(p.y() / tol))
        if key not in seen:
            seen.add(key)
            out.append(QgsPointXY(p))
    return out


def split_voronoi(geom, seeds, lloyd_iterations=0, feedback=None):
    """Setores de Voronoi dos pontos `seeds` recortados pela feição. Com iterações de
    Lloyd os pontos migram para o centróide do próprio setor (setores mais regulares).
    Retorna os setores na ordem dos pontos."""
    seeds = _dedupe(seeds)
    if len(seeds) < 2:
        return [geom]
    bbox = QgsRectangle(geom.boundingBox())
    bbox.grow(max(bbox.width(), bbox.height()) * 0.2 + 1.0)
    extent = QgsGeometry.fromRect(bbox)
    engine = _prepared(geom)

    cells = []
    for iteration in range(lloyd_iterations + 1):
        if feedback is not None and feedback.isCanceled():
            break
        diagram = QgsGeometry.fromMultiPointXY(seeds).voronoiDiagram(extent)
        raw = diagram.asGeometryCollection()
        cells = []
        for p in seeds:
            owner = None
            for cand in raw:
                if cand.contains(p):
                    owner = cand
                    break
            cells.append(polygonal(geom.intersection(owner)) if owner is not None else None)
        if iteration == lloyd_iterations:
            break
        moved = []
        for p, cell in zip(seeds, cells):
            if cell is None:
                moved.append(p)
                continue
            c = cell.centroid()
            if not engine.contains(c.constGet()):
                c = cell.pointOnSurface()
            moved.append(c.asPoint())
        seeds = moved
    return cells


def _extend_line(line, distance):
    if distance <= 0:
        return [line]
    out = []
    for part in line.asGeometryCollection():
        extended = part.extendLine(distance, distance)
        out.append(extended if not extended.isEmpty() else part)
    return out


def split_irregular(geom, zones, lines, feedback=None):
    """Divide por zonas (polígonos com valor de critério) e por linhas de corte
    (rios, estradas, limites...). Retorna lista de (geometria, valor_da_zona)."""
    parts = []
    if zones:
        engine = _prepared(geom)
        covered = []
        for zgeom, zvalue in zones:
            if not engine.intersects(zgeom.constGet()):
                continue
            inter = polygonal(geom.intersection(zgeom))
            if inter is not None:
                parts.append((inter, zvalue))
                covered.append(zgeom)
        if covered:
            rest = polygonal(geom.difference(QgsGeometry.unaryUnion(covered)))
            if rest is not None:
                parts.append((rest, None))
        else:
            parts.append((geom, None))
    else:
        parts.append((geom, None))

    if not lines:
        return parts

    result = []
    for part, zvalue in parts:
        if feedback is not None and feedback.isCanceled():
            break
        engine = _prepared(part)
        cutters = [ln for ln in lines if engine.intersects(ln.constGet())]
        if not cutters:
            result.append((part, zvalue))
            continue
        boundary = QgsGeometry(part.constGet().boundary())
        noded = QgsGeometry.unaryUnion([boundary] + [ln.intersection(part) for ln in cutters])
        faces = QgsGeometry.polygonize([noded])
        pieces = []
        for face in faces.asGeometryCollection():
            if face.area() <= MIN_PIECE_AREA:
                continue
            inner = face.pointOnSurface()  # manter referência: constGet() não é dono
            if engine.contains(inner.constGet()):
                pieces.append(face)
        if not pieces:
            result.append((part, zvalue))
        else:
            result.extend((p, zvalue) for p in pieces)
    return result


def merge_small(pieces, min_area):
    """Une cada pedaço menor que `min_area` ao vizinho com a maior fronteira comum."""
    items = [[g, z] for g, z in pieces]
    if min_area <= 0:
        return [tuple(it) for it in items]
    isolated = set()  # id() dos pedaços pequenos sem vizinho (ficam como estão)
    while len(items) > 1:
        small = [i for i, it in enumerate(items)
                 if it[0].area() < min_area and id(it) not in isolated]
        if not small:
            break
        i = min(small, key=lambda k: items[k][0].area())
        geom = items[i][0]
        probe = geom.buffer(max(math.sqrt(geom.area()) * 1e-4, 1e-3), 2)
        best, best_score = None, 0.0
        for j, other in enumerate(items):
            if j == i:
                continue
            score = other[0].intersection(probe).area()
            if score > best_score:
                best, best_score = j, score
        if best is None:
            isolated.add(id(items[i]))
            continue
        merged = polygonal(QgsGeometry.unaryUnion([items[best][0], geom]))
        if merged is not None:
            items[best][0] = merged
        del items[i]
    return [tuple(it) for it in items]


def parse_percentages(text):
    """'50; 30; 20' -> [50.0, 30.0, 20.0]. Aceita vírgula decimal. Erro -> ValueError."""
    values = []
    for token in (text or '').replace('\n', ';').split(';'):
        token = token.strip().replace('%', '').replace(',', '.')
        if not token:
            continue
        value = float(token)
        if not value > 0:
            raise ValueError(token)
        values.append(value)
    if not values:
        raise ValueError(text)
    return values


# ---------------------------------------------------------------------------
# Estilo da camada de direção (seta)
# ---------------------------------------------------------------------------
class _ArrowStyler(QgsProcessingLayerPostProcessorInterface):
    """Aplica uma seta vermelha à camada de direção ao ser carregada no projeto."""

    def postProcessLayer(self, layer, context, feedback):
        if not isinstance(layer, QgsVectorLayer):
            return
        arrow = QgsArrowSymbolLayer()
        arrow.setIsCurved(False)
        arrow.setIsRepeated(False)
        arrow.setArrowWidth(1.2)
        arrow.setArrowStartWidth(1.2)
        arrow.setHeadLength(4.0)
        arrow.setHeadThickness(3.0)
        sub = arrow.subSymbol()
        if sub is not None:
            sub.setColor(QColor(220, 30, 30))
        symbol = QgsLineSymbol()
        symbol.changeSymbolLayer(0, arrow)
        layer.setRenderer(QgsSingleSymbolRenderer(symbol))
        layer.triggerRepaint()


class PolygonDivider(QgsProcessingAlgorithm):
    """Dividir Polígono - quadrículas, áreas iguais, faixas, Voronoi, porcentagem e irregular."""

    INPUT = 'INPUT'
    METHOD = 'METHOD'
    DIRECTION = 'DIRECTION'
    AZIMUTH = 'AZIMUTH'
    NUM_PARTS = 'NUM_PARTS'
    GRID_MODE = 'GRID_MODE'
    CELL_WIDTH = 'CELL_WIDTH'
    CELL_HEIGHT = 'CELL_HEIGHT'
    KEEP_PARTIAL = 'KEEP_PARTIAL'
    AREA_MODE = 'AREA_MODE'
    PART_AREA_HA = 'PART_AREA_HA'
    REMAINDER = 'REMAINDER'
    SHAPE = 'SHAPE'
    STRIP_MODE = 'STRIP_MODE'
    STRIP_WIDTH = 'STRIP_WIDTH'
    SEED_POINTS = 'SEED_POINTS'
    RANDOM_SEED = 'RANDOM_SEED'
    LLOYD_ITER = 'LLOYD_ITER'
    PERCENTAGES = 'PERCENTAGES'
    CUT_LINES = 'CUT_LINES'
    LINE_EXTEND = 'LINE_EXTEND'
    ZONES = 'ZONES'
    ZONE_FIELD = 'ZONE_FIELD'
    MIN_AREA_HA = 'MIN_AREA_HA'
    OUTPUT = 'OUTPUT'
    DIRECTION_OUTPUT = 'DIRECTION_OUTPUT'

    _styler = None  # mantém o pós-processador vivo até o QGIS carregar a camada

    def tr(self, text):
        return QCoreApplication.translate('PolygonDivider', text)

    def name(self):
        return 'polygon_divider'

    def displayName(self):
        return self.tr('Dividir Polígono')

    def group(self):
        return self.tr('Vetores')

    def groupId(self):
        return 'vetores'

    def createInstance(self):
        return PolygonDivider()

    def shortHelpString(self):
        return self.tr(
            "Divide cada polígono da camada de entrada pelo método escolhido. "
            "Os parâmetros de cada método estão marcados entre colchetes; os demais são ignorados.\n\n"
            "<b>Quadrículas de dimensões iguais</b>: grade com largura x altura definidas (m) "
            "ou automática (informe o número de quadrículas desejado: a grade é ajustada à extensão "
            "da feição, com células iguais). Células da borda são recortadas pelo limite, a menos que "
            "'Manter quadrículas parciais' esteja desmarcado. Com azimute personalizado a grade é rotacionada.\n\n"
            "<b>Áreas iguais</b>: partes com a mesma área (ex.: 10 ha cada) ou um número de partes, "
            "independentemente do formato. A sobra pode virar uma parte própria ou ser distribuída. "
            "Formato 'Blocos compactos' gera partes mais próximas de quadrados; 'Faixas' gera tiras "
            "na direção escolhida.\n\n"
            "<b>Faixas paralelas</b>: faixas horizontais (Leste-Oeste), verticais (Norte-Sul) ou "
            "seguindo um azimute (graus a partir do Norte, sentido horário), por largura (m) ou número de faixas.\n\n"
            "<b>Voronoi</b>: setores de influência a partir de uma camada de pontos ou de pontos aleatórios "
            "gerados dentro do polígono (número de partes + semente). As iterações de regularização (Lloyd) "
            "deixam os setores mais uniformes.\n\n"
            "<b>Porcentagem</b>: partes com as porcentagens informadas, separadas por ponto e vírgula "
            "(ex.: 50; 30; 20). Se a soma for menor que 100 a sobra vira mais uma parte.\n\n"
            "<b>Irregular</b>: divide respeitando limites e feições do projeto: zonas (polígonos com um "
            "campo de critério, ex.: APP, reserva, uso do solo) e/ou linhas de corte (rios, estradas, cercas). "
            "Linhas que não alcançam o limite podem ser prolongadas. Pedaços menores que a área mínima são "
            "unidos ao vizinho com maior fronteira comum.\n\n"
            "<b>Direção (visualização)</b>: saída opcional com uma seta por feição indicando o azimute usado "
            "nas quadrículas, áreas iguais, faixas e porcentagem. Use-a para conferir a direção antes do resultado final.\n\n"
            "Campos de saída: atributos originais + PARTE, METODO, AREA_HA e PERC (% da feição); ZONA na divisão "
            "irregular com campo de critério. As áreas são planas, em metros, no SRC da camada se ele for projetado "
            "em metros; caso contrário, em uma projeção equivalente (Lambert) centrada na camada.\n\n"
            "Copyright: © Alessandro Pimentel 2026, Especialista em Geoprocessamento"
        )

    # ------------------------------------------------------------------
    def initAlgorithm(self, config=None):
        t = self.tr
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.INPUT, t('Camada de polígonos'), [SOURCE_TYPE_VECTOR_POLYGON]))
        self.addParameter(QgsProcessingParameterEnum(
            self.METHOD, t('Método de divisão'),
            options=[t('Quadrículas de dimensões iguais'), t('Áreas iguais'), t('Faixas paralelas'),
                     t('Diagrama de Voronoi'), t('Porcentagem'), t('Irregular (limites, feições e critérios)')],
            defaultValue=M_EQUAL_AREA))
        self.addParameter(QgsProcessingParameterEnum(
            self.DIRECTION, t('Direção [quadrículas, áreas iguais, faixas, porcentagem]'),
            options=[t('Horizontal (Leste-Oeste)'), t('Vertical (Norte-Sul)'), t('Azimute personalizado')],
            defaultValue=1))
        self.addParameter(QgsProcessingParameterNumber(
            self.AZIMUTH, t('Azimute personalizado (graus, a partir do Norte, horário)'),
            type=NUMBER_DOUBLE, defaultValue=45.0, minValue=0.0, maxValue=360.0))
        self.addParameter(QgsProcessingParameterNumber(
            self.NUM_PARTS, t('Número de partes / quadrículas / faixas / pontos aleatórios'),
            type=NUMBER_INTEGER, defaultValue=4, minValue=1, maxValue=MAX_PARTS))

        self.addParameter(QgsProcessingParameterEnum(
            self.GRID_MODE, t('[Quadrículas] Dimensão'),
            options=[t('Tamanho definido (largura x altura)'), t('Automática (pelo número de quadrículas)')],
            defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber(
            self.CELL_WIDTH, t('[Quadrículas] Largura da quadrícula (m)'),
            type=NUMBER_DOUBLE, defaultValue=100.0, minValue=0.01))
        self.addParameter(QgsProcessingParameterNumber(
            self.CELL_HEIGHT, t('[Quadrículas] Altura da quadrícula (m)'),
            type=NUMBER_DOUBLE, defaultValue=100.0, minValue=0.01))
        self.addParameter(QgsProcessingParameterBoolean(
            self.KEEP_PARTIAL, t('[Quadrículas] Manter quadrículas parciais na borda'), defaultValue=True))

        self.addParameter(QgsProcessingParameterEnum(
            self.AREA_MODE, t('[Áreas iguais] Critério'),
            options=[t('Área de cada parte (ha)'), t('Número de partes')], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber(
            self.PART_AREA_HA, t('[Áreas iguais] Área de cada parte (ha)'),
            type=NUMBER_DOUBLE, defaultValue=10.0, minValue=0.0001))
        self.addParameter(QgsProcessingParameterEnum(
            self.REMAINDER, t('[Áreas iguais] Sobra de área'),
            options=[t('Criar uma parte com a sobra'), t('Distribuir a sobra entre as partes')], defaultValue=0))
        self.addParameter(QgsProcessingParameterEnum(
            self.SHAPE, t('[Áreas iguais / Porcentagem] Formato das partes'),
            options=[t('Blocos compactos'), t('Faixas na direção escolhida')], defaultValue=0))

        self.addParameter(QgsProcessingParameterEnum(
            self.STRIP_MODE, t('[Faixas] Critério'),
            options=[t('Largura da faixa (m)'), t('Número de faixas')], defaultValue=0))
        self.addParameter(QgsProcessingParameterNumber(
            self.STRIP_WIDTH, t('[Faixas] Largura da faixa (m)'),
            type=NUMBER_DOUBLE, defaultValue=100.0, minValue=0.01))

        self.addParameter(QgsProcessingParameterFeatureSource(
            self.SEED_POINTS, t('[Voronoi] Pontos geradores (vazio = pontos aleatórios)'),
            [SOURCE_TYPE_VECTOR_POINT], optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.RANDOM_SEED, t('[Voronoi] Semente dos pontos aleatórios (repetível)'),
            type=NUMBER_INTEGER, defaultValue=1, minValue=1))
        self.addParameter(QgsProcessingParameterNumber(
            self.LLOYD_ITER, t('[Voronoi] Iterações de regularização (Lloyd)'),
            type=NUMBER_INTEGER, defaultValue=5, minValue=0, maxValue=50))

        self.addParameter(QgsProcessingParameterString(
            self.PERCENTAGES, t('[Porcentagem] Porcentagens separadas por ";" (ex.: 50; 30; 20)'),
            defaultValue='50; 30; 20'))

        self.addParameter(QgsProcessingParameterFeatureSource(
            self.CUT_LINES, t('[Irregular] Linhas de corte (rios, estradas, limites)'),
            [SOURCE_TYPE_VECTOR_LINE], optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.LINE_EXTEND, t('[Irregular] Prolongar as linhas de corte em (m)'),
            type=NUMBER_DOUBLE, defaultValue=0.0, minValue=0.0))
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.ZONES, t('[Irregular] Zonas / feições de critério (polígonos)'),
            [SOURCE_TYPE_VECTOR_POLYGON], optional=True))
        self.addParameter(QgsProcessingParameterField(
            self.ZONE_FIELD, t('[Irregular] Campo de critério das zonas'),
            parentLayerParameterName=self.ZONES, optional=True))
        self.addParameter(QgsProcessingParameterNumber(
            self.MIN_AREA_HA, t('[Irregular] Área mínima da parte (ha, 0 = não unir)'),
            type=NUMBER_DOUBLE, defaultValue=0.0, minValue=0.0))

        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, t('Polígonos divididos')))
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.DIRECTION_OUTPUT, t('Direção da divisão (visualização)'),
            optional=True, createByDefault=False))

    # ------------------------------------------------------------------
    @staticmethod
    def _work_crs(source, context):
        """SRC de trabalho em metros (ver docstring do módulo)."""
        crs = source.sourceCrs()
        if crs.isValid() and not crs.isGeographic() and crs.mapUnits() == DISTANCE_METERS:
            return crs
        extent = source.sourceExtent()
        center = QgsPointXY(extent.center())
        if crs.isValid() and not crs.isGeographic():
            to_geo = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem('EPSG:4326'),
                                            context.transformContext())
            center = to_geo.transform(center)
        lat = max(-89.0, min(89.0, center.y()))
        lon = max(-180.0, min(180.0, center.x()))
        return QgsCoordinateReferenceSystem.fromProj(
            '+proj=laea +lat_0={:.6f} +lon_0={:.6f} +x_0=0 +y_0=0 +datum=WGS84 '
            '+units=m +no_defs'.format(lat, lon))

    @staticmethod
    def _unique(fields, name):
        final, i = name, 1
        while fields.indexOf(final) != -1:
            final = '{}_{}'.format(name, i)
            i += 1
        return final

    @staticmethod
    def _load_geoms(source, to_work):
        """Lê (geometria no SRC de trabalho, feição) de uma camada auxiliar."""
        out = []
        for feat in source.getFeatures():
            g = feat.geometry()
            if g is None or g.isEmpty():
                continue
            g = QgsGeometry(g)
            if to_work is not None:
                g.transform(to_work)
            out.append((g, feat))
        return out

    def _azimuth(self, parameters, context):
        direction = self.parameterAsEnum(parameters, self.DIRECTION, context)
        if direction == 0:
            return 90.0
        if direction == 1:
            return 0.0
        return self.parameterAsDouble(parameters, self.AZIMUTH, context) % 360.0

    # ------------------------------------------------------------------
    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException(self.tr('Não foi possível carregar a camada de entrada.'))

        method = self.parameterAsEnum(parameters, self.METHOD, context)
        azimuth = self._azimuth(parameters, context)
        n_parts = self.parameterAsInt(parameters, self.NUM_PARTS, context)

        # ---------- validação específica de cada método ----------
        percentages = None
        if method == M_PERCENT:
            text = self.parameterAsString(parameters, self.PERCENTAGES, context)
            try:
                percentages = parse_percentages(text)
            except ValueError:
                raise QgsProcessingException(self.tr(
                    'Porcentagens inválidas: "{}". Use números positivos separados por ";" (ex.: 50; 30; 20).'
                ).format(text))
            total_pct = sum(percentages)
            if total_pct > 100.0 + 1e-6:
                raise QgsProcessingException(self.tr(
                    'A soma das porcentagens é {:.4g}%, maior que 100%.').format(total_pct))
            if total_pct < 100.0 - 1e-6:
                percentages.append(100.0 - total_pct)
                feedback.pushInfo(self.tr('Soma {:.4g}%: a sobra de {:.4g}% será a última parte.').format(
                    total_pct, 100.0 - total_pct))
            if len(percentages) > MAX_PARTS:
                raise QgsProcessingException(self.tr('Número de partes acima do limite ({}).').format(MAX_PARTS))

        cut_src = zones_src = seed_src = None
        if method == M_IRREGULAR:
            cut_src = self.parameterAsSource(parameters, self.CUT_LINES, context)
            zones_src = self.parameterAsSource(parameters, self.ZONES, context)
            if cut_src is None and zones_src is None:
                raise QgsProcessingException(self.tr(
                    'Na divisão irregular informe as linhas de corte e/ou a camada de zonas.'))
        if method == M_VORONOI:
            seed_src = self.parameterAsSource(parameters, self.SEED_POINTS, context)

        # ---------- SRC de trabalho ----------
        src_crs = source.sourceCrs()
        work_crs = self._work_crs(source, context)
        same_crs = work_crs == src_crs
        tctx = context.transformContext()
        to_work = None if same_crs else QgsCoordinateTransform(src_crs, work_crs, tctx)
        to_src = None if same_crs else QgsCoordinateTransform(work_crs, src_crs, tctx)
        if not same_crs:
            feedback.pushInfo(self.tr(
                'SRC da camada não é projetado em metros: cálculos em projeção equivalente (Lambert) '
                'centrada na camada; o resultado volta ao SRC original.'))

        def aux_transform(aux):
            if aux.sourceCrs() == work_crs:
                return None
            return QgsCoordinateTransform(aux.sourceCrs(), work_crs, tctx)

        # ---------- camadas auxiliares ----------
        lines, zones, seed_points = [], [], []
        zone_field_name = None
        try:
            if cut_src is not None:
                extend = self.parameterAsDouble(parameters, self.LINE_EXTEND, context)
                for g, _feat in self._load_geoms(cut_src, aux_transform(cut_src)):
                    lines.extend(_extend_line(g, extend))
            if zones_src is not None:
                zone_field_name = self.parameterAsString(parameters, self.ZONE_FIELD, context) or None
                zidx = zones_src.fields().indexOf(zone_field_name) if zone_field_name else -1
                for g, feat in self._load_geoms(zones_src, aux_transform(zones_src)):
                    g = polygonal(g.makeValid())
                    if g is None:
                        continue
                    value = feat.attributes()[zidx] if zidx >= 0 else None
                    zones.append((g, None if is_null(value) else str(value)))
            if seed_src is not None:
                for g, _feat in self._load_geoms(seed_src, aux_transform(seed_src)):
                    seed_points.extend(QgsPointXY(v.x(), v.y()) for v in g.vertices())
        except QgsCsException as err:
            raise QgsProcessingException(self.tr('Erro ao reprojetar camada auxiliar: {}').format(err))

        # ---------- campos e saídas ----------
        in_fields = source.fields()
        fields = QgsFields(in_fields)
        f_part = self._unique(fields, 'PARTE')
        fields.append(create_qgs_field(f_part, FIELD_TYPE_INT, 'Integer', 10, 0))
        f_method = self._unique(fields, 'METODO')
        fields.append(create_qgs_field(f_method, FIELD_TYPE_STRING, 'String', 20, 0))
        f_area = self._unique(fields, 'AREA_HA')
        fields.append(create_qgs_field(f_area, FIELD_TYPE_DOUBLE, 'Double', 20, 4))
        f_perc = self._unique(fields, 'PERC')
        fields.append(create_qgs_field(f_perc, FIELD_TYPE_DOUBLE, 'Double', 10, 4))
        with_zone = method == M_IRREGULAR and zone_field_name is not None
        if with_zone:
            fields.append(create_qgs_field(self._unique(fields, 'ZONA'), FIELD_TYPE_STRING, 'String', 254, 0))

        sink, dest_id = self.parameterAsSink(parameters, self.OUTPUT, context, fields,
                                             WKB_MULTIPOLYGON, src_crs)
        if sink is None:
            raise QgsProcessingException(self.tr('Não foi possível criar a camada de saída.'))

        dir_fields = QgsFields()
        dir_fields.append(create_qgs_field('FEICAO', FIELD_TYPE_INT, 'Integer', 10, 0))
        dir_fields.append(create_qgs_field('AZIMUTE', FIELD_TYPE_DOUBLE, 'Double', 10, 2))
        dir_sink, dir_id = self.parameterAsSink(parameters, self.DIRECTION_OUTPUT, context, dir_fields,
                                                WKB_LINESTRING, src_crs)
        uses_direction = method in (M_GRID, M_EQUAL_AREA, M_STRIPS, M_PERCENT)
        if dir_sink is not None and not uses_direction:
            feedback.pushWarning(self.tr('O método escolhido não usa direção: a camada de direção ficará vazia.'))

        # ---------- processamento ----------
        count = source.featureCount()
        step = 100.0 / count if count > 0 else 0
        method_name = METHOD_NAMES[method]
        total_parts = 0
        for current, feature in enumerate(source.getFeatures()):
            if feedback.isCanceled():
                break
            geom = feature.geometry()
            if geom is None or geom.isEmpty():
                feedback.pushWarning(self.tr('Feição {} sem geometria: ignorada.').format(feature.id()))
                continue
            geom = QgsGeometry(geom)
            try:
                if to_work is not None:
                    geom.transform(to_work)
            except QgsCsException as err:
                raise QgsProcessingException(self.tr('Erro ao reprojetar a feição {}: {}').format(feature.id(), err))
            geom = polygonal(geom.makeValid())
            if geom is None:
                feedback.pushWarning(self.tr('Feição {} com geometria inválida: ignorada.').format(feature.id()))
                continue

            pieces = self._divide(method, geom, azimuth, n_parts, percentages, zones, lines,
                                  seed_points, parameters, context, feedback, feature.id())

            total_area = geom.area()
            number = 0
            for piece, zone_value in pieces:
                if piece is None:
                    continue
                number += 1
                out_geom = QgsGeometry(piece)
                if to_src is not None:
                    out_geom.transform(to_src)
                out_geom.convertToMultiType()
                attrs = list(feature.attributes())
                attrs += [number, method_name, round(piece.area() / 10000.0, 4),
                          round(piece.area() * 100.0 / total_area, 4) if total_area > 0 else SAFE_NULL]
                if with_zone:
                    attrs.append(zone_value if zone_value is not None else SAFE_NULL)
                out = QgsFeature(fields)
                out.setGeometry(out_geom)
                out.setAttributes(attrs)
                sink.addFeature(out, SINK_FAST_INSERT)
            total_parts += number

            if dir_sink is not None and uses_direction:
                arrow_az = azimuth if method != M_GRID or self.parameterAsEnum(
                    parameters, self.DIRECTION, context) == 2 else 0.0
                arrow = self._arrow(geom, arrow_az)
                if to_src is not None:
                    arrow.transform(to_src)
                dfeat = QgsFeature(dir_fields)
                dfeat.setGeometry(arrow)
                dfeat.setAttributes([feature.id(), arrow_az])
                dir_sink.addFeature(dfeat, SINK_FAST_INSERT)

            feedback.setProgress(int((current + 1) * step))

        if dir_sink is not None and context.willLoadLayerOnCompletion(dir_id):
            PolygonDivider._styler = _ArrowStyler()
            context.layerToLoadOnCompletionDetails(dir_id).setPostProcessor(PolygonDivider._styler)

        feedback.pushInfo(self.tr('Divisão concluída: {} partes geradas.').format(total_parts))
        feedback.pushInfo('© Alessandro Pimentel 2026, Especialista em Geoprocessamento')
        results = {self.OUTPUT: dest_id}
        if dir_sink is not None:
            results[self.DIRECTION_OUTPUT] = dir_id
        return results

    # ------------------------------------------------------------------
    @staticmethod
    def _arrow(geom, azimuth):
        """Seta passando pelo centro da feição, no sentido do azimute (80% da extensão)."""
        frame = Frame(azimuth, geom.boundingBox().center())
        smin, smax, tmin, tmax = frame.extent(geom)
        c = geom.pointOnSurface().asPoint()
        _s0, t0 = frame.st(c.x(), c.y())
        margin = (smax - smin) * 0.1
        return QgsGeometry.fromPolylineXY([frame.xy(smin + margin, t0), frame.xy(smax - margin, t0)])

    def _divide(self, method, geom, azimuth, n_parts, percentages, zones, lines,
                seed_points, parameters, context, feedback, fid):
        """Retorna lista de (pedaço, valor_da_zona) no SRC de trabalho."""
        total = geom.area()

        if method == M_GRID:
            custom = self.parameterAsEnum(parameters, self.DIRECTION, context) == 2
            grid_az = azimuth if custom else 0.0
            keep = self.parameterAsBool(parameters, self.KEEP_PARTIAL, context)
            try:
                if self.parameterAsEnum(parameters, self.GRID_MODE, context) == 1:
                    frame = Frame(grid_az, geom.boundingBox().center())
                    smin, smax, tmin, tmax = frame.extent(geom)
                    w, h = max(tmax - tmin, 1e-9), max(smax - smin, 1e-9)
                    ncols = max(1, int(round(math.sqrt(n_parts * w / h))))
                    nrows = max(1, int(math.ceil(n_parts / float(ncols))))
                    pieces = split_grid(geom, grid_az, w / ncols, h / nrows, keep, ncols, nrows, feedback)
                else:
                    cw = self.parameterAsDouble(parameters, self.CELL_WIDTH, context)
                    ch = self.parameterAsDouble(parameters, self.CELL_HEIGHT, context)
                    pieces = split_grid(geom, grid_az, cw, ch, keep, feedback=feedback)
            except ValueError as err:
                raise QgsProcessingException(self.tr(
                    'Feição {}: {} quadrículas excedem o limite de {}. Aumente o tamanho da quadrícula.'
                ).format(fid, err, MAX_GRID_CELLS))
            return [(p, None) for p in pieces]

        if method in (M_EQUAL_AREA, M_PERCENT):
            if method == M_PERCENT:
                targets = [total * p / 100.0 for p in percentages]
            elif self.parameterAsEnum(parameters, self.AREA_MODE, context) == 1:
                targets = [total / n_parts] * n_parts
            else:
                part_m2 = self.parameterAsDouble(parameters, self.PART_AREA_HA, context) * 10000.0
                n_full = int(math.floor(total / part_m2 + 1e-9))
                if n_full == 0:
                    feedback.pushWarning(self.tr(
                        'Feição {}: área ({:.4f} ha) menor que a área da parte; mantida inteira.'
                    ).format(fid, total / 10000.0))
                    return [(geom, None)]
                if n_full > MAX_PARTS:
                    raise QgsProcessingException(self.tr(
                        'Feição {}: {} partes excedem o limite de {}.').format(fid, n_full, MAX_PARTS))
                rest = total - n_full * part_m2
                if self.parameterAsEnum(parameters, self.REMAINDER, context) == 1 or rest <= total * 1e-6:
                    targets = [total / n_full] * n_full
                else:
                    targets = [part_m2] * n_full + [rest]
                    feedback.pushInfo(self.tr('Feição {}: {} partes de {:.4f} ha + sobra de {:.4f} ha.').format(
                        fid, n_full, part_m2 / 10000.0, rest / 10000.0))
            if self.parameterAsEnum(parameters, self.SHAPE, context) == 0:
                pieces = split_blocks(geom, azimuth, targets, feedback)
            else:
                pieces = split_by_targets(geom, azimuth, targets, feedback)
            return [(p, None) for p in pieces]

        if method == M_STRIPS:
            try:
                if self.parameterAsEnum(parameters, self.STRIP_MODE, context) == 1:
                    pieces = split_strips(geom, azimuth, count=n_parts, feedback=feedback)
                else:
                    width = self.parameterAsDouble(parameters, self.STRIP_WIDTH, context)
                    pieces = split_strips(geom, azimuth, width=width, feedback=feedback)
            except ValueError as err:
                raise QgsProcessingException(self.tr(
                    'Feição {}: {} faixas excedem o limite de {}. Aumente a largura.').format(fid, err, MAX_PARTS))
            return [(p, None) for p in pieces]

        if method == M_VORONOI:
            lloyd = self.parameterAsInt(parameters, self.LLOYD_ITER, context)
            if seed_points:
                bbox = geom.boundingBox()
                seeds = [p for p in seed_points if bbox.contains(p) and geom.contains(p)]
                if len(seeds) < 2:
                    feedback.pushWarning(self.tr(
                        'Feição {}: menos de 2 pontos geradores dentro dela; mantida inteira.').format(fid))
                    return [(geom, None)]
            else:
                seed = self.parameterAsInt(parameters, self.RANDOM_SEED, context)
                # semente fixa por feição: o resultado se repete a cada execução
                seeds = geom.randomPointsInPolygon(n_parts, seed + abs(int(fid)))
            return [(p, None) for p in split_voronoi(geom, seeds, lloyd, feedback)]

        # M_IRREGULAR
        pieces = split_irregular(geom, zones, lines, feedback)
        min_area = self.parameterAsDouble(parameters, self.MIN_AREA_HA, context) * 10000.0
        return merge_small(pieces, min_area)
