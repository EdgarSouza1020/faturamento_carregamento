"""Limpeza das pastas de saida: apaga pastas de DATA (AAAA-MM-DD) antigas.

Estrutura (ver config.py / orquestrador.py):
    PASTA_COMPARTILHADA/<AAAA-MM-DD>/<placa>_<romaneio>/IMPRIMIR.pdf
    PASTA_TRABALHO/<AAAA-MM-DD>/<placa>_<romaneio>/(arquivos soltos)

So mexe em pastas cujo NOME e uma data valida, com mais de
config.DIAS_RETENCAO_PASTAS dias - qualquer outra coisa (inclusive a propria
"pasta_auxiliar") e ignorada. A idade vem do NOME da pasta, nao da data de
modificacao (que numa pasta de rede pode mudar por motivos alheios).
"""
import re
import shutil
from datetime import date, datetime, timedelta
from pathlib import Path

import config

_PADRAO_DATA = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _limpar(raiz: Path, limite: date) -> int:
    if not raiz.is_dir():
        return 0
    apagadas = 0
    for pasta in raiz.iterdir():
        if not (pasta.is_dir() and _PADRAO_DATA.match(pasta.name)):
            continue
        try:
            data_pasta = datetime.strptime(pasta.name, "%Y-%m-%d").date()
        except ValueError:
            continue
        if data_pasta < limite:
            try:
                shutil.rmtree(pasta)
                apagadas += 1
                print(f"[limpeza] Pasta antiga apagada: {pasta}")
            except OSError as erro:
                print(f"[limpeza] Nao consegui apagar {pasta}: {erro!r}")
    return apagadas


def limpar_pastas_antigas() -> int:
    """Devolve quantas pastas de data foram apagadas. Nunca levanta erro."""
    if config.DIAS_RETENCAO_PASTAS <= 0:
        return 0
    limite = date.today() - timedelta(days=config.DIAS_RETENCAO_PASTAS)
    total = 0
    try:
        total += _limpar(Path(config.PASTA_COMPARTILHADA), limite)
        total += _limpar(Path(config.PASTA_TRABALHO), limite)
    except Exception as erro:  # limpeza nunca pode derrubar o worker
        print(f"[limpeza] Erro inesperado: {erro!r}")
    return total
