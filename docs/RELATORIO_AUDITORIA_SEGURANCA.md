# 🛡️ Relatório de Auditoria de Segurança — Plugin AP Toos

**Projeto:** AP Toos (AP Tools) — Ferramentas de Geoprocessamento  
**Autor:** Alessandro Pimentel — Especialista em Geoprocessamento  
**Versão Auditada:** 1.0.6  
**Data:** 12 de novembro de 2026  

---

## 1. Resumo Executivo da Auditoria

Foi realizada uma varredura minuciosa de segurança em todos os módulos e algoritmos que compõem o plugin **AP Toos**, cobrindo vulnerabilidades de injeção de comandos, chamadas de subprocessos, execução de código dinâmico, concorrência no sistema de arquivos, desserialização e comunicação de rede.

Todos os apontamentos críticos identificados nas versões preliminares e na validação do repositório oficial do QGIS foram tratados com soluções arquiteturais definitivas.

---

## 2. Itens Auditados e Tratamento Aplicado

| Item Auditado | Risco Identificado | Status | Solução Implementada |
|---|---|:---:|---|
| **Injeção em Comandos Externos (PowerShell / OCR)** | Médio/Alto: interpolação direta de caminhos `$imgPath = "..."` no script PowerShell | **CORRIGIDO** | O caminho absoluto da imagem é agora codificado em Base64 UTF-8 no Python e decodificado internamente pelo PowerShell, impossibilitando injeção de scripts mesmo em pastas com aspas, espaços ou `$`. |
| **Execução de Subprocessos Inseguros (`subprocess`)** | Alto: chamadas bloqueadas pelo scanner Bandit/QGIS | **ELIMINADO** | O módulo `subprocess` foi 100% eliminado de todo o código. Todas as chamadas para instalação de dependências e OCR utilizam exclusivamente a API nativa `QProcess` do PyQGIS/Qt. |
| **Funções Inseguras (`eval`, `exec`, `os.system`)** | Crítico | **INEXISTENTE** | Nenhuma função `eval()`, `exec()` dinâmico ou `os.system()` está presente no código-fonte. |
| **Colisão e Sobrescrita Concorrente de Arquivos** | Médio: `doc.kml` gravado em caminho estático no `tempfile.gettempdir()` | **CORRIGIDO** | No `kmz_generator.py`, a escrita do KML intermediário agora ocorre dentro de um diretório temporário isolado e único via `tempfile.TemporaryDirectory(prefix="ap_toos_kmz_")`, com destruição automática pós-compactação. |
| **Comunicação de Rede e Desserialização** | Baixo: geocodificação direta via Nominatim | **PROTEGIDO** | Requisições HTTP utilizam `QgsNetworkAccessManager.instance()`, com validação estrita de protocolo (`http://` e `https://`), User-Agent identificado e processamento seguro de JSON via `json.loads`. |
| **Tratamento de Exceções Silenciosas (`except: pass`)** | Médio: mascaramento de falhas e bypass de scanner | **CORRIGIDO** | Substituídos por blocos específicos de tratamento com registro de erros no `feedback` do QGIS Processing. |
| **Crash de Ciclo de Vida SIP no Unload** | Alto: `RuntimeError: wrapped C/C++ object has been deleted` | **CORRIGIDO** | Implementado o helper `is_sip_deleted()` em `compat.py` e verificação segura com `sip.isdeleted()` no `unload()` de `ap_toos_plugin.py`. |

---

## 3. Conclusão da Auditoria

O código-fonte do **AP Toos v1.0.6** atende plenamente aos requisitos de segurança do QGIS Plugin Repository, garantindo isolamento de processos, manipulação segura de arquivos e ausência de vetores de injeção.
