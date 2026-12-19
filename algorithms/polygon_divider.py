# -*- coding: utf-8 -*-
"""
AP Toos - Dividir Polígono
© Alessandro Pimentel 2026, Especialista em Geoprocessamento

Ferramentas do grupo 'Vetores - Dividir Polígono' (uma por método) que dividem cada feição de uma camada de
polígonos: quadrículas, áreas iguais, faixas paralelas, Voronoi, porcentagem
e divisão irregular (linhas de corte / zonas). Todas compartilham a classe
base _PolygonDividerBase (SRC de trabalho, campos de saída, seta de direção).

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
    PARAM_FLAG_ADVANCED,
    WKB_MULTIPOLYGON,
    WKB_LINESTRING,
    GEOM_TYPE_POLYGON,
    DISTANCE_METERS,
    SINK_FAST_INSERT,
    SAFE_NULL,
    is_null,
    create_qgs_field,
)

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


class _PolygonDividerBase(QgsProcessingAlgorithm):
    """Base comum das ferramentas Dividir Polígono. Cada subclasse declara só os
    parâmetros do seu método (initMethodParameters) e implementa divide()."""

    INPUT = 'INPUT'
    AZIMUTH = 'AZIMUTH'
    NUM_PARTS = 'NUM_PARTS'
    CELL_WIDTH = 'CELL_WIDTH'
    CELL_HEIGHT = 'CELL_HEIGHT'
    KEEP_PARTIAL = 'KEEP_PARTIAL'
    PART_AREA_HA = 'PART_AREA_HA'
    REMAINDER = 'REMAINDER'
    SHAPE = 'SHAPE'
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

    # Definidos pelas subclasses
    ALG_ID = ''
    METHOD_NAME = ''           # valor gravado no campo METODO
    USES_DIRECTION = False     # tem azimute e a saída opcional de seta
    ARROW_ADVANCED = True      # seta de direção em "Parâmetros avançados"

    _styler = None  # mantém o pós-processador vivo até o QGIS carregar a camada

    def tr(self, text):
        return QCoreApplication.translate('PolygonDivider', text)

    def name(self):
        return 'polygon_divider_' + self.ALG_ID

    def group(self):
        return self.tr('Vetores - Dividir Polígono')

    def groupId(self):
        return 'vetores_dividir_poligono'

    def createInstance(self):
        return self.__class__()

    def methodHelp(self):
        raise NotImplementedError

    def shortHelpString(self):
        common = self.tr(
            "\n\n<b>Saída</b>: atributos originais + PARTE, METODO, AREA_HA e PERC (% da área da feição).\n\n"
            "Distâncias em metros e áreas planas. Camadas em SRC geográfico (ex.: SIRGAS 2000) são "
            "calculadas em uma projeção equivalente centrada na camada; o resultado volta ao SRC original.\n\n"
            "Copyright: © Alessandro Pimentel 2026, Especialista em Geoprocessamento")
        return self.methodHelp() + common

    # ------------------------------------------------------------------
    # Parâmetros
    # ------------------------------------------------------------------
    def initAlgorithm(self, config=None):
        self.addParameter(QgsProcessingParameterFeatureSource(
            self.INPUT, self.tr('Camada de polígonos'), [SOURCE_TYPE_VECTOR_POLYGON]))
        self.initMethodParameters()
        self.addParameter(QgsProcessingParameterFeatureSink(
            self.OUTPUT, self.tr('Polígonos divididos')))
        if self.USES_DIRECTION:
            arrow = QgsProcessingParameterFeatureSink(
                self.DIRECTION_OUTPUT, self.tr('Seta de direção (visualização)'),
                optional=True, createByDefault=False)
            if self.ARROW_ADVANCED:
                self._advanced(arrow)
            self.addParameter(arrow)

    def initMethodParameters(self):
        raise NotImplementedError

    @staticmethod
    def _advanced(param):
        """Move o parâmetro para o bloco recolhido 'Parâmetros avançados'."""
        param.setFlags(param.flags() | PARAM_FLAG_ADVANCED)
        return param

    def _add(self, param, advanced=False):
        if advanced:
            self._advanced(param)
        self.addParameter(param)

    def _add_azimuth(self, advanced=True, description=None):
        self._add(QgsProcessingParameterNumber(
            self.AZIMUTH,
            description or self.tr('Direção dos cortes (azimute em graus: 0 = Norte-Sul, 90 = Leste-Oeste)'),
            type=NUMBER_DOUBLE, defaultValue=0.0, minValue=0.0, maxValue=360.0), advanced)

    def _add_shape(self, default=0):
        self._add(QgsProcessingParameterEnum(
            self.SHAPE, self.tr('Formato das partes'),
            options=[self.tr('Blocos compactos'), self.tr('Faixas na direção dos cortes')],
            defaultValue=default), advanced=True)

    def azimuth(self, parameters, context):
        if self.parameterDefinition(self.AZIMUTH) is None:
            return 0.0
        return self.parameterAsDouble(parameters, self.AZIMUTH, context) % 360.0

    # ------------------------------------------------------------------
    # Ganchos das subclasses
    # ------------------------------------------------------------------
    def prepareMethod(self, parameters, context, feedback, work_crs):
        """Valida parâmetros e lê camadas auxiliares (no SRC de trabalho). Retorna um estado."""
        return {}

    def extraFields(self, state):
        """Campos adicionais [(nome, tipo, nome_tipo, tamanho, precisão)]."""
        return []

    def divide(self, geom, state, parameters, context, feedback, fid):
        """Retorna [(pedaço, [valores dos campos extras] ou None)] no SRC de trabalho."""
        raise NotImplementedError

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
    def load_aux(source, work_crs, context):
        """Lê (geometria no SRC de trabalho, feição) de uma camada auxiliar."""
        to_work = None
        if source.sourceCrs() != work_crs:
            to_work = QgsCoordinateTransform(source.sourceCrs(), work_crs, context.transformContext())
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

    # ------------------------------------------------------------------
    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException(self.tr('Não foi possível carregar a camada de entrada.'))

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

        try:
            state = self.prepareMethod(parameters, context, feedback, work_crs)
        except QgsCsException as err:
            raise QgsProcessingException(self.tr('Erro ao reprojetar camada auxiliar: {}').format(err))
        azimuth = self.azimuth(parameters, context)

        # ---------- campos e saídas ----------
        fields = QgsFields(source.fields())
        for base, ftype, tname, length, prec in (
                ('PARTE', FIELD_TYPE_INT, 'Integer', 10, 0),
                ('METODO', FIELD_TYPE_STRING, 'String', 20, 0),
                ('AREA_HA', FIELD_TYPE_DOUBLE, 'Double', 20, 4),
                ('PERC', FIELD_TYPE_DOUBLE, 'Double', 10, 4)):
            fields.append(create_qgs_field(self._unique(fields, base), ftype, tname, length, prec))
        extra = self.extraFields(state)
        for base, ftype, tname, length, prec in extra:
            fields.append(create_qgs_field(self._unique(fields, base), ftype, tname, length, prec))

        sink, dest_id = self.parameterAsSink(parameters, self.OUTPUT, context, fields,
                                             WKB_MULTIPOLYGON, src_crs)
        if sink is None:
            raise QgsProcessingException(self.tr('Não foi possível criar a camada de saída.'))

        dir_sink = dir_id = None
        dir_fields = QgsFields()
        if self.USES_DIRECTION:
            dir_fields.append(create_qgs_field('FEICAO', FIELD_TYPE_INT, 'Integer', 10, 0))
            dir_fields.append(create_qgs_field('AZIMUTE', FIELD_TYPE_DOUBLE, 'Double', 10, 2))
            dir_sink, dir_id = self.parameterAsSink(parameters, self.DIRECTION_OUTPUT, context,
                                                    dir_fields, WKB_LINESTRING, src_crs)

        # ---------- processamento ----------
        count = source.featureCount()
        step = 100.0 / count if count > 0 else 0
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
                raise QgsProcessingException(
                    self.tr('Erro ao reprojetar a feição {}: {}').format(feature.id(), err))
            geom = polygonal(geom.makeValid())
            if geom is None:
                feedback.pushWarning(self.tr('Feição {} com geometria inválida: ignorada.').format(feature.id()))
                continue

            pieces = self.divide(geom, state, parameters, context, feedback, feature.id())

            total_area = geom.area()
            number = 0
            for piece, extra_values in pieces:
                if piece is None:
                    continue
                number += 1
                out_geom = QgsGeometry(piece)
                if to_src is not None:
                    out_geom.transform(to_src)
                out_geom.convertToMultiType()
                attrs = list(feature.attributes())
                attrs += [number, self.METHOD_NAME, round(piece.area() / 10000.0, 4),
                          round(piece.area() * 100.0 / total_area, 4) if total_area > 0 else SAFE_NULL]
                attrs += [SAFE_NULL if v is None else v for v in (extra_values or [None] * len(extra))]
                out = QgsFeature(fields)
                out.setGeometry(out_geom)
                out.setAttributes(attrs)
                sink.addFeature(out, SINK_FAST_INSERT)
            total_parts += number

            if dir_sink is not None:
                arrow = self._arrow(geom, azimuth)
                if to_src is not None:
                    arrow.transform(to_src)
                dfeat = QgsFeature(dir_fields)
                dfeat.setGeometry(arrow)
                dfeat.setAttributes([feature.id(), azimuth])
                dir_sink.addFeature(dfeat, SINK_FAST_INSERT)

            feedback.setProgress(int((current + 1) * step))

        if dir_sink is not None and context.willLoadLayerOnCompletion(dir_id):
            _PolygonDividerBase._styler = _ArrowStyler()
            context.layerToLoadOnCompletionDetails(dir_id).setPostProcessor(_PolygonDividerBase._styler)

        feedback.pushInfo(self.tr('Divisão concluída: {} partes geradas.').format(total_parts))
        feedback.pushInfo('© Alessandro Pimentel 2026, Especialista em Geoprocessamento')
        results = {self.OUTPUT: dest_id}
        if dir_sink is not None:
            results[self.DIRECTION_OUTPUT] = dir_id
        return results

    @staticmethod
    def _arrow(geom, azimuth):
        """Seta passando pelo centro da feição, no sentido do azimute (80% da extensão)."""
        frame = Frame(azimuth, geom.boundingBox().center())
        smin, smax, _tmin, _tmax = frame.extent(geom)
        c = geom.pointOnSurface().asPoint()
        _s0, t0 = frame.st(c.x(), c.y())
        margin = (smax - smin) * 0.1
        return QgsGeometry.fromPolylineXY([frame.xy(smin + margin, t0), frame.xy(smax - margin, t0)])

    @staticmethod
    def _plain(pieces):
        return [(p, None) for p in pieces]


# ---------------------------------------------------------------------------
# Quadrículas
# ---------------------------------------------------------------------------
class _GridBase(_PolygonDividerBase):
    METHOD_NAME = 'QUADRICULAS'
    USES_DIRECTION = True

    def _add_grid_advanced(self, azimuth_advanced=True):
        self._add(QgsProcessingParameterBoolean(
            self.KEEP_PARTIAL, self.tr('Manter quadrículas parciais na borda'), defaultValue=True), True)
        if azimuth_advanced:
            self._add_azimuth(description=self.tr('Rotação da grade (graus a partir do Norte, sentido horário)'))
        else:
            self._add_azimuth(advanced=False, description=self.tr(
                'Azimute da quadrícula (graus a partir do Norte, sentido horário; 0 = alinhada ao Norte)'))

    def _cells(self, geom, state, feedback):
        raise NotImplementedError

    def divide(self, geom, state, parameters, context, feedback, fid):
        try:
            return self._plain(self._cells(geom, state, feedback))
        except ValueError as err:
            raise QgsProcessingException(self.tr(
                'Feição {}: {} quadrículas excedem o limite de {}. Aumente o tamanho da quadrícula.'
            ).format(fid, err, MAX_GRID_CELLS))


class PolygonDividerGrid(_GridBase):
    ALG_ID = 'grid_size'

    def displayName(self):
        return self.tr('Quadrículas por tamanho')

    def methodHelp(self):
        return self.tr(
            "Divide cada polígono em quadrículas com a largura e a altura informadas, em metros. "
            "As quadrículas da borda são recortadas pelo limite do polígono.\n\n"
            "<b>Avançado</b>: descartar as quadrículas parciais da borda; girar a grade.")

    def initMethodParameters(self):
        self._add(QgsProcessingParameterNumber(
            self.CELL_WIDTH, self.tr('Largura da quadrícula (m)'),
            type=NUMBER_DOUBLE, defaultValue=100.0, minValue=0.01))
        self._add(QgsProcessingParameterNumber(
            self.CELL_HEIGHT, self.tr('Altura da quadrícula (m)'),
            type=NUMBER_DOUBLE, defaultValue=100.0, minValue=0.01))
        self._add_grid_advanced()

    def prepareMethod(self, parameters, context, feedback, work_crs):
        return {
            'w': self.parameterAsDouble(parameters, self.CELL_WIDTH, context),
            'h': self.parameterAsDouble(parameters, self.CELL_HEIGHT, context),
            'keep': self.parameterAsBool(parameters, self.KEEP_PARTIAL, context),
            'az': self.azimuth(parameters, context),
        }

    def _cells(self, geom, state, feedback):
        return split_grid(geom, state['az'], state['w'], state['h'], state['keep'], feedback=feedback)


class PolygonDividerGridCount(_GridBase):
    ALG_ID = 'grid_count'

    def displayName(self):
        return self.tr('Quadrículas por quantidade')

    def methodHelp(self):
        return self.tr(
            "Divisão automática em quadrículas: informe quantas quadrículas deseja e a grade é ajustada "
            "à extensão de cada polígono, com quadrículas de dimensões iguais. Em polígonos irregulares "
            "algumas quadrículas da borda ficam parciais ou vazias, então a quantidade final pode variar.\n\n"
            "<b>Azimute da quadrícula</b>: direção da grade em graus a partir do Norte, sentido horário. "
            "0 = grade alinhada Norte-Sul / Leste-Oeste; outro valor gira a grade, que se ajusta à extensão "
            "da feição nessa direção. Em 'Parâmetros avançados', a 'Seta de direção' mostra no mapa a "
            "direção usada.\n\n"
            "<b>Avançado</b>: descartar as quadrículas parciais da borda.")

    def initMethodParameters(self):
        self._add(QgsProcessingParameterNumber(
            self.NUM_PARTS, self.tr('Número de quadrículas'),
            type=NUMBER_INTEGER, defaultValue=4, minValue=1, maxValue=MAX_PARTS))
        self._add_grid_advanced(azimuth_advanced=False)

    def prepareMethod(self, parameters, context, feedback, work_crs):
        return {
            'n': self.parameterAsInt(parameters, self.NUM_PARTS, context),
            'keep': self.parameterAsBool(parameters, self.KEEP_PARTIAL, context),
            'az': self.azimuth(parameters, context),
        }

    def _cells(self, geom, state, feedback):
        az = state['az']
        frame = Frame(az, geom.boundingBox().center())
        smin, smax, tmin, tmax = frame.extent(geom)
        w, h = max(tmax - tmin, 1e-9), max(smax - smin, 1e-9)
        ncols = max(1, int(round(math.sqrt(state['n'] * w / h))))
        nrows = max(1, int(math.ceil(state['n'] / float(ncols))))
        return split_grid(geom, az, w / ncols, h / nrows, state['keep'], ncols, nrows, feedback)


# ---------------------------------------------------------------------------
# Áreas iguais
# ---------------------------------------------------------------------------
class _EqualAreaBase(_PolygonDividerBase):
    METHOD_NAME = 'AREAS_IGUAIS'
    USES_DIRECTION = True

    def _targets(self, geom, state, feedback, fid):
        raise NotImplementedError

    def divide(self, geom, state, parameters, context, feedback, fid):
        targets = self._targets(geom, state, feedback, fid)
        if targets is None:
            return [(geom, None)]
        if state['blocks']:
            return self._plain(split_blocks(geom, state['az'], targets, feedback))
        return self._plain(split_by_targets(geom, state['az'], targets, feedback))


class PolygonDividerEqualArea(_EqualAreaBase):
    ALG_ID = 'equal_area'

    def displayName(self):
        return self.tr('Áreas iguais por hectare')

    def methodHelp(self):
        return self.tr(
            "Divide cada polígono em partes com a área informada (ex.: 10 ha cada), "
            "independentemente do formato.\n\n"
            "A área que não completa uma parte (sobra) vira a última parte.\n\n"
            "<b>Avançado</b>: distribuir a sobra entre as partes; formato em faixas em vez de blocos; "
            "direção dos cortes; seta de direção.")

    def initMethodParameters(self):
        self._add(QgsProcessingParameterNumber(
            self.PART_AREA_HA, self.tr('Área de cada parte (ha)'),
            type=NUMBER_DOUBLE, defaultValue=10.0, minValue=0.0001))
        self._add(QgsProcessingParameterEnum(
            self.REMAINDER, self.tr('Sobra de área'),
            options=[self.tr('Criar uma parte com a sobra'), self.tr('Distribuir a sobra entre as partes')],
            defaultValue=0), advanced=True)
        self._add_shape()
        self._add_azimuth()

    def prepareMethod(self, parameters, context, feedback, work_crs):
        return {
            'part_m2': self.parameterAsDouble(parameters, self.PART_AREA_HA, context) * 10000.0,
            'distribute': self.parameterAsEnum(parameters, self.REMAINDER, context) == 1,
            'blocks': self.parameterAsEnum(parameters, self.SHAPE, context) == 0,
            'az': self.azimuth(parameters, context),
        }

    def _targets(self, geom, state, feedback, fid):
        total = geom.area()
        part_m2 = state['part_m2']
        n_full = int(math.floor(total / part_m2 + 1e-9))
        if n_full == 0:
            feedback.pushWarning(self.tr(
                'Feição {}: área ({:.4f} ha) menor que a área da parte; mantida inteira.'
            ).format(fid, total / 10000.0))
            return None
        if n_full > MAX_PARTS:
            raise QgsProcessingException(self.tr(
                'Feição {}: {} partes excedem o limite de {}.').format(fid, n_full, MAX_PARTS))
        rest = total - n_full * part_m2
        if state['distribute'] or rest <= total * 1e-6:
            return [total / n_full] * n_full
        feedback.pushInfo(self.tr('Feição {}: {} partes de {:.4f} ha + sobra de {:.4f} ha.').format(
            fid, n_full, part_m2 / 10000.0, rest / 10000.0))
        return [part_m2] * n_full + [rest]


class PolygonDividerEqualCount(_EqualAreaBase):
    ALG_ID = 'equal_count'

    def displayName(self):
        return self.tr('Áreas iguais por número de partes')

    def methodHelp(self):
        return self.tr(
            "Divide cada polígono no número de partes informado, todas com a mesma área, "
            "independentemente do formato.\n\n"
            "<b>Avançado</b>: formato em faixas em vez de blocos; direção dos cortes; seta de direção.")

    def initMethodParameters(self):
        self._add(QgsProcessingParameterNumber(
            self.NUM_PARTS, self.tr('Número de partes'),
            type=NUMBER_INTEGER, defaultValue=4, minValue=1, maxValue=MAX_PARTS))
        self._add_shape()
        self._add_azimuth()

    def prepareMethod(self, parameters, context, feedback, work_crs):
        return {
            'n': self.parameterAsInt(parameters, self.NUM_PARTS, context),
            'blocks': self.parameterAsEnum(parameters, self.SHAPE, context) == 0,
            'az': self.azimuth(parameters, context),
        }

    def _targets(self, geom, state, feedback, fid):
        return [geom.area() / state['n']] * state['n']


# ---------------------------------------------------------------------------
# Faixas paralelas
# ---------------------------------------------------------------------------
class PolygonDividerStrips(_PolygonDividerBase):
    ALG_ID = 'strips'
    METHOD_NAME = 'FAIXAS'
    USES_DIRECTION = True
    ARROW_ADVANCED = False  # a visualização da direção é parte do método

    def displayName(self):
        return self.tr('Faixas paralelas')

    def methodHelp(self):
        return self.tr(
            "Divide cada polígono em faixas paralelas com a largura informada.\n\n"
            "<b>Direção das faixas</b> (azimute em graus a partir do Norte, sentido horário): "
            "0 = faixas Norte-Sul (verticais), 90 = faixas Leste-Oeste (horizontais), ou qualquer outro "
            "ângulo. Escolha uma saída em 'Seta de direção' para ver no mapa a direção usada.\n\n"
            "<b>Avançado</b>: informar o número de faixas em vez da largura.")

    def initMethodParameters(self):
        self._add_azimuth(advanced=False, description=self.tr(
            'Direção das faixas (azimute em graus: 0 = Norte-Sul, 90 = Leste-Oeste)'))
        self._add(QgsProcessingParameterNumber(
            self.STRIP_WIDTH, self.tr('Largura da faixa (m)'),
            type=NUMBER_DOUBLE, defaultValue=100.0, minValue=0.01))
        self._add(QgsProcessingParameterNumber(
            self.NUM_PARTS, self.tr('Número de faixas (0 = usar a largura)'),
            type=NUMBER_INTEGER, defaultValue=0, minValue=0, maxValue=MAX_PARTS), advanced=True)

    def prepareMethod(self, parameters, context, feedback, work_crs):
        return {
            'width': self.parameterAsDouble(parameters, self.STRIP_WIDTH, context),
            'n': self.parameterAsInt(parameters, self.NUM_PARTS, context),
            'az': self.azimuth(parameters, context),
        }

    def divide(self, geom, state, parameters, context, feedback, fid):
        try:
            if state['n'] > 0:
                pieces = split_strips(geom, state['az'], count=state['n'], feedback=feedback)
            else:
                pieces = split_strips(geom, state['az'], width=state['width'], feedback=feedback)
        except ValueError as err:
            raise QgsProcessingException(self.tr(
                'Feição {}: {} faixas excedem o limite de {}. Aumente a largura.').format(fid, err, MAX_PARTS))
        return self._plain(pieces)


# ---------------------------------------------------------------------------
# Voronoi
# ---------------------------------------------------------------------------
class PolygonDividerVoronoi(_PolygonDividerBase):
    ALG_ID = 'voronoi'
    METHOD_NAME = 'VORONOI'

    def displayName(self):
        return self.tr('Diagrama de Voronoi')

    def methodHelp(self):
        return self.tr(
            "Cria setores (áreas de influência) a partir de pontos dentro do polígono: cada setor reúne "
            "a área mais próxima do seu ponto.\n\n"
            "Use uma camada de pontos geradores ou deixe-a vazia para gerar a quantidade informada de "
            "pontos aleatórios.\n\n"
            "<b>Avançado</b>: semente dos pontos aleatórios (a mesma semente repete o resultado) e "
            "iterações de regularização, que deixam os setores mais uniformes (0 = manter os pontos).")

    def initMethodParameters(self):
        self._add(QgsProcessingParameterFeatureSource(
            self.SEED_POINTS, self.tr('Pontos geradores (vazio = pontos aleatórios)'),
            [SOURCE_TYPE_VECTOR_POINT], optional=True))
        self._add(QgsProcessingParameterNumber(
            self.NUM_PARTS, self.tr('Quantidade de pontos aleatórios'),
            type=NUMBER_INTEGER, defaultValue=4, minValue=1, maxValue=MAX_PARTS))
        self._add(QgsProcessingParameterNumber(
            self.RANDOM_SEED, self.tr('Semente dos pontos aleatórios'),
            type=NUMBER_INTEGER, defaultValue=1, minValue=1), advanced=True)
        self._add(QgsProcessingParameterNumber(
            self.LLOYD_ITER, self.tr('Iterações de regularização (Lloyd)'),
            type=NUMBER_INTEGER, defaultValue=5, minValue=0, maxValue=50), advanced=True)

    def prepareMethod(self, parameters, context, feedback, work_crs):
        points = []
        seed_src = self.parameterAsSource(parameters, self.SEED_POINTS, context)
        if seed_src is not None:
            for g, _feat in self.load_aux(seed_src, work_crs, context):
                points.extend(QgsPointXY(v.x(), v.y()) for v in g.vertices())
        return {
            'points': points,
            'from_layer': seed_src is not None,
            'n': self.parameterAsInt(parameters, self.NUM_PARTS, context),
            'seed': self.parameterAsInt(parameters, self.RANDOM_SEED, context),
            'lloyd': self.parameterAsInt(parameters, self.LLOYD_ITER, context),
        }

    def divide(self, geom, state, parameters, context, feedback, fid):
        if state['from_layer']:
            bbox = geom.boundingBox()
            seeds = [p for p in state['points'] if bbox.contains(p) and geom.contains(p)]
            if len(seeds) < 2:
                feedback.pushWarning(self.tr(
                    'Feição {}: menos de 2 pontos geradores dentro dela; mantida inteira.').format(fid))
                return [(geom, None)]
        else:
            # semente fixa por feição: o resultado se repete a cada execução
            seeds = geom.randomPointsInPolygon(state['n'], state['seed'] + abs(int(fid)))
        return self._plain(split_voronoi(geom, seeds, state['lloyd'], feedback))


# ---------------------------------------------------------------------------
# Porcentagem
# ---------------------------------------------------------------------------
class PolygonDividerPercent(_PolygonDividerBase):
    ALG_ID = 'percent'
    METHOD_NAME = 'PORCENTAGEM'
    USES_DIRECTION = True

    def displayName(self):
        return self.tr('Divisão por porcentagem')

    def methodHelp(self):
        return self.tr(
            "Divide cada polígono em partes com as porcentagens da área informadas, na ordem, "
            "separadas por ponto e vírgula (ex.: 50; 30; 20). Aceita vírgula decimal (33,5). "
            "Se a soma for menor que 100%, a sobra vira a última parte.\n\n"
            "<b>Avançado</b>: formato em blocos em vez de faixas; direção dos cortes; seta de direção.")

    def initMethodParameters(self):
        self._add(QgsProcessingParameterString(
            self.PERCENTAGES, self.tr('Porcentagens (ex.: 50; 30; 20)'), defaultValue='50; 30; 20'))
        self._add_shape(default=1)
        self._add_azimuth()

    def prepareMethod(self, parameters, context, feedback, work_crs):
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
        return {
            'percentages': percentages,
            'blocks': self.parameterAsEnum(parameters, self.SHAPE, context) == 0,
            'az': self.azimuth(parameters, context),
        }

    def divide(self, geom, state, parameters, context, feedback, fid):
        total = geom.area()
        targets = [total * p / 100.0 for p in state['percentages']]
        if state['blocks']:
            return self._plain(split_blocks(geom, state['az'], targets, feedback))
        return self._plain(split_by_targets(geom, state['az'], targets, feedback))


# ---------------------------------------------------------------------------
# Irregular
# ---------------------------------------------------------------------------
class PolygonDividerIrregular(_PolygonDividerBase):
    ALG_ID = 'irregular'
    METHOD_NAME = 'IRREGULAR'

    def displayName(self):
        return self.tr('Divisão irregular (linhas e zonas)')

    def methodHelp(self):
        return self.tr(
            "Cria subdivisões de formatos variados, respeitando limites, feições naturais ou critérios "
            "do projeto. Informe as linhas de corte, as zonas, ou ambas.\n\n"
            "<b>Linhas de corte</b>: rios, estradas, cercas. Só dividem onde atravessam o polígono de um "
            "lado a outro.\n\n"
            "<b>Zonas</b>: polígonos de critério (ex.: APP, reserva legal, uso do solo). O valor do "
            "'Campo de critério' vai para o campo ZONA da saída.\n\n"
            "<b>Avançado</b>: prolongar linhas que terminam antes do limite; unir pedaços menores que "
            "uma área mínima ao vizinho com maior fronteira comum.")

    def initMethodParameters(self):
        self._add(QgsProcessingParameterFeatureSource(
            self.CUT_LINES, self.tr('Linhas de corte (rios, estradas, limites)'),
            [SOURCE_TYPE_VECTOR_LINE], optional=True))
        self._add(QgsProcessingParameterFeatureSource(
            self.ZONES, self.tr('Zonas de critério (polígonos)'),
            [SOURCE_TYPE_VECTOR_POLYGON], optional=True))
        self._add(QgsProcessingParameterField(
            self.ZONE_FIELD, self.tr('Campo de critério das zonas'),
            parentLayerParameterName=self.ZONES, optional=True))
        self._add(QgsProcessingParameterNumber(
            self.LINE_EXTEND, self.tr('Prolongar as linhas de corte em (m)'),
            type=NUMBER_DOUBLE, defaultValue=0.0, minValue=0.0), advanced=True)
        self._add(QgsProcessingParameterNumber(
            self.MIN_AREA_HA, self.tr('Área mínima da parte (ha, 0 = não unir)'),
            type=NUMBER_DOUBLE, defaultValue=0.0, minValue=0.0), advanced=True)

    def prepareMethod(self, parameters, context, feedback, work_crs):
        cut_src = self.parameterAsSource(parameters, self.CUT_LINES, context)
        zones_src = self.parameterAsSource(parameters, self.ZONES, context)
        if cut_src is None and zones_src is None:
            raise QgsProcessingException(self.tr('Informe as linhas de corte e/ou a camada de zonas.'))
        lines, zones = [], []
        zone_field = None
        if cut_src is not None:
            extend = self.parameterAsDouble(parameters, self.LINE_EXTEND, context)
            for g, _feat in self.load_aux(cut_src, work_crs, context):
                lines.extend(_extend_line(g, extend))
        if zones_src is not None:
            zone_field = self.parameterAsString(parameters, self.ZONE_FIELD, context) or None
            zidx = zones_src.fields().indexOf(zone_field) if zone_field else -1
            for g, feat in self.load_aux(zones_src, work_crs, context):
                g = polygonal(g.makeValid())
                if g is None:
                    continue
                value = feat.attributes()[zidx] if zidx >= 0 else None
                zones.append((g, None if is_null(value) else str(value)))
        return {
            'lines': lines,
            'zones': zones,
            'with_zone': zone_field is not None,
            'min_area': self.parameterAsDouble(parameters, self.MIN_AREA_HA, context) * 10000.0,
        }

    def extraFields(self, state):
        if state['with_zone']:
            return [('ZONA', FIELD_TYPE_STRING, 'String', 254, 0)]
        return []

    def divide(self, geom, state, parameters, context, feedback, fid):
        pieces = split_irregular(geom, state['zones'], state['lines'], feedback)
        merged = merge_small(pieces, state['min_area'])
        if state['with_zone']:
            return [(g, [zone]) for g, zone in merged]
        return [(g, None) for g, _zone in merged]


DIVIDER_ALGORITHMS = (
    PolygonDividerGrid,
    PolygonDividerGridCount,
    PolygonDividerEqualArea,
    PolygonDividerEqualCount,
    PolygonDividerStrips,
    PolygonDividerVoronoi,
    PolygonDividerPercent,
    PolygonDividerIrregular,
)
