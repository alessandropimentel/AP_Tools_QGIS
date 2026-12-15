# -*- coding: utf-8 -*-
"""
Testes Unitários de Cálculos Matemáticos e Geoespaciais dos Algoritmos
© Alessandro Pimentel 2026, Especialista em Geoprocessamento
"""

import unittest
from AP_Toos.algorithms.coordinate_generator import get_sirgas2000_utm_epsg, format_dms
from AP_Toos.algorithms.create_point import parse_dms
from AP_Toos.algorithms.photo_reader import PhotoReader


class TestCoordinateCalculations(unittest.TestCase):
    """Testa a integridade matemática das fórmulas e parsers geoespaciais."""

    def test_utm_epsg_determination(self):
        """Testa a determinação do fuso UTM e código EPSG para SIRGAS 2000 e fallback."""
        epsg_belem = get_sirgas2000_utm_epsg(-48.5, -1.45)
        self.assertEqual(epsg_belem, 31982)

        epsg_sp = get_sirgas2000_utm_epsg(-46.6, -23.5)
        self.assertEqual(epsg_sp, 31983)

        # Manaus (-60.02) fica no fuso 20S
        epsg_manaus = get_sirgas2000_utm_epsg(-60.02, -3.1)
        self.assertEqual(epsg_manaus, 31980)

        # Exatamente sobre o meridiano divisório -60°: convenção UTM atribui ao fuso seguinte (21S)
        epsg_divisa = get_sirgas2000_utm_epsg(-60.0, -3.1)
        self.assertEqual(epsg_divisa, 31981)

        epsg_rr = get_sirgas2000_utm_epsg(-60.6, 2.8)
        self.assertEqual(epsg_rr, 31974)

    def test_format_dms(self):
        """Testa a conversão de Graus Decimais para string GMS formatada."""
        dms_lon = format_dms(-47.801911, is_lat=False)
        self.assertTrue(dms_lon.endswith('W'))
        self.assertIn('47°', dms_lon)

        dms_lat = format_dms(-2.942750, is_lat=True)
        self.assertTrue(dms_lat.endswith('S'))
        self.assertIn('2°', dms_lat)

        dms_east = format_dms(15.5, is_lat=False)
        self.assertTrue(dms_east.endswith('E'))

        dms_north = format_dms(10.25, is_lat=True)
        self.assertTrue(dms_north.endswith('N'))

    def test_parse_dms(self):
        """Testa o parser de strings GMS para graus decimais."""
        val1 = parse_dms("47°48'6,88\"W")
        self.assertAlmostEqual(val1, -47.8019111, places=4)

        val2 = parse_dms("2°56'33,90\"S")
        self.assertAlmostEqual(val2, -2.94275, places=4)

        val3 = parse_dms("47°48'6,88\"O")
        self.assertAlmostEqual(val3, -47.8019111, places=4)

        val4 = parse_dms("-47.8019")
        self.assertAlmostEqual(val4, -47.8019, places=4)

    def test_photo_reader_conversions(self):
        """Testa os métodos de conversão do leitor de fotos."""
        reader = PhotoReader()

        deg = reader.convert_to_degrees([23, 30, 0])
        self.assertEqual(deg, 23.5)

        lat, lon = reader.ecef_to_wgs84(6378137.0, 0, 0)
        self.assertIsNotNone(lat)
        self.assertIsNotNone(lon)
        self.assertAlmostEqual(lat, 0.0, places=2)
        self.assertAlmostEqual(lon, 0.0, places=2)

        lat_gd, lon_gd, fmt = reader.parse_coordinates_from_text("-2.9427, -47.8019")
        self.assertEqual(fmt, 'GD')
        self.assertAlmostEqual(lat_gd, -2.9427, places=4)
        self.assertAlmostEqual(lon_gd, -47.8019, places=4)

        lat_gms, lon_gms, fmt2 = reader.parse_coordinates_from_text("2°56'33.9\"S 47°48'6.8\"W")
        self.assertEqual(fmt2, 'GMS')
        self.assertAlmostEqual(lat_gms, -2.94275, places=3)
        self.assertAlmostEqual(lon_gms, -47.8019, places=3)


if __name__ == '__main__':
    unittest.main()
