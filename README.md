# 🧰 AP Toos — Ferramentas Profissionais de Geoprocessamento para QGIS

**Autor:** Alessandro Pimentel — Especialista em Geoprocessamento  
**Versão:** 1.2.0  
**Compatibilidade:** QGIS 3.22 até 4.99 (Arquitetura de Compatibilidade Dupla Qt5/PyQt5 e Qt6/PyQt6)  
**Licença:** GPL v2 ou posterior  

---

## 📌 Visão Geral

O **AP Toos** é um conjunto integrado de 14 algoritmos para o framework de Processamento do QGIS, projetado para aumentar a produtividade em rotinas de campo, análise espacial, geração de entregáveis e conversão geodésica.

O plugin conta com uma arquitetura técnica moderna baseada no módulo centralizado `compat.py`, garantindo estabilidade total em ambientes **QGIS 3.44+ (Qt5)** e preparação arquitetural para o **QGIS 4.x (Qt6)** sem abrir mão de suporte a versões legadas.

---

## 🛠️ As Ferramentas Integradas

1. **Gerador de Coordenadas:** Adiciona simultaneamente coordenadas em Graus Decimais (GD com 4 casas), coordenadas métricas UTM (fuso e hemisfério dinâmicos no SIRGAS 2000) e Graus/Minutos/Segundos (GMS formatado) na tabela de atributos.
2. **Gerador de KMZ:** Exporta qualquer camada vetorial para KMZ (Google Earth), reprojetando para WGS 84 e preservando a simbologia original da camada: símbolo único, categorizado, graduado ou por regras são convertidos em estilos KML (cor, contorno, espessura, opacidade); símbolos de ponto são renderizados pelo QGIS e embutidos como ícones; as feições são agrupadas em pastas pelas classes da legenda. Permite escolher um **campo de representação** cujo valor vira o nome/rótulo de cada feição.
3. **Criar Ponto (x,y):** Plota pontos diretamente a partir de coordenadas em Grau Decimal, GMS ou UTM, com parser inteligente para símbolos de graus e minutos.
4. **Calculadora de Área:** Calcula área em m², hectares (ha) ou km² com base nas expressões regulamentares do QGIS (`area(@geometry)`).
5. **Juntar Camada Vetorial:** Consolida múltiplas camadas vetoriais em uma única camada final com atributos mesclados.
6. **Reprojetar Camada Vetorial:** Converte camadas vetoriais para qualquer CRS de destino com alinhamento geométrico rigoroso.
7. **Criar Camada:** Cria camadas vetoriais (Ponto, Linha ou Polígono) temporárias ou em Shapefile com gatilhos de campos dinâmicos (`applyOnUpdate`) para área, perímetro, coordenadas e timestamps.
8. **Leitor de Fotos com OCR:** Extrai dados geográficos de fotos via metadados EXIF GPS ou via reconhecimento óptico de caracteres (OCR) com suporte a 10 formatos de coordenadas (GD, GMS, GMD, MGRS, UTM, ECEF, UPS, GNSS, Polar) e geocodificação Nominatim.
9. **Dividir Polígono** — seis ferramentas no grupo Vetores, uma por método, cada uma só com os parâmetros do seu método. Todas gravam os atributos originais + PARTE, METODO, AREA_HA e PERC:
   - **Dividir Polígono - Quadrículas:** quadrículas de dimensões iguais, com largura x altura em metros ou automática pelo número de quadrículas; rotação opcional da grade e opção de descartar quadrículas parciais.
   - **Dividir Polígono - Áreas Iguais:** partes com a mesma área (ex.: 10 ha cada) ou um número de partes, em blocos compactos ou faixas, com controle da sobra.
   - **Dividir Polígono - Faixas Paralelas:** faixas horizontais, verticais ou por azimute, por largura ou número de faixas, com seta opcional para visualizar a direção.
   - **Dividir Polígono - Voronoi:** setores de influência a partir de pontos informados ou aleatórios, com regularização de Lloyd.
   - **Dividir Polígono - Porcentagem:** partes com as porcentagens informadas (ex.: 50; 30; 20).
   - **Dividir Polígono - Irregular:** divisão por linhas de corte (rios, estradas) e zonas com campo de critério, unindo pedaços menores que a área mínima.

---

*© Alessandro Pimentel 2026 — Especialista em Geoprocessamento*
