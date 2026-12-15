# -*- coding: utf-8 -*-
"""
Empacotamento limpo do plugin AP Toos em ZIP pronto para instalação no QGIS
("Complementos > Gerenciar e Instalar > Instalar a partir do ZIP") e para
envio ao repositório oficial (plugins.qgis.org).

Uso:  python gerar_zip.py
Saída: ../AP_Toos_v<versão>.zip  (versão lida do metadata.txt; pasta raiz interna: AP_Toos/)

© Alessandro Pimentel 2026, Especialista em Geoprocessamento
"""

import configparser
import os
import re
import sys
import zipfile

PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
# Nome fixo da pasta do plugin dentro do ZIP (independe do nome do clone git)
PLUGIN_NAME = 'AP_Toos'
PARENT_DIR = os.path.dirname(PLUGIN_DIR)

EXCLUDED_DIRS = {'__pycache__', '.git', '.github', '.agents', '.gemini', '.vscode',
                 '.idea', 'tests', 'scratch'}
EXCLUDED_FILES = {'gerar_zip.py', 'gerar_zip.bat', 'coord1.png', '.gitignore'}
EXCLUDED_EXT = ('.pyc', '.pyo', '.pyd', '.zip', '.bat', '.exe', '.dll', '.so', '.log')
REQUIRED = ('__init__.py', 'metadata.txt', 'LICENSE', 'icon.png')


def check_metadata():
    cfg = configparser.ConfigParser(interpolation=None)
    cfg.read(os.path.join(PLUGIN_DIR, 'metadata.txt'), encoding='utf-8')
    general = cfg['general']
    for key in ('name', 'qgisMinimumVersion', 'description', 'about', 'version',
                'author', 'email', 'repository'):
        if not general.get(key, '').strip():
            raise SystemExit("metadata.txt: campo obrigatório ausente: " + key)
    if general.get('supportsQt6', '').strip().lower() not in ('true', 'yes'):
        print("AVISO: supportsQt6 não está ativo; o QGIS 4 não carregará o plugin.")
    if general.get('email', '').strip().endswith('@example.com'):
        print("AVISO: o e-mail em metadata.txt é um exemplo; o repositório oficial exige um e-mail válido.")
    return general.get('version')


def build():
    for name in REQUIRED:
        if not os.path.isfile(os.path.join(PLUGIN_DIR, name)):
            raise SystemExit("Arquivo obrigatório ausente: " + name)
    version = check_metadata().strip()
    if not re.fullmatch(r'[0-9A-Za-z._-]+', version):
        raise SystemExit("metadata.txt: versão inválida para nome de arquivo: " + version)
    zip_path = os.path.join(PARENT_DIR, '{}_v{}.zip'.format(PLUGIN_NAME, version))

    written = []
    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
        for root, dirs, files in os.walk(PLUGIN_DIR):
            dirs[:] = sorted(d for d in dirs if d not in EXCLUDED_DIRS and not d.startswith('.'))
            for f in sorted(files):
                if f in EXCLUDED_FILES or f.lower().endswith(EXCLUDED_EXT):
                    continue
                abs_file = os.path.join(root, f)
                if os.path.islink(abs_file):
                    continue
                rel = PLUGIN_NAME + '/' + os.path.relpath(abs_file, PLUGIN_DIR).replace(os.sep, '/')
                zipf.write(abs_file, rel)
                written.append(rel)

    with zipfile.ZipFile(zip_path) as zipf:
        bad = zipf.testzip()
        if bad:
            raise SystemExit("ZIP corrompido: " + bad)

    print("Plugin {} v{} empacotado ({} arquivos):".format(PLUGIN_NAME, version, len(written)))
    for rel in written:
        print("  " + rel)
    print("ZIP gerado em: " + zip_path)


if __name__ == '__main__':
    sys.exit(build())
