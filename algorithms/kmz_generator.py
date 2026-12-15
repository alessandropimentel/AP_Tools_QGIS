# -*- coding: utf-8 -*-
"""
AP Toos - Gerador de KMZ
© Alessandro Pimentel 2026, Especialista em Geoprocessamento

Exporta uma camada vetorial para KMZ preservando a simbologia definida no
QGIS (símbolo único, categorizado, graduado, baseado em regras etc.).

- Cada classe da legenda vira um <Style> KML (cores, espessuras, opacidade).
- Símbolos de ponto são renderizados pelo próprio QGIS como ícones PNG e
  embutidos no KMZ (pasta files/), mantendo forma, cor e rotação.
- As feições são agrupadas em pastas com o rótulo de cada classe da legenda.
- Um campo escolhido pelo usuário é usado como nome (<name>) de cada feição.

Nenhum dado é enviado pela rede; os arquivos intermediários ficam em um
diretório temporário exclusivo, removido ao final.
"""

import json
import os
import re
import shutil
import tempfile
import zipfile

from qgis.core import (
    QgsCoordinateReferenceSystem,
    QgsCoordinateTransform,
    QgsExpressionContext,
    QgsExpressionContextUtils,
    QgsFillSymbol,
    QgsLineSymbol,
    QgsMarkerSymbol,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterBoolean,
    QgsProcessingParameterFeatureSource,
    QgsProcessingParameterField,
    QgsProcessingParameterFileDestination,
    QgsRenderContext,
    QgsSimpleFillSymbolLayer,
    QgsSimpleLineSymbolLayer,
    QgsSingleSymbolRenderer,
    QgsSymbol,
    QgsVectorLayerSimpleLabeling,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import (
    QByteArray,
    QCoreApplication,
    QDate,
    QDateTime,
    QPointF,
    QTime,
    Qt,
)
from qgis.PyQt.QtGui import QColor, QImage, QPainter

from ..compat import (
    COLOR_TRANSPARENT,
    SOURCE_TYPE_VECTOR_ANY_GEOMETRY,
    is_null,
)

# Constantes de desenho
_PX_PER_MM = 96.0 / 25.4          # densidade de tela padrão (96 dpi)
_SUPERSAMPLE = 4                  # ícones renderizados em 4x para nitidez
_ICON_CANVAS = 768                # área de desenho do ícone (px, supersample)
_GE_ICON_BASE_PX = 32.0           # Google Earth: escala 1.0 ~ 32 px
_COORD_PRECISION = 8

_INVALID_XML_CHARS = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f￾￿]')
_NO_BRUSH = Qt.BrushStyle.NoBrush
_NO_PEN = Qt.PenStyle.NoPen
_IMG_FORMAT = QImage.Format.Format_ARGB32_Premultiplied
_ANTIALIAS = QPainter.RenderHint.Antialiasing


def _xml(text):
    """Escapa texto para XML e remove caracteres de controle inválidos."""
    text = _INVALID_XML_CHARS.sub('', str(text))
    return (text.replace('&', '&amp;')
                .replace('<', '&lt;')
                .replace('>', '&gt;')
                .replace('"', '&quot;')
                .replace("'", '&apos;'))


def _value_to_text(value):
    """Converte um valor de atributo do QGIS em texto legível."""
    if is_null(value):
        return ''
    if isinstance(value, QDateTime):
        return value.toString('yyyy-MM-dd HH:mm:ss')
    if isinstance(value, QDate):
        return value.toString('yyyy-MM-dd')
    if isinstance(value, QTime):
        return value.toString('HH:mm:ss')
    if isinstance(value, (bytes, bytearray, QByteArray)):
        return '[binário]'
    if isinstance(value, (list, tuple, dict)):
        return json.dumps(value, ensure_ascii=False, default=str)
    return str(value)


def _kml_color(color, opacity=1.0):
    """QColor -> cor KML no formato aabbggrr."""
    if color is None or not color.isValid():
        return '00000000'
    alpha = max(0, min(255, int(round(color.alphaF() * opacity * 255))))
    return '{:02x}{:02x}{:02x}{:02x}'.format(
        alpha, color.blue(), color.green(), color.red())


def _width_px(width_mm):
    return max(1.0, round(float(width_mm) * _PX_PER_MM, 1))


def _fmt(num):
    return ('{:.%df}' % _COORD_PRECISION).format(num).rstrip('0').rstrip('.')


def _coords(seq):
    return ' '.join(','.join(_fmt(v) for v in pt[:3]) for pt in seq)


def _geojson_to_kml(geom):
    """Converte um dicionário GeoJSON (já em WGS 84) para KML."""
    gtype = geom.get('type')
    c = geom.get('coordinates')
    if gtype == 'Point':
        return '<Point><coordinates>{}</coordinates></Point>'.format(_coords([c]))
    if gtype == 'LineString':
        return ('<LineString><tessellate>1</tessellate>'
                '<coordinates>{}</coordinates></LineString>').format(_coords(c))
    if gtype == 'Polygon':
        if not c:
            return ''
        parts = ['<Polygon><tessellate>1</tessellate><outerBoundaryIs><LinearRing>'
                 '<coordinates>{}</coordinates></LinearRing></outerBoundaryIs>'.format(_coords(c[0]))]
        for ring in c[1:]:
            parts.append('<innerBoundaryIs><LinearRing><coordinates>{}</coordinates>'
                         '</LinearRing></innerBoundaryIs>'.format(_coords(ring)))
        parts.append('</Polygon>')
        return ''.join(parts)
    if gtype in ('MultiPoint', 'MultiLineString', 'MultiPolygon'):
        single = gtype[5:]
        inner = ''.join(_geojson_to_kml({'type': single, 'coordinates': part}) for part in c)
        return '<MultiGeometry>{}</MultiGeometry>'.format(inner)
    if gtype == 'GeometryCollection':
        inner = ''.join(_geojson_to_kml(g) for g in geom.get('geometries', []))
        return '<MultiGeometry>{}</MultiGeometry>'.format(inner)
    return ''


class _StyleBuilder(object):
    """Converte símbolos do QGIS em estilos KML e ícones PNG."""

    def __init__(self, work_dir, layer_opacity, label_color, label_scale):
        self.work_dir = work_dir
        self.layer_opacity = layer_opacity
        self.label_color = label_color
        self.label_scale = label_scale
        self.styles = []          # lista de strings <Style>
        self.icons = []           # lista de (caminho_local, nome_no_kmz)
        self._cache = {}

    def style_for(self, cache_key, symbol):
        if cache_key in self._cache:
            return self._cache[cache_key]
        style_id = 's{}'.format(len(self._cache) + 1)
        body = self._symbol_to_kml(symbol, style_id)
        self.styles.append('<Style id="{}">{}</Style>'.format(style_id, body))
        self._cache[cache_key] = style_id
        return style_id

    # -- estilos por tipo de símbolo --------------------------------------
    def _label_style(self):
        return '<LabelStyle><color>{}</color><scale>{}</scale></LabelStyle>'.format(
            _kml_color(self.label_color), self.label_scale)

    def _symbol_to_kml(self, symbol, style_id):
        opacity = symbol.opacity() * self.layer_opacity
        if isinstance(symbol, QgsMarkerSymbol):
            return self._marker_style(symbol, style_id) + self._label_style()

        # Linhas e polígonos: ícone oculto (usado só no ponto do rótulo)
        hidden_icon = '<IconStyle><scale>0</scale></IconStyle>'
        if isinstance(symbol, QgsLineSymbol):
            line = '<LineStyle><color>{}</color><width>{}</width></LineStyle>'.format(
                _kml_color(symbol.color(), opacity), _width_px(symbol.width()))
            return hidden_icon + line + self._label_style()

        if isinstance(symbol, QgsFillSymbol):
            fill_color, stroke_color, stroke_mm = self._fill_parts(symbol)
            fill_kml = _kml_color(fill_color, opacity)
            has_fill = fill_kml[:2] != '00'
            has_outline = stroke_color is not None and stroke_mm is not None
            line = ''
            if has_outline:
                line = '<LineStyle><color>{}</color><width>{}</width></LineStyle>'.format(
                    _kml_color(stroke_color, opacity), _width_px(stroke_mm))
            poly = '<PolyStyle><color>{}</color><fill>{}</fill><outline>{}</outline></PolyStyle>'.format(
                fill_kml, 1 if has_fill else 0, 1 if has_outline else 0)
            return hidden_icon + line + poly + self._label_style()

        return self._label_style()

    @staticmethod
    def _fill_parts(symbol):
        fill_color = None
        stroke_color = None
        stroke_mm = None
        for sl in symbol.symbolLayers():
            if hasattr(sl, 'enabled') and not sl.enabled():
                continue
            if isinstance(sl, QgsSimpleFillSymbolLayer):
                if fill_color is None:
                    fill_color = QColor(COLOR_TRANSPARENT) if sl.brushStyle() == _NO_BRUSH else sl.fillColor()
                if stroke_color is None and sl.strokeStyle() != _NO_PEN:
                    stroke_color = sl.strokeColor()
                    stroke_mm = sl.strokeWidth()
            elif isinstance(sl, QgsSimpleLineSymbolLayer):
                # contorno desenhado como camada de linha separada
                if stroke_color is None and sl.penStyle() != _NO_PEN:
                    stroke_color = sl.color()
                    stroke_mm = sl.width()
            elif fill_color is None:
                # gradiente, hachura, padrão etc.: usa a cor principal
                fill_color = sl.color()
        if fill_color is None:
            fill_color = symbol.color()
        return fill_color, stroke_color, stroke_mm

    def _marker_style(self, symbol, style_id):
        icon_name = 'files/{}.png'.format(style_id)
        local_path = os.path.join(self.work_dir, '{}.png'.format(style_id))
        screen_px = self._render_marker(symbol, local_path)
        if screen_px is None:
            # Falha de renderização: usa ícone padrão do Google Earth tingido
            return ('<IconStyle><color>{}</color><Icon><href>'
                    'https://maps.google.com/mapfiles/kml/shapes/placemark_circle.png'
                    '</href></Icon></IconStyle>').format(
                        _kml_color(symbol.color(), symbol.opacity() * self.layer_opacity))
        self.icons.append((local_path, icon_name))
        scale = max(0.3, min(8.0, screen_px / _GE_ICON_BASE_PX))
        return ('<IconStyle><scale>{:.2f}</scale><Icon><href>{}</href></Icon>'
                '<hotSpot x="0.5" y="0.5" xunits="fraction" yunits="fraction"/>'
                '</IconStyle>').format(scale, icon_name)

    def _render_marker(self, symbol, path):
        """Renderiza o símbolo com o motor do QGIS e salva PNG recortado.

        Retorna o tamanho (px de tela) do maior lado do ícone ou None.
        """
        image = QImage(_ICON_CANVAS, _ICON_CANVAS, _IMG_FORMAT)
        image.fill(COLOR_TRANSPARENT)
        painter = QPainter(image)
        try:
            painter.setRenderHint(_ANTIALIAS, True)
            painter.setOpacity(self.layer_opacity)
            ctx = QgsRenderContext.fromQPainter(painter)
            ctx.setScaleFactor(_PX_PER_MM * _SUPERSAMPLE)
            ctx.setExpressionContext(QgsExpressionContext())
            center = QPointF(_ICON_CANVAS / 2.0, _ICON_CANVAS / 2.0)
            sym = symbol.clone()
            sym.startRender(ctx)
            try:
                bounds = sym.bounds(center, ctx)
                sym.renderPoint(center, None, ctx)
            finally:
                sym.stopRender(ctx)
        except Exception:  # símbolo exótico que não renderiza fora do mapa
            return None
        finally:
            painter.end()

        rect = bounds.adjusted(-2, -2, 2, 2).toAlignedRect().intersected(image.rect())
        if rect.isEmpty():
            return None
        cropped = image.copy(rect)
        if not cropped.save(path, 'PNG'):
            return None
        return max(rect.width(), rect.height()) / float(_SUPERSAMPLE)


class KMZGenerator(QgsProcessingAlgorithm):
    """Gerador de KMZ - Exporta camada vetorial para KMZ preservando a simbologia."""

    INPUT = 'INPUT'
    NAME_FIELD = 'NAME_FIELD'
    SHOW_LABELS = 'SHOW_LABELS'
    INCLUDE_ATTRIBUTES = 'INCLUDE_ATTRIBUTES'
    GROUP_BY_CLASS = 'GROUP_BY_CLASS'
    OUTPUT = 'OUTPUT'

    def __init__(self):
        super().__init__()
        self._renderer = None
        self._layer_opacity = 1.0
        self._layer_name = ''
        self._label_color = QColor(255, 255, 255)
        self._scopes = []

    def tr(self, text):
        return QCoreApplication.translate('KMZGenerator', text)

    def initAlgorithm(self, config=None):
        self.addParameter(
            QgsProcessingParameterFeatureSource(
                self.INPUT,
                self.tr('Camada Vetorial de Entrada'),
                [SOURCE_TYPE_VECTOR_ANY_GEOMETRY]
            )
        )
        self.addParameter(
            QgsProcessingParameterField(
                self.NAME_FIELD,
                self.tr('Campo de representação (nome das feições no KMZ)'),
                parentLayerParameterName=self.INPUT,
                optional=True
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.SHOW_LABELS,
                self.tr('Exibir o campo de representação como rótulo no mapa'),
                defaultValue=True
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.INCLUDE_ATTRIBUTES,
                self.tr('Incluir tabela de atributos nas feições'),
                defaultValue=True
            )
        )
        self.addParameter(
            QgsProcessingParameterBoolean(
                self.GROUP_BY_CLASS,
                self.tr('Agrupar feições em pastas pelas classes da simbologia'),
                defaultValue=True
            )
        )
        self.addParameter(
            QgsProcessingParameterFileDestination(
                self.OUTPUT,
                self.tr('Arquivo KMZ de Saída'),
                fileFilter='KMZ (*.kmz)'
            )
        )

    def name(self):
        return 'kmz_generator'

    def displayName(self):
        return self.tr('Gerador de KMZ')

    def group(self):
        return self.tr('Vetores')

    def groupId(self):
        return 'vetores'

    def shortHelpString(self):
        return self.tr(
            "Gera um arquivo KMZ a partir de qualquer camada vetorial, preservando a "
            "simbologia original da camada (símbolo único, categorizado, graduado ou "
            "baseado em regras).\n\n"
            "- Cores, espessuras, contornos e opacidade são convertidos em estilos KML.\n"
            "- Símbolos de ponto são desenhados pelo próprio QGIS e embutidos no KMZ como ícones.\n"
            "- As feições são organizadas em pastas com os nomes das classes da legenda.\n"
            "- Campo de representação: o valor deste campo é usado como nome de cada feição "
            "(exibido no painel 'Lugares' e, opcionalmente, como rótulo no mapa).\n\n"
            "Os dados são reprojetados para WGS 84 (EPSG:4326), conforme exigido pelo padrão KML.\n"
            "Feições ocultas pela simbologia (ex.: categorias desmarcadas) não são exportadas.\n"
            "Propriedades definidas por dados (data-defined) usam o valor padrão do símbolo.\n\n"
            "Copyright: © Alessandro Pimentel 2026, Especialista em Geoprocessamento"
        )

    def createInstance(self):
        return KMZGenerator()

    # ------------------------------------------------------------------
    # Thread principal: copia simbologia da camada com segurança
    # ------------------------------------------------------------------
    def prepareAlgorithm(self, parameters, context, feedback):
        self._renderer = None
        self._layer_opacity = 1.0
        self._layer_name = ''
        self._label_color = QColor(255, 255, 255)
        self._scopes = []

        layer = self.parameterAsVectorLayer(parameters, self.INPUT, context)
        if layer is None:
            return True

        self._layer_name = layer.name()
        self._layer_opacity = layer.opacity() if hasattr(layer, 'opacity') else 1.0
        if layer.renderer() is not None:
            self._renderer = layer.renderer().clone()
        self._scopes = QgsExpressionContextUtils.globalProjectLayerScopes(layer)

        labeling = layer.labeling() if layer.labelsEnabled() else None
        if isinstance(labeling, QgsVectorLayerSimpleLabeling):
            color = labeling.settings().format().color()
            if color.isValid():
                self._label_color = QColor(color)
        return True

    # ------------------------------------------------------------------
    # Processamento (thread de trabalho)
    # ------------------------------------------------------------------
    def processAlgorithm(self, parameters, context, feedback):
        source = self.parameterAsSource(parameters, self.INPUT, context)
        if source is None:
            raise QgsProcessingException(self.tr("Não foi possível carregar a camada de entrada."))

        output_file = self.parameterAsFileOutput(parameters, self.OUTPUT, context)
        if not output_file:
            raise QgsProcessingException(self.tr("Caminho do arquivo de saída não especificado."))
        if not output_file.lower().endswith('.kmz'):
            output_file += '.kmz'
        output_file = os.path.abspath(output_file)

        fields = source.fields()
        name_field = self.parameterAsString(parameters, self.NAME_FIELD, context)
        name_idx = fields.lookupField(name_field) if name_field else -1
        if name_field and name_idx < 0:
            raise QgsProcessingException(
                self.tr("O campo de representação '{}' não existe na camada.").format(name_field))
        show_labels = self.parameterAsBoolean(parameters, self.SHOW_LABELS, context)
        include_attrs = self.parameterAsBoolean(parameters, self.INCLUDE_ATTRIBUTES, context)
        group_by_class = self.parameterAsBoolean(parameters, self.GROUP_BY_CLASS, context)

        layer_name = self._layer_name or os.path.splitext(os.path.basename(output_file))[0]

        # Renderizador: o da camada (clonado) ou um símbolo padrão
        renderer = self._renderer
        if renderer is None or renderer.type() in ('heatmapRenderer', 'nullSymbol'):
            if renderer is not None:
                feedback.pushWarning(self.tr(
                    "O tipo de simbologia '{}' não tem equivalente em KML; "
                    "será usado um símbolo padrão.").format(renderer.type()))
            default_symbol = QgsSymbol.defaultSymbol(QgsWkbTypes.geometryType(source.wkbType()))
            if default_symbol is None:
                raise QgsProcessingException(self.tr("Tipo de geometria não suportado."))
            renderer = QgsSingleSymbolRenderer(default_symbol)
        else:
            feedback.pushInfo(self.tr("Simbologia detectada: {}").format(renderer.type()))

        transform = QgsCoordinateTransform(
            source.sourceCrs(),
            QgsCoordinateReferenceSystem('EPSG:4326'),
            context.transformContext()
        )

        render_ctx = QgsRenderContext()
        expr_ctx = QgsExpressionContext()
        expr_ctx.appendScopes(self._scopes)
        self._scopes = []  # posse transferida ao contexto
        render_ctx.setExpressionContext(expr_ctx)

        # Classes da legenda: chave -> (rótulo, símbolo)
        legend = []
        for item in renderer.legendSymbolItems():
            if item.symbol() is not None:
                legend.append((item.ruleKey(), item.label(), item.symbol().clone()))
        legend_keys = {key: (label, sym) for key, label, sym in legend}

        with tempfile.TemporaryDirectory(prefix='ap_toos_kmz_') as work_dir:
            styles = _StyleBuilder(
                work_dir,
                self._layer_opacity,
                self._label_color,
                1 if (show_labels and name_idx >= 0) else 0,
            )
            folders = {}          # chave da pasta -> lista de placemarks
            folder_titles = {}
            exported = hidden = invalid = 0

            total = source.featureCount()
            step = 100.0 / total if total and total > 0 else 0

            renderer.startRender(render_ctx, fields)
            try:
                for current, feature in enumerate(source.getFeatures()):
                    if feedback.isCanceled():
                        break
                    feedback.setProgress(int(current * step))

                    render_ctx.expressionContext().setFeature(feature)
                    symbols = renderer.symbolsForFeature(feature, render_ctx)
                    if not symbols:
                        hidden += 1
                        continue

                    # Estilo e pasta pela classe da legenda
                    key = None
                    for k in renderer.legendKeysForFeature(feature, render_ctx):
                        if k in legend_keys:
                            key = k
                            break
                    if key is not None:
                        folder_title, class_symbol = legend_keys[key]
                        style_id = styles.style_for(('legend', key), class_symbol)
                        folder_key = key
                    else:
                        symbol = symbols[0]
                        style_id = styles.style_for(('symbol', symbol.dump()), symbol)
                        folder_key, folder_title = '__outros__', ''

                    placemark = self._placemark(
                        feature, transform, fields, name_idx, include_attrs, style_id, feedback)
                    if placemark is None:
                        invalid += 1
                        continue

                    if folder_key not in folders:
                        folders[folder_key] = []
                        folder_titles[folder_key] = folder_title
                    folders[folder_key].append(placemark)
                    exported += 1
            finally:
                renderer.stopRender(render_ctx)

            if feedback.isCanceled():
                return {}

            if exported == 0:
                raise QgsProcessingException(self.tr(
                    "Nenhuma feição foi exportada (todas estão ocultas pela simbologia ou sem geometria)."))

            feedback.pushInfo(self.tr("Feições exportadas: {}").format(exported))
            if hidden:
                feedback.pushWarning(self.tr(
                    "{} feição(ões) não exibida(s) pela simbologia foram ignoradas.").format(hidden))
            if invalid:
                feedback.pushWarning(self.tr(
                    "{} feição(ões) sem geometria válida foram ignoradas.").format(invalid))

            # Ordem das pastas = ordem da legenda
            order = [k for k, _, _ in legend if k in folders]
            order += [k for k in folders if k not in order]
            use_folders = group_by_class and len(order) > 1

            kml_path = os.path.join(work_dir, 'doc.kml')
            with open(kml_path, 'w', encoding='utf-8', newline='\n') as kml:
                kml.write('<?xml version="1.0" encoding="UTF-8"?>\n')
                kml.write('<kml xmlns="http://www.opengis.net/kml/2.2">\n<Document>\n')
                kml.write('<name>{}</name>\n<open>1</open>\n'.format(_xml(layer_name)))
                for style in styles.styles:
                    kml.write(style + '\n')
                for fkey in order:
                    if use_folders:
                        title = folder_titles[fkey] or self.tr('Outros')
                        kml.write('<Folder><name>{}</name>\n'.format(_xml(title)))
                    for pm in folders[fkey]:
                        kml.write(pm + '\n')
                    if use_folders:
                        kml.write('</Folder>\n')
                kml.write('</Document>\n</kml>\n')

            feedback.pushInfo(self.tr("Compactando KMZ ({} estilo(s), {} ícone(s))...").format(
                len(styles.styles), len(styles.icons)))

            tmp_kmz = os.path.join(work_dir, 'out.kmz')
            with zipfile.ZipFile(tmp_kmz, 'w', zipfile.ZIP_DEFLATED) as kmz:
                kmz.write(kml_path, 'doc.kml')       # doc.kml deve ser a 1ª entrada
                for local_path, arcname in styles.icons:
                    kmz.write(local_path, arcname)

            dest_dir = os.path.dirname(output_file)
            if dest_dir:
                os.makedirs(dest_dir, exist_ok=True)
            try:
                shutil.copyfile(tmp_kmz, output_file)
            except OSError as e:
                raise QgsProcessingException(
                    self.tr("Erro ao gravar o arquivo KMZ: {}").format(e))

        feedback.pushInfo(self.tr("Arquivo KMZ criado com sucesso em: {}").format(output_file))
        feedback.pushInfo("© Alessandro Pimentel 2026, Especialista em Geoprocessamento - KMZ Gerado!")
        return {self.OUTPUT: output_file}

    # ------------------------------------------------------------------
    def _placemark(self, feature, transform, fields, name_idx, include_attrs, style_id, feedback):
        geom = feature.geometry()
        if geom is None or geom.isNull() or geom.isEmpty():
            return None
        try:
            geom.transform(transform)
        except Exception as e:
            feedback.reportError(self.tr("Falha ao reprojetar feição {}: {}").format(feature.id(), e))
            return None

        try:
            geojson = json.loads(geom.asJson(_COORD_PRECISION))
        except (ValueError, TypeError):
            return None
        geom_kml = _geojson_to_kml(geojson)
        if not geom_kml:
            return None

        parts = ['<Placemark>']
        if name_idx >= 0:
            parts.append('<name>{}</name>'.format(_xml(_value_to_text(feature.attribute(name_idx)))))
        parts.append('<styleUrl>#{}</styleUrl>'.format(style_id))

        if include_attrs:
            parts.append('<ExtendedData>')
            for idx, field in enumerate(fields):
                alias = field.alias()
                parts.append('<Data name="{}">'.format(_xml(field.name())))
                if alias:
                    parts.append('<displayName>{}</displayName>'.format(_xml(alias)))
                parts.append('<value>{}</value></Data>'.format(
                    _xml(_value_to_text(feature.attribute(idx)))))
            parts.append('</ExtendedData>')

        # Linhas/polígonos com nome: ponto extra para o rótulo aparecer no mapa
        gtype = geojson.get('type', '')
        if name_idx >= 0 and gtype not in ('Point', 'MultiPoint'):
            label_pt = None
            try:
                if 'Polygon' in gtype:
                    label_pt = geom.pointOnSurface()
                else:
                    label_pt = geom.interpolate(geom.length() / 2.0)
            except Exception:
                label_pt = None
            if label_pt is not None and not label_pt.isEmpty():
                p = label_pt.asPoint()
                point_kml = '<Point><coordinates>{},{}</coordinates></Point>'.format(_fmt(p.x()), _fmt(p.y()))
                if geom_kml.startswith('<MultiGeometry>'):
                    inner = geom_kml[len('<MultiGeometry>'):-len('</MultiGeometry>')]
                else:
                    inner = geom_kml
                geom_kml = '<MultiGeometry>{}{}</MultiGeometry>'.format(inner, point_kml)

        parts.append(geom_kml)
        parts.append('</Placemark>')
        return ''.join(parts)
