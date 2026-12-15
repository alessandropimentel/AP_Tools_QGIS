# -*- coding: utf-8 -*-
"""
Testes Unitários para o Módulo de Compatibilidade (compat.py)
© Alessandro Pimentel 2026, Especialista em Geoprocessamento
"""

import unittest
from AP_Toos import compat


class TestCompatModule(unittest.TestCase):
    """Testa a camada de abstração e compatibilidade dupla."""

    def test_environment_detection(self):
        """Testa se as variáveis de detecção de ambiente retornam valores consistentes."""
        env = compat.get_environment_info()
        self.assertIsInstance(env, dict)
        self.assertIn('qgis_version', env)
        self.assertIn('qt_major', env)
        self.assertIn('binding_name', env)
        self.assertIn(env['binding_name'], ['PyQt5', 'PyQt6'])
        self.assertTrue(compat.IS_QT5 or compat.IS_QT6)
        self.assertTrue(compat.IS_QGIS_3 or compat.IS_QGIS_4)

    def test_field_types(self):
        """Testa se as constantes de tipo de campo estão definidas e não são nulas."""
        self.assertIsNotNone(compat.FIELD_TYPE_INT)
        self.assertIsNotNone(compat.FIELD_TYPE_DOUBLE)
        self.assertIsNotNone(compat.FIELD_TYPE_STRING)

    def test_create_qgs_field(self):
        """Testa a criação de QgsField compatível com o ambiente em execução."""
        fld_int = compat.create_qgs_field('test_int', compat.FIELD_TYPE_INT, 'Integer')
        self.assertEqual(fld_int.name(), 'test_int')

        fld_double = compat.create_qgs_field('test_double', compat.FIELD_TYPE_DOUBLE, 'Double', 20, 4)
        self.assertEqual(fld_double.name(), 'test_double')
        self.assertEqual(fld_double.precision(), 4)

        fld_str = compat.create_qgs_field('test_str', compat.FIELD_TYPE_STRING, 'String', 100)
        self.assertEqual(fld_str.name(), 'test_str')
        self.assertEqual(fld_str.length(), 100)

    def test_processing_enums(self):
        """Testa se os enums de tipo de fonte e arquivos foram resolvidos com sucesso."""
        self.assertIsNotNone(compat.SOURCE_TYPE_VECTOR)
        self.assertIsNotNone(compat.SOURCE_TYPE_VECTOR_POINT)
        self.assertIsNotNone(compat.SOURCE_TYPE_VECTOR_POLYGON)
        self.assertIsNotNone(compat.SOURCE_TYPE_VECTOR_ANY_GEOMETRY)
        self.assertIsNotNone(compat.FILE_BEHAVIOR_FILE)
        self.assertIsNotNone(compat.FILE_BEHAVIOR_FOLDER)

    def test_core_enums(self):
        """Testa enums do QGIS Core."""
        self.assertIsNotNone(compat.WKB_POINT)
        self.assertIsNotNone(compat.SINK_FAST_INSERT)
        self.assertIsNotNone(compat.WRITER_NO_ERROR)
        self.assertIsNotNone(compat.SYMBOLOGY_FEATURE)
        self.assertIsNotNone(compat.SAFE_NULL)

    def test_sip_deleted_helper(self):
        """Testa o helper is_sip_deleted para evitar RuntimeErrors."""
        self.assertTrue(compat.is_sip_deleted(None))

    def test_exec_dialog_helper(self):
        """Testa o helper exec_dialog com objetos simulando Qt5 e Qt6."""
        class MockDialogQt6:
            def exec(self):
                return 1

        class MockDialogQt5:
            def exec_(self):
                return 1

        self.assertEqual(compat.exec_dialog(MockDialogQt6()), 1)
        self.assertEqual(compat.exec_dialog(MockDialogQt5()), 1)


if __name__ == '__main__':
    unittest.main()
