# -*- coding: utf-8 -*-
"""
AP Toos - Camada de compatibilidade QGIS 3.x (Qt5/PyQt5) e QGIS 4.x (Qt6/PyQt6)
© Alessandro Pimentel 2026, Especialista em Geoprocessamento

Todos os enums e tipos que mudaram de nome/escopo entre as versões são
resolvidos aqui uma única vez. Os algoritmos importam apenas deste módulo.
"""

from qgis.core import (
    Qgis,
    QgsField,
    QgsProcessing,
    QgsProcessingParameterFile,
    QgsWkbTypes,
    QgsFeatureSink,
    QgsVectorFileWriter,
    NULL,
)
import qgis.core as _qgis_core
from qgis.PyQt import sip
from qgis.PyQt.QtCore import Qt, QT_VERSION_STR, QMetaType

try:  # PyQt5 apenas; no PyQt6 QVariant não possui o enum Type
    from qgis.PyQt.QtCore import QVariant
except ImportError:  # pragma: no cover
    QVariant = None

try:
    from qgis.PyQt.QtNetwork import QNetworkReply
except ImportError:  # pragma: no cover
    QNetworkReply = None


# ---------------------------------------------------------------------------
# Detecção de ambiente
# ---------------------------------------------------------------------------
QGIS_VERSION_INT = Qgis.QGIS_VERSION_INT
QT_MAJOR = int(QT_VERSION_STR.split('.')[0])

IS_QT5 = QT_MAJOR == 5
IS_QT6 = QT_MAJOR >= 6
IS_QGIS_3 = QGIS_VERSION_INT < 39900
IS_QGIS_4 = QGIS_VERSION_INT >= 39900


def get_environment_info():
    """Retorna um dicionário com as versões de QGIS/Qt em execução."""
    return {
        'qgis_version': Qgis.QGIS_VERSION,
        'qgis_version_int': QGIS_VERSION_INT,
        'qt_version': QT_VERSION_STR,
        'qt_major': QT_MAJOR,
        'binding_name': 'PyQt6' if IS_QT6 else 'PyQt5',
    }


def _resolve(*candidates):
    """Retorna o primeiro atributo existente.

    Cada candidato é uma tupla (objeto_base, 'Caminho.Pontilhado').
    """
    missing = object()
    for base, path in candidates:
        obj = base
        for part in path.split('.'):
            obj = getattr(obj, part, missing)
            if obj is missing:
                break
        if obj is not missing:
            return obj
    raise AttributeError('Nenhum candidato encontrado: {}'.format(
        ', '.join(p for _, p in candidates)))


# ---------------------------------------------------------------------------
# Tipos de campo (QVariant.Type -> QMetaType.Type a partir do QGIS 3.38 / Qt6)
# ---------------------------------------------------------------------------
if QVariant is not None and hasattr(QVariant, 'Double') and QGIS_VERSION_INT < 33800:
    FIELD_TYPE_INT = QVariant.Int
    FIELD_TYPE_DOUBLE = QVariant.Double
    FIELD_TYPE_STRING = QVariant.String
else:
    FIELD_TYPE_INT = QMetaType.Type.Int
    FIELD_TYPE_DOUBLE = QMetaType.Type.Double
    FIELD_TYPE_STRING = QMetaType.Type.QString


def create_qgs_field(name, field_type, type_name='', length=0, precision=0):
    """Cria um QgsField compatível com o ambiente em execução."""
    return QgsField(name, field_type, type_name, length, precision)


# ---------------------------------------------------------------------------
# Enums de Processing
# ---------------------------------------------------------------------------
SOURCE_TYPE_VECTOR = _resolve(
    (Qgis, 'ProcessingSourceType.Vector'),
    (QgsProcessing, 'TypeVector'),
)
SOURCE_TYPE_VECTOR_ANY_GEOMETRY = _resolve(
    (Qgis, 'ProcessingSourceType.VectorAnyGeometry'),
    (QgsProcessing, 'TypeVectorAnyGeometry'),
)
SOURCE_TYPE_VECTOR_POINT = _resolve(
    (Qgis, 'ProcessingSourceType.VectorPoint'),
    (QgsProcessing, 'TypeVectorPoint'),
)
SOURCE_TYPE_VECTOR_POLYGON = _resolve(
    (Qgis, 'ProcessingSourceType.VectorPolygon'),
    (QgsProcessing, 'TypeVectorPolygon'),
)
SOURCE_TYPE_VECTOR_LINE = _resolve(
    (Qgis, 'ProcessingSourceType.VectorLine'),
    (QgsProcessing, 'TypeVectorLine'),
)
NUMBER_DOUBLE = _resolve(
    (Qgis, 'ProcessingNumberParameterType.Double'),
    (_qgis_core, 'QgsProcessingParameterNumber.Double'),
)
NUMBER_INTEGER = _resolve(
    (Qgis, 'ProcessingNumberParameterType.Integer'),
    (_qgis_core, 'QgsProcessingParameterNumber.Integer'),
)
PARAM_FLAG_ADVANCED = _resolve(
    (Qgis, 'ProcessingParameterFlag.Advanced'),
    (_qgis_core, 'QgsProcessingParameterDefinition.FlagAdvanced'),
)
FILE_BEHAVIOR_FILE = _resolve(
    (Qgis, 'ProcessingFileParameterBehavior.File'),
    (QgsProcessingParameterFile, 'File'),
)
FILE_BEHAVIOR_FOLDER = _resolve(
    (Qgis, 'ProcessingFileParameterBehavior.Folder'),
    (QgsProcessingParameterFile, 'Folder'),
)

# ---------------------------------------------------------------------------
# Enums do Core
# ---------------------------------------------------------------------------
WKB_POINT = _resolve(
    (Qgis, 'WkbType.Point'),
    (QgsWkbTypes, 'Point'),
)
WKB_LINESTRING = _resolve(
    (Qgis, 'WkbType.LineString'),
    (QgsWkbTypes, 'LineString'),
)
WKB_MULTIPOLYGON = _resolve(
    (Qgis, 'WkbType.MultiPolygon'),
    (QgsWkbTypes, 'MultiPolygon'),
)
GEOM_TYPE_POLYGON = _resolve(
    (Qgis, 'GeometryType.Polygon'),
    (QgsWkbTypes, 'PolygonGeometry'),
)
DISTANCE_METERS = _resolve(
    (Qgis, 'DistanceUnit.Meters'),
    (_qgis_core, 'QgsUnitTypes.DistanceMeters'),
)
SINK_FAST_INSERT = _resolve(
    (QgsFeatureSink, 'Flag.FastInsert'),
    (QgsFeatureSink, 'FastInsert'),
)
WRITER_NO_ERROR = _resolve(
    (QgsVectorFileWriter, 'WriterError.NoError'),
    (QgsVectorFileWriter, 'NoError'),
)
SYMBOLOGY_FEATURE = _resolve(
    (Qgis, 'FeatureSymbologyExport.PerFeature'),
    (QgsVectorFileWriter, 'FeatureSymbology'),
)
SAFE_NULL = NULL

NETWORK_NO_ERROR = None
if QNetworkReply is not None:
    NETWORK_NO_ERROR = _resolve(
        (QNetworkReply, 'NetworkError.NoError'),
        (QNetworkReply, 'NoError'),
    )

# ---------------------------------------------------------------------------
# Constantes Qt (acesso com escopo funciona em PyQt5 >= 5.11 e PyQt6)
# ---------------------------------------------------------------------------
ALIGN_LEFT = Qt.AlignmentFlag.AlignLeft
ALIGN_RIGHT = Qt.AlignmentFlag.AlignRight
ALIGN_CENTER = Qt.AlignmentFlag.AlignCenter
ROLE_DISPLAY = Qt.ItemDataRole.DisplayRole
ROLE_USER = Qt.ItemDataRole.UserRole
COLOR_TRANSPARENT = Qt.GlobalColor.transparent


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def is_null(value):
    """True se o valor for None ou NULL do QGIS (QVariant nulo no QGIS 3)."""
    if value is None:
        return True
    if QVariant is not None and isinstance(value, QVariant):
        return value.isNull()
    return False


def is_sip_deleted(obj):
    """True se o objeto for None ou se o objeto C++ já foi destruído."""
    if obj is None:
        return True
    try:
        return sip.isdeleted(obj)
    except TypeError:
        return False


def exec_dialog(dialog_or_event_loop):
    """Executa exec() (Qt6) ou exec_() (Qt5) de diálogos e event loops."""
    if hasattr(dialog_or_event_loop, 'exec'):
        return dialog_or_event_loop.exec()
    return dialog_or_event_loop.exec_()
