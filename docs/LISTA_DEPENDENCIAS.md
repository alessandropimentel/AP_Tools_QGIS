# 📦 Lista de Dependências — Plugin AP Toos

**Versão:** 1.0.6  

---

## 1. Dependências Obrigatórias (Nativas do QGIS)
As seguintes bibliotecas já acompanham qualquer instalação padrão do QGIS 3.x / 4.x:
- `qgis.core` (Motor de dados geoespaciais e Processing)
- `qgis.gui` (Interface gráfica do QGIS)
- `qgis.PyQt` (QtCore, QtGui, QtWidgets, QtNetwork)
- `sip` (Interoperabilidade entre C++ e Python)
- `processing` (Framework de algoritmos do QGIS)
- Python Standard Library (`os`, `sys`, `re`, `json`, `math`, `tempfile`, `zipfile`, `base64`, `urllib.parse`, `fractions`)

---

## 2. Dependências Opcionais e de Recursos Avançados
Utilizadas especificamente no algoritmo **Leitor de Fotos com OCR (`photo_reader.py`)**:

| Biblioteca | Finalidade | Como é Obtida / Gerenciada |
|---|---|---|
| **`piexif`** | Leitura e gravação de metadados GPS em cabeçalhos EXIF de fotografias | Instalada dinamicamente via `pip` gerenciado pelo QGIS (`QProcess`). Se indisponível, o plugin continua funcionando para leitura sem escrita física no arquivo. |
| **`Pillow` (PIL)** | Manipulação e conversão de formatos de imagem | Pré-instalada na maioria das distribuições do QGIS. |
| **`Windows UWP OCR`** | Mecanismo de OCR de alta precisão nativo do Windows 10/11 | Acessado de forma segura via PowerShell (`Windows.Media.Ocr.OcrEngine`). Não exige instalação de executáveis de terceiros. |
| **`pytesseract`** | Mecanismo de OCR alternativo (fallback) | Opcional; verificado dinamicamente se o Tesseract OCR estiver instalado no sistema. |
| **`pygeodesy`** | Conversão avançada de coordenadas militares MGRS | Opcional; caso ausente, o algoritmo utiliza o parser regex matemático embutido. |
