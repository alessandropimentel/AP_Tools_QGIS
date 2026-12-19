# -*- coding: utf-8 -*-
"""
Testes das ferramentas Dividir Polígono (uma por método)
© Alessandro Pimentel 2026, Especialista em Geoprocessamento

Requer QgsApplication inicializada e o framework Processing carregado.
"""

import unittest

from qgis.core import (
    QgsFeature,
    QgsGeometry,
    QgsPointXY,
    QgsProcessingContext,
    QgsProcessingFeedback,
    QgsProject,
    QgsVectorLayer,
)

from AP_Toos.compat import PARAM_FLAG_ADVANCED
from AP_Toos.algorithms.polygon_divider import (
    DIVIDER_ALGORITHMS,
    PolygonDividerEqualArea,
    PolygonDividerEqualCount,
    PolygonDividerGrid,
    PolygonDividerGridCount,
    PolygonDividerIrregular,
    PolygonDividerPercent,
    PolygonDividerStrips,
    PolygonDividerVoronoi,
    parse_percentages,
)

SQUARE = 'POLYGON((500000 7000000, 501000 7000000, 501000 7001000, 500000 7001000, 500000 7000000))'
# "L" com 75 ha (1000x1000 menos o quadrante 500x500 do canto NE)
L_SHAPE = ('POLYGON((500000 7000000, 501000 7000000, 501000 7000500, 500500 7000500, '
           '500500 7001000, 500000 7001000, 500000 7000000))')


def _layer(wkt, geom_type='Polygon', crs='EPSG:31983', fields='field=nome:string'):
    layer = QgsVectorLayer('{}?crs={}&{}'.format(geom_type, crs, fields), 'tmp', 'memory')
    feats = []
    for i, w in enumerate(wkt if isinstance(wkt, list) else [wkt]):
        f = QgsFeature(layer.fields())
        f.setGeometry(QgsGeometry.fromWkt(w))
        f.setAttributes(['f{}'.format(i)] + [None] * (layer.fields().count() - 1))
        feats.append(f)
    layer.dataProvider().addFeatures(feats)
    QgsProject.instance().addMapLayer(layer)
    return layer


def _run(alg_class, layer, **params):
    alg = alg_class()
    alg.initAlgorithm()
    full = {'INPUT': layer.id(), 'OUTPUT': 'memory:'}
    full.update(params)
    context = QgsProcessingContext()
    context.setProject(QgsProject.instance())
    feedback = QgsProcessingFeedback()
    result = alg.processAlgorithm(full, context, feedback)
    out = context.takeResultLayer(result['OUTPUT'])
    feats = sorted(out.getFeatures(), key=lambda f: f['PARTE'])
    direction = None
    if result.get('DIRECTION_OUTPUT'):
        direction = context.takeResultLayer(result['DIRECTION_OUTPUT'])
    return out, feats, direction


def _areas(feats):
    return [f['AREA_HA'] for f in feats]


class TestPolygonDivider(unittest.TestCase):

    def test_one_tool_per_method(self):
        """Uma ferramenta por método no grupo próprio, com poucos parâmetros visíveis."""
        names = set()
        for cls in DIVIDER_ALGORITHMS:
            alg = cls()
            alg.initAlgorithm()
            names.add(alg.name())
            self.assertEqual(alg.groupId(), 'vetores_dividir_poligono')
            self.assertEqual(alg.group(), 'Vetores - Dividir Polígono')
            defs = alg.parameterDefinitions()
            self.assertEqual(defs[0].name(), 'INPUT')
            visible = [p.name() for p in defs if not (p.flags() & PARAM_FLAG_ADVANCED)
                       and p.name() not in ('INPUT', 'OUTPUT', 'DIRECTION_OUTPUT')]
            self.assertTrue(1 <= len(visible) <= 3, '{}: {}'.format(alg.name(), visible))
        self.assertEqual(len(names), 8)
        grid = PolygonDividerGrid()
        grid.initAlgorithm()
        grid_params = [p.name() for p in grid.parameterDefinitions()]
        for foreign in ('PERCENTAGES', 'SEED_POINTS', 'CUT_LINES', 'STRIP_WIDTH', 'PART_AREA_HA', 'NUM_PARTS'):
            self.assertNotIn(foreign, grid_params)

    def test_grid_fixed_size(self):
        _out, feats, _ = _run(PolygonDividerGrid, _layer(SQUARE), CELL_WIDTH=250, CELL_HEIGHT=250)
        self.assertEqual(len(feats), 16)
        for a in _areas(feats):
            self.assertAlmostEqual(a, 6.25, places=3)
        self.assertEqual(feats[0]['METODO'], 'QUADRICULAS')

    def test_grid_auto_and_partial(self):
        _out, feats, _ = _run(PolygonDividerGridCount, _layer(SQUARE), NUM_PARTS=6)
        self.assertEqual(len(feats), 6)
        for a in _areas(feats):
            self.assertAlmostEqual(a, 100.0 / 6, places=3)
        # azimute visível só em "Quadrículas por quantidade"; grade girada cobre toda a área
        for cls, visible in ((PolygonDividerGridCount, True), (PolygonDividerGrid, False)):
            alg = cls()
            alg.initAlgorithm()
            is_advanced = bool(alg.parameterDefinition('AZIMUTH').flags() & PARAM_FLAG_ADVANCED)
            self.assertEqual(is_advanced, not visible, cls.__name__)
        _out, feats, direction = _run(PolygonDividerGridCount, _layer(SQUARE), NUM_PARTS=4, AZIMUTH=30,
                                      DIRECTION_OUTPUT='memory:')
        self.assertAlmostEqual(sum(_areas(feats)), 100.0, places=3)
        self.assertEqual(len(feats), 4)  # grade 2x2 ajustada à extensão na direção de 30°
        line = list(direction.getFeatures())[0].geometry().asPolyline()
        self.assertAlmostEqual(QgsPointXY(line[0]).azimuth(QgsPointXY(line[-1])), 30.0, places=3)
        # 300 m não divide 1000 m: bordas parciais descartadas quando pedido
        _out, partial, _ = _run(PolygonDividerGrid, _layer(SQUARE), CELL_WIDTH=300, CELL_HEIGHT=300)
        _out, whole, _ = _run(PolygonDividerGrid, _layer(SQUARE), CELL_WIDTH=300, CELL_HEIGHT=300,
                              KEEP_PARTIAL=False)
        self.assertEqual(len(partial), 16)
        self.assertEqual(len(whole), 9)

    def test_equal_area_with_remainder(self):
        _out, feats, _ = _run(PolygonDividerEqualArea, _layer(L_SHAPE), PART_AREA_HA=10, REMAINDER=0)
        areas = _areas(feats)
        self.assertEqual(len(areas), 8)
        for a in areas[:-1]:
            self.assertAlmostEqual(a, 10.0, places=3)
        self.assertAlmostEqual(areas[-1], 5.0, places=3)
        self.assertAlmostEqual(sum(areas), 75.0, places=3)

    def test_equal_area_distribute_and_strips(self):
        _out, feats, _ = _run(PolygonDividerEqualArea, _layer(L_SHAPE), PART_AREA_HA=10, REMAINDER=1)
        self.assertEqual(len(feats), 7)
        for a in _areas(feats):
            self.assertAlmostEqual(a, 75.0 / 7, places=3)
        _out, feats, _ = _run(PolygonDividerEqualCount, _layer(L_SHAPE), NUM_PARTS=5, SHAPE=1, AZIMUTH=30)
        self.assertEqual(len(feats), 5)
        for a in _areas(feats):
            self.assertAlmostEqual(a, 15.0, places=3)

    def test_parallel_strips(self):
        _out, feats, _ = _run(PolygonDividerStrips, _layer(SQUARE), AZIMUTH=90, STRIP_WIDTH=100)
        self.assertEqual(len(feats), 10)
        # horizontal: numeradas de Norte para Sul
        self.assertGreater(feats[0].geometry().centroid().asPoint().y(),
                           feats[-1].geometry().centroid().asPoint().y())
        _out, feats, direction = _run(PolygonDividerStrips, _layer(SQUARE), AZIMUTH=45, NUM_PARTS=5,
                                      DIRECTION_OUTPUT='memory:')
        self.assertEqual(len(feats), 5)
        self.assertAlmostEqual(sum(_areas(feats)), 100.0, places=3)
        arrows = list(direction.getFeatures())
        self.assertEqual(len(arrows), 1)
        line = arrows[0].geometry().asPolyline()
        az = QgsPointXY(line[0]).azimuth(QgsPointXY(line[-1]))
        self.assertAlmostEqual(az, 45.0, places=3)

    def test_voronoi_random_and_points(self):
        _out, feats, _ = _run(PolygonDividerVoronoi, _layer(SQUARE), NUM_PARTS=8, RANDOM_SEED=3, LLOYD_ITER=5)
        self.assertEqual(len(feats), 8)
        self.assertAlmostEqual(sum(_areas(feats)), 100.0, places=3)
        _out, again, _ = _run(PolygonDividerVoronoi, _layer(SQUARE), NUM_PARTS=8, RANDOM_SEED=3, LLOYD_ITER=5)
        self.assertEqual(_areas(feats), _areas(again))  # repetível com a mesma semente
        pts = _layer(['POINT(500250 7000500)', 'POINT(500750 7000500)', 'POINT(600000 7000500)'],
                     geom_type='Point')
        _out, feats, _ = _run(PolygonDividerVoronoi, _layer(SQUARE), SEED_POINTS=pts.id(), LLOYD_ITER=0)
        self.assertEqual(len(feats), 2)  # ponto fora do polígono ignorado
        for a in _areas(feats):
            self.assertAlmostEqual(a, 50.0, places=3)

    def test_percentages(self):
        _out, feats, _ = _run(PolygonDividerPercent, _layer(L_SHAPE), PERCENTAGES='50; 30', SHAPE=1)
        self.assertEqual([round(f['PERC'], 2) for f in feats], [50.0, 30.0, 20.0])
        _out, feats, _ = _run(PolygonDividerPercent, _layer(SQUARE), PERCENTAGES='25;25;25;25', SHAPE=0)
        self.assertEqual([round(f['PERC'], 2) for f in feats], [25.0] * 4)
        self.assertEqual(parse_percentages('33,5; 66,5%'), [33.5, 66.5])
        for bad in ('', 'abc', '10; -5'):
            with self.assertRaises(ValueError):
                parse_percentages(bad)

    def test_irregular_lines_zones_min_area(self):
        river = _layer(['LINESTRING(500300 6999900, 500700 7001100)'], geom_type='LineString')
        _out, feats, _ = _run(PolygonDividerIrregular, _layer(SQUARE), CUT_LINES=river.id())
        self.assertEqual(len(feats), 2)
        self.assertAlmostEqual(sum(_areas(feats)), 100.0, places=3)
        # linha curta não atravessa; prolongada em 200 m passa a dividir
        short = _layer(['LINESTRING(500500 7000100, 500500 7000900)'], geom_type='LineString')
        _out, feats, _ = _run(PolygonDividerIrregular, _layer(SQUARE), CUT_LINES=short.id())
        self.assertEqual(len(feats), 1)
        _out, feats, _ = _run(PolygonDividerIrregular, _layer(SQUARE), CUT_LINES=short.id(), LINE_EXTEND=200)
        self.assertEqual(len(feats), 2)
        zones = _layer(['POLYGON((500000 7000000, 500200 7000000, 500200 7001000, 500000 7001000, 500000 7000000))',
                        'POLYGON((500990 7000000, 501000 7000000, 501000 7001000, 500990 7001000, 500990 7000000))'],
                       fields='field=uso:string')
        out, feats, _ = _run(PolygonDividerIrregular, _layer(SQUARE), ZONES=zones.id(), ZONE_FIELD='uso')
        self.assertIn('ZONA', out.fields().names())
        self.assertEqual(len(feats), 3)
        self.assertEqual(sorted(str(f['ZONA']) for f in feats).count('NULL'), 1)
        _out, feats, _ = _run(PolygonDividerIrregular, _layer(SQUARE), ZONES=zones.id(), MIN_AREA_HA=5)
        self.assertEqual(len(feats), 2)  # faixa de 1 ha unida ao vizinho
        self.assertAlmostEqual(sum(_areas(feats)), 100.0, places=3)

    def test_geographic_input(self):
        wkt = 'POLYGON((-47.81 -2.95, -47.80 -2.95, -47.80 -2.94, -47.81 -2.94, -47.81 -2.95))'
        out, feats, _ = _run(PolygonDividerEqualCount, _layer(wkt, crs='EPSG:4674'), NUM_PARTS=4)
        self.assertEqual(out.crs().authid(), 'EPSG:4674')
        self.assertEqual(len(feats), 4)
        areas = _areas(feats)
        for a in areas:
            self.assertAlmostEqual(a, areas[0], places=3)
        self.assertTrue(110 < sum(areas) < 125)  # ~0,01° x 0,01° perto do Equador


if __name__ == '__main__':
    unittest.main()
