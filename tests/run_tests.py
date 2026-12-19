# -*- coding: utf-8 -*-
"""
Executor de Testes Automatizados do AP Toos
© Alessandro Pimentel 2026, Especialista em Geoprocessamento
"""

import sys
import os
import unittest

# Adicionar a pasta pai de AP_Toos ao sys.path para permitir importações relativas
plugins_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..'))
if plugins_dir not in sys.path:
    sys.path.insert(0, plugins_dir)

from AP_Toos.tests.test_compat import TestCompatModule
from AP_Toos.tests.test_coordinate_calculations import TestCoordinateCalculations
from AP_Toos.tests.test_algorithms_structure import TestAlgorithmsStructure
from AP_Toos.tests.test_kmz_generator import TestKMZGenerator
from AP_Toos.tests.test_polygon_divider import TestPolygonDivider


def run_all_tests():
    """Executa todas as suítes de testes unitários do AP Toos."""
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()

    suite.addTests(loader.loadTestsFromTestCase(TestCompatModule))
    suite.addTests(loader.loadTestsFromTestCase(TestCoordinateCalculations))
    suite.addTests(loader.loadTestsFromTestCase(TestAlgorithmsStructure))
    suite.addTests(loader.loadTestsFromTestCase(TestKMZGenerator))
    suite.addTests(loader.loadTestsFromTestCase(TestPolygonDivider))

    runner = unittest.TextTestRunner(verbosity=2)
    result = runner.run(suite)
    return result


if __name__ == '__main__':
    res = run_all_tests()
    sys.exit(0 if res.wasSuccessful() else 1)
