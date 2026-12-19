# 📝 Histórico de Modificações (Changelog) — AP Toos

## Versão 1.2.0 (19/12/2026) — Ferramentas Dividir Polígono
- **Dividir Polígono** (`algorithms/polygon_divider.py`): novo grupo **Vetores - Dividir Polígono** com oito ferramentas, uma por método/modo (Quadrículas por tamanho, Quadrículas por quantidade, Áreas iguais por hectare, Áreas iguais por número de partes, Faixas paralelas, Diagrama de Voronoi, Divisão por porcentagem, Divisão irregular). Cada uma mostra só os parâmetros essenciais; opções secundárias em "Parâmetros avançados". A direção é um único campo de azimute (0 = Norte-Sul, 90 = Leste-Oeste). Classe base comum `_PolygonDividerBase`.
  - **Quadrículas de dimensões iguais:** tamanho definido (largura x altura, m) ou automático (grade ajustada à extensão da feição a partir do número de quadrículas); opção de descartar quadrículas parciais da borda; rotação pelo azimute personalizado.
  - **Áreas iguais:** área por parte (ha) ou número de partes, por bisseção numérica (precisão de ~1e-9 da área); sobra como parte própria ou distribuída; formato em blocos compactos (zigue-zague) ou faixas.
  - **Faixas paralelas:** horizontais, verticais ou por azimute; por largura (m) ou número de faixas.
  - **Voronoi:** pontos geradores de uma camada ou aleatórios com semente repetível; iterações de Lloyd para setores mais regulares.
  - **Porcentagem:** lista separada por `;` (aceita vírgula decimal); soma < 100% gera uma parte com a sobra.
  - **Irregular:** linhas de corte (com prolongamento opcional) e zonas com campo de critério (campo ZONA na saída); pedaços menores que a área mínima são unidos ao vizinho com maior fronteira comum.
  - **Direção (visualização):** saída opcional com uma seta por feição, estilizada automaticamente, mostrando o azimute usado.
- Cálculos em metros: SRC da camada quando projetado em metros; senão, projeção Azimutal Equivalente de Lambert centrada na camada (áreas preservadas). Resultado no SRC original.
- `compat.py`: novos enums PARAM_FLAG_ADVANCED, SOURCE_TYPE_VECTOR_LINE, NUMBER_DOUBLE/INTEGER, WKB_LINESTRING, WKB_MULTIPOLYGON, GEOM_TYPE_POLYGON, DISTANCE_METERS.
- `gerar_zip.py`: o ZIP passa a ser gerado como `AP_Toos_v<versão>.zip`.
- Testes: `tests/test_polygon_divider.py` (10 casos, cobrindo as oito ferramentas, o grupo, o limite de parâmetros visíveis e camada geográfica).
## Versão 1.1.1 (15/12/2026) — Correções exigidas pela análise de segurança (Bandit)
- Removidos todos os blocos `try/except/pass` (B110) e `try/except/continue` (B112) de `photo_reader.py` e `compat.py`.
- Conversões garantidas pelo regex deixaram de ficar dentro de `try`; as demais capturam apenas exceções específicas (`ValueError`, `KeyError`, `QgsCsException`, `OSError`, `ImportError`) e retornam um resultado explícito.
- Novos auxiliares: `_remove_temp_file`, `_transform_to_wgs84`, `_parse_geocode_result`, `_parse_ocr_gms_groups`, `_mgrs_with_pygeodesy`.

## Versão 1.1.0 (15/12/2026) — KMZ com simbologia e compatibilidade QGIS 4
- **Gerador de KMZ reescrito:** a exportação deixou de usar o driver KML do GDAL (que descartava a maior parte da simbologia) e passou a ler o renderizador da camada. Cada classe da legenda vira um `<Style>` KML; símbolos de ponto são renderizados pelo QGIS como ícones PNG dentro do KMZ (`files/`); feições agrupadas em pastas por classe; feições ocultas pela simbologia não são exportadas.
- **Campo de representação:** novo parâmetro para escolher o campo usado como nome (`<name>`) das feições, com opção de exibi-lo como rótulo no mapa (inclusive em linhas e polígonos). Novas opções para incluir a tabela de atributos e agrupar por classe.
- **`compat.py` restaurado:** o módulo estava ausente da pasta do plugin, impedindo o carregamento. Recriado com resolução de enums para QGIS 3.22+ e QGIS 4.
- **QGIS 4 / Qt6:** `supportsQt6=True` no metadata; `sip` importado via `qgis.PyQt`; `QVariant` removido do Gerador de Coordenadas; `QNetworkReply.NoError` resolvido via `compat`; registro do provedor em `initProcessing()` (`hasProcessingProvider=yes`).
- **Segurança (Leitor de Fotos):** removida a instalação automática de pacotes via `pip` (agora apenas orienta o usuário); OCR via PowerShell com `-EncodedCommand`, sem `-ExecutionPolicy Bypass` e sem script `.ps1` temporário; timeout de 120 s no OCR e de 15 s nas requisições de rede; apenas HTTPS; intervalo de 1 s entre consultas ao Nominatim; arquivo temporário de conversão PNG→JPG criado com `mkstemp`; removidas coordenadas fixas de teste que eram atribuídas a qualquer foto com "coord1" no nome; leitura de sidecar limitada a 1 MB.
- **Gerador de Coordenadas e Criar Camada (ponto):** campos UTM renomeados de `LONG_UTM`/`LAT_UTM` para `ESTE_E`/`NORTE_N`.
- **Leitor de Fotos (OCR):** coordenadas GMS com símbolo de grau (`°`/`º`) e aspas tipográficas (`’ ”`) passaram a ser reconhecidas; antes o símbolo era removido antes da análise.
- **Correção:** os algoritmos chamavam `self.tr()`, que não existe em `QgsProcessingAlgorithm`, gerando `AttributeError` ao exibir mensagens de erro.

---

## Versão 1.0.6 (12/11/2026) — Reestruturação Técnica e Arquitetura Dupla
- **Módulo `compat.py` Centralizado:** Criada a camada de abstração para interoperabilidade transparente entre QGIS 3.44+ (Qt5/PyQt5) e QGIS 4.x (Qt6/PyQt6).
- **Tratamento de Enums:** Mapeamento dinâmico de enums de tipo de fonte (`SourceType`), geometria (`QgsWkbTypes`), destino de feições (`FeatureSink`), escrita vetorial (`VectorFileWriter`) e parâmetros de arquivo (`ParameterFile`).
- **Segurança Reforçada no PowerShell OCR:** Eliminação de interpolação direta de caminhos em scripts PowerShell; implementação de codificação segura em Base64 UTF-8.
- **Isolamento de Arquivos Temporários:** No algoritmo `KMZGenerator`, substituição do arquivo fixo `doc.kml` por diretórios temporários descartáveis (`tempfile.TemporaryDirectory`).
- **Eliminação de `subprocess` e `urllib` Legados:** Código 100% migrado para a stack nativa `QProcess` e `QgsNetworkAccessManager`.
- **Prevenção de Falha C++ SIP no Unload:** Uso de `is_sip_deleted()` com tratamento seguro de descarregamento no `ap_toos_plugin.py`.
- **Suíte de Testes Automatizados:** Adição de testes unitários para o módulo `compat`, cálculos matemáticos/geoespaciais e integridade dos 8 algoritmos.

---

## Versão 1.0.5 (17/07/2026)
- Correção dos 22 avisos de enums Qt6 reportados pelo validador do repositório oficial do QGIS.
- Remoção definitiva de chamadas `subprocess` em `photo_reader.py`.
- Implementação de `sip.isdeleted()` no método `unload()` do plugin.

---

## Versões 1.0.0 a 1.0.4
- Versões iniciais e estabilização das ferramentas de Geoprocessamento: Gerador de Coordenadas, Gerador de KMZ, Criar Ponto, Calculadora de Área, Juntar Camadas, Reprojetar Camada, Leitor de Fotos com OCR e Criar Camada.
