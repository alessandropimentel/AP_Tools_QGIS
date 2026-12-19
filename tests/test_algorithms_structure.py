# -*- coding: utf-8 -*-
"""
Testes de Estrutura e Interface dos 16 Algoritmos do AP Toos
© Alessandro Pimentel 2026, Especialista em Geoprocessamento
"""

import unittest
from AP_Toos.ap_toos_provider import APToosProvider
from AP_Toos.algorithms.coordinate_generator import CoordinateGenerator
from AP_Toos.algorithms.kmz_generator import KMZGenerator
from AP_Toos.algorithms.create_point import CreatePoint
from AP_Toos.algorithms.area_calculator import AreaCalculator
from AP_Toos.algorithms.merge_layers import MergeLayers
from AP_Toos.algorithms.reproject_layer import ReprojectLayer
from AP_Toos.algorithms.photo_reader import PhotoReader
from AP_Toos.algorithms.create_layer import CreateLayer
from AP_Toos.algorithms.polygon_divider import DIVIDER_ALGORITHMS


class TestAlgorithmsStructure(unittest.TestCase):
    """Verifica a integridade estrutural e registro de todos os 16 algoritmos."""

    def setUp(self):
        self.provider = APToosProvider()
        self.algorithms = [
            CoordinateGenerator(),
            KMZGenerator(),
            CreatePoint(),
            AreaCalculator(),
            MergeLayers(),
            ReprojectLayer(),
            PhotoReader(),
            CreateLayer()
        ] + [cls() for cls in DIVIDER_ALGORITHMS]

    def test_provider_identity(self):
        """Verifica se o identificador e nome do provedor estão corretos."""
        self.assertEqual(self.provider.id(), 'ap_toos')
        self.assertIn('AP Toos', self.provider.name())
        self.assertIn('AP Toos', self.provider.longName())

    def test_all_algorithms_present(self):
        """Verifica se exatamente 16 algoritmos estão definidos e carregados."""
        self.assertEqual(len(self.algorithms), 16)
        names = [alg.name() for alg in self.algorithms]
        expected_names = [
            'coordinate_generator',
            'kmz_generator',
            'create_point',
            'area_calculator',
            'merge_layers',
            'reproject_layer',
            'photo_reader',
            'create_layer',
            'polygon_divider_grid_size',
            'polygon_divider_grid_count',
            'polygon_divider_equal_area',
            'polygon_divider_equal_count',
            'polygon_divider_strips',
            'polygon_divider_voronoi',
            'polygon_divider_percent',
            'polygon_divider_irregular'
        ]
        for expected in expected_names:
            self.assertIn(expected, names)

    def test_algorithms_metadata(self):
        """Verifica se cada algoritmo possui displayName, group, groupId e shortHelpString válidos."""
        for alg in self.algorithms:
            name = alg.name()
            self.assertTrue(len(name) > 0, f"Algoritmo {alg} sem name()")
            self.assertTrue(len(alg.displayName()) > 0, f"Algoritmo {name} sem displayName()")
            self.assertTrue(len(alg.group()) > 0, f"Algoritmo {name} sem group()")
            self.assertTrue(len(alg.groupId()) > 0, f"Algoritmo {name} sem groupId()")
            self.assertTrue(len(alg.shortHelpString()) > 0, f"Algoritmo {name} sem shortHelpString()")
            self.assertIsNotNone(alg.createInstance(), f"Algoritmo {name} falhou em createInstance()")

    def test_algorithms_init_parameters(self):
        """Verifica se o método initAlgorithm roda sem erros em todos os 16 algoritmos."""
        for alg in self.algorithms:
            alg.initAlgorithm()
            self.assertTrue(len(alg.parameterDefinitions()) > 0, f"Algoritmo {alg.name()} não registrou parâmetros.")


if __name__ == '__main__':
    unittest.main()
