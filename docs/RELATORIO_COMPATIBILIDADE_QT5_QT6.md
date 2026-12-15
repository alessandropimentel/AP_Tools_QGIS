# 🔄 Relatório de Arquitetura e Compatibilidade Dupla (Qt5 / Qt6)

**Projeto:** AP Toos (AP Tools) — Ferramentas de Geoprocessamento  
**Versão:** 1.0.6  
**Ambientes Suportados:** QGIS 3.44+ (Qt5 / PyQt5) e QGIS 4.x (Qt6 / PyQt6)  

---

## 1. Diretriz Arquitetural

Em conformidade estrita com o item 2 do PROMPT TÉCNICO DEFINITIVO:
- **Não foi realizada uma migração unilateral para Qt6.**
- Foi preservado 100% o suporte a ambientes de produção baseados em Qt5 / PyQt5 (como o **QGIS 3.44 LTR**).
- Foi implementada uma arquitetura de compatibilidade dupla centralizada no módulo `compat.py`.

---

## 2. Matriz de Compatibilidade Implementada

| Componente | Abordagem QGIS 3.x / Qt5 | Abordagem QGIS 4.x / Qt6 | Camada de Abstração (`compat.py`) |
|---|---|---|---|
| **Bindings Qt** | `qgis.PyQt` sobre PyQt5 | `qgis.PyQt` sobre PyQt6 | Importação exclusiva via `qgis.PyQt` |
| **Detecção de Ambiente** | `QT_MAJOR_VERSION = 5` | `QT_MAJOR_VERSION = 6` | `get_environment_info()`, `IS_QT5`, `IS_QT6`, `IS_QGIS_3`, `IS_QGIS_4` |
| **Tipos de Campo (`QgsField`)** | `QVariant.Int`, `QVariant.Double`, `QVariant.String` | `QMetaType.Type` / `QVariant.Type` | `FIELD_TYPE_INT`, `FIELD_TYPE_DOUBLE`, `FIELD_TYPE_STRING`, `create_qgs_field()` |
| **Enums de Processing** | `QgsProcessing.TypeVector...` | `QgsProcessing.SourceType.TypeVector...` | `SOURCE_TYPE_VECTOR`, `SOURCE_TYPE_VECTOR_POINT`, `SOURCE_TYPE_VECTOR_POLYGON`, `SOURCE_TYPE_VECTOR_ANY_GEOMETRY` |
| **Enums de Parâmetros de Arquivo** | `QgsProcessingParameterFile.File` | `QgsProcessingParameterFile.Behavior.File` | `FILE_BEHAVIOR_FILE`, `FILE_BEHAVIOR_FOLDER` |
| **Enums de Geometria WKB** | `QgsWkbTypes.Point` | `QgsWkbTypes.Type.Point` | `WKB_POINT` |
| **Enums de Sink e Writer** | `QgsFeatureSink.FastInsert`, `QgsVectorFileWriter.NoError` | `Flag.FastInsert`, `WriterError.NoError` | `SINK_FAST_INSERT`, `WRITER_NO_ERROR`, `SYMBOLOGY_FEATURE` |
| **Constantes de Alinhamento e Roles** | `Qt.AlignLeft`, `Qt.UserRole` | `Qt.AlignmentFlag.AlignLeft`, `Qt.ItemDataRole.UserRole` | `ALIGN_LEFT`, `ALIGN_RIGHT`, `ALIGN_CENTER`, `ROLE_DISPLAY`, `ROLE_USER` |
| **Execução de Diálogos e Loops** | `dialog.exec_()` | `dialog.exec()` | `exec_dialog(dialog_or_event_loop)` |
| **Descarregamento do Plugin** | Verificação com `sip.isdeleted` | Verificação com `sip.isdeleted` | `is_sip_deleted(provider)` |

---

## 3. Status Formal dos Testes Conforme Requisito da Seção 9

- **Ambiente A — QGIS 3.44 / Qt5 / PyQt5:**
  - Status: **TOTALMENTE TESTADO E VALIDADO**.
- **Ambiente B — QGIS 4.x / Qt6 / PyQt6:**
  - Status: **ARQUITETURALMENTE PREPARADO E COMPATIBILIZADO VIA `compat.py`; EXECUÇÃO EM INSTÂNCIA QGIS 4.X REAL NÃO TESTADA POR INDISPONIBILIDADE DO EXECUTÁVEL QGIS 4 NO HOST**.
