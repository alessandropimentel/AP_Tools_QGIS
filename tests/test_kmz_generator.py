# -*- coding: utf-8 -*-
"""
Testes do Gerador de KMZ (preservação de simbologia e campo de representação)
© Alessandro Pimentel 2026, Especialista em Geoprocessamento

Requer QgsApplication inicializada e o framework Processing carregado.
"""

import os
import tempfile
import unittest
import zipfile
from xml.dom import minidom  # usado apenas sobre o KML gerado pelo próprio teste

from qgis.core import (
    QgsApplication,
    QgsCategorizedSymbolRenderer,
    QgsFeature,
    QgsFillSymbol,
    QgsGeometry,
    QgsMarkerSymbol,
    QgsPointXY,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsProject,
    QgsRendererCategory,
    QgsSingleSymbolRenderer,
    QgsVectorLayer,
)

from AP_Toos.algorithms.kmz_generator import KMZGenerator, _kml_color, _xml
from qgis.PyQt.QtGui import QColor


def _run(layer, name_field=None, **extra):
    QgsProject.instance().addMapLayer(layer)
    out = os.path.join(tempfile.mkdtemp(prefix='ap_toos_test_'), 'saida.kmz')
    alg = KMZGenerator()
    alg.initAlgorithm()
    params = {'INPUT': layer.id(), 'NAME_FIELD': name_field, 'OUTPUT': out}
    params.update(extra)
    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    feedback = QgsProcessingFeedback()
    ok = alg.prepareAlgorithm(params, context, feedback)
    assert ok
    result = alg.processAlgorithm(params, context, feedback)
    with zipfile.ZipFile(result['OUTPUT']) as z:
        names = z.namelist()
        doc = z.read('doc.kml').decode('utf-8')
    minidom.parseString(doc)  # precisa ser XML válido
    return names, doc


class TestKMZGenerator(unittest.TestCase):

    def test_helpers(self):
        self.assertEqual(_kml_color(QColor(255, 0, 0)), 'ff0000ff')
        self.assertEqual(_kml_color(QColor(0, 0, 255, 128)), '80ff0000')
        self.assertEqual(_xml('a<b>&"c"'), 'a&lt;b&gt;&amp;&quot;c&quot;')
        self.assertEqual(_xml('x\x01y'), 'xy')

    def test_parameters(self):
        alg = KMZGenerator()
        alg.initAlgorithm()
        param = alg.parameterDefinition('NAME_FIELD')
        self.assertIsNotNone(param)
        self.assertEqual(param.parentLayerParameterName(), 'INPUT')

    def test_categorized_points(self):
        lyr = QgsVectorLayer('Point?crs=EPSG:31983&field=nome:string&field=cls:string',
                             'Pontos & <teste>', 'memory')
        feats = []
        for i, cls in enumerate(['A', 'B', 'C']):
            f = QgsFeature(lyr.fields())
            f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(300000 + i * 1000, 7400000)))
            f.setAttributes(['P{} & <x>'.format(i), cls])
            feats.append(f)
        lyr.dataProvider().addFeatures(feats)
        lyr.setRenderer(QgsCategorizedSymbolRenderer('cls', [
            QgsRendererCategory('A', QgsMarkerSymbol.createSimple({'name': 'star', 'color': 'red'}), 'Classe A'),
            QgsRendererCategory('B', QgsMarkerSymbol.createSimple({'name': 'square', 'color': 'blue'}), 'Classe B'),
            QgsRendererCategory('C', QgsMarkerSymbol.createSimple({}), 'Classe C', False),  # desmarcada
        ]))
        names, doc = _run(lyr, 'nome')
        self.assertEqual(names[0], 'doc.kml')
        self.assertEqual(sum(1 for n in names if n.startswith('files/') and n.endswith('.png')), 2)
        self.assertIn('<Folder><name>Classe A</name>', doc)
        self.assertIn('<Folder><name>Classe B</name>', doc)
        self.assertNotIn('Classe C', doc)
        self.assertIn('<name>P0 &amp; &lt;x&gt;</name>', doc)
        self.assertEqual(doc.count('<Placemark>'), 2)

    def test_polygon_fill_and_outline(self):
        lyr = QgsVectorLayer('Polygon?crs=EPSG:4674&field=nm:string', 'Poligonos', 'memory')
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt('POLYGON((-47 -23,-46.9 -23,-46.9 -22.9,-47 -23))'))
        f.setAttributes(['Area 1'])
        lyr.dataProvider().addFeatures([f])
        lyr.setRenderer(QgsSingleSymbolRenderer(QgsFillSymbol.createSimple(
            {'color': '255,255,0,128', 'outline_color': '0,0,0', 'outline_width': '0.8'})))
        _, doc = _run(lyr, 'nm')
        self.assertIn('<PolyStyle><color>8000ffff</color><fill>1</fill><outline>1</outline></PolyStyle>', doc)
        self.assertIn('<LineStyle><color>ff000000</color>', doc)
        # ponto extra do rótulo dentro de MultiGeometry
        self.assertIn('<MultiGeometry><Polygon>', doc)
        self.assertIn('<name>Area 1</name>', doc)

    def test_without_name_field_and_attributes(self):
        lyr = QgsVectorLayer('LineString?crs=EPSG:4326&field=id:integer', 'Linhas', 'memory')
        f = QgsFeature(lyr.fields())
        f.setGeometry(QgsGeometry.fromWkt('LINESTRING(-47 -22,-46 -22.5)'))
        f.setAttributes([1])
        lyr.dataProvider().addFeatures([f])
        _, doc = _run(lyr, None, INCLUDE_ATTRIBUTES=False)
        self.assertNotIn('<ExtendedData>', doc)
        self.assertIn('<LineString><tessellate>1</tessellate>', doc)
        self.assertNotIn('<Placemark><name>', doc)


if __name__ == '__main__':
    unittest.main()
