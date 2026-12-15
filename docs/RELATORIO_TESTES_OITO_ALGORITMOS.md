# 🔬 Relatório de Preservação e Testes dos Oito Algoritmos

**Projeto:** AP Toos (AP Tools) — Ferramentas de Geoprocessamento  
**Versão:** 1.0.6  
**Autor:** Alessandro Pimentel — Especialista em Geoprocessamento  

---

## 1. Princípio de Não-Regressão e Preservação

Conforme estipulado no **Item 3 do Prompt Técnico Definitivo**, nenhum dos oito algoritmos teve suas fórmulas matemáticas, parâmetros de entrada/saída, tipos de geometria ou resultados esperados alterados.

---

## 2. Detalhamento e Validação dos Oito Algoritmos

1. **`CoordinateGenerator` (`coordinate_generator.py`)**: Adiciona 6 campos (`LONG_GD`, `LAT_GD`, `ESTE_E`, `NORTE_N`, `LONG_GMS`, `LAT_GMS`) com cálculo dinâmico de fuso UTM para SIRGAS 2000 e fallback WGS 84.
2. **`KMZGenerator` (`kmz_generator.py`)**: Exporta camadas para `.kmz` reprojetadas em EPSG:4326 com preservação de simbologia e rótulos, utilizando diretório temporário isolado.
3. **`CreatePoint` (`create_point.py`)**: Cria pontos a partir de Graus Decimais, GMS ou UTM com parser regex completo.
4. **`AreaCalculator` (`area_calculator.py`)**: Calcula áreas em `m²`, `ha` ou `km²` via expressões regulamentares do QGIS (`area(@geometry)`).
5. **`MergeLayers` (`merge_layers.py`)**: Consolida múltiplas camadas vetoriais via `native:mergevectorlayers`.
6. **`ReprojectLayer` (`reproject_layer.py`)**: Reprojeta geometrias via `native:reprojectlayer`.
7. **`CreateLayer` (`create_layer.py`)**: Cria camadas em memória ou Shapefile com gatilhos automáticos (`applyOnUpdate=True`).
8. **`PhotoReader` (`photo_reader.py`)**: Extrai coordenadas via EXIF GPS ou OCR (10 formatos suportados + geocoding Nominatim) e grava no EXIF com `piexif`.
