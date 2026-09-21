"""Junta os PDFs gerados (NF, romaneio, vale pallet, listagem) em um unico
arquivo, pronto pra portaria imprimir com um clique so (Ctrl+P uma vez).
"""
from pathlib import Path

from pypdf import PdfWriter


def montar_pdf_final(pasta_destino, arquivos_e_copias, nome_saida="IMPRIMIR.pdf"):
    """Junta varios PDFs num arquivo so, repetindo cada um pela qtd de copias.

    `arquivos_e_copias` e uma lista de tuplas (caminho_do_pdf, copias), na
    ordem em que devem aparecer no arquivo final. Exemplo:
        [(nf_pdf, 1), (romaneio_pdf, 3), (vale_pallet_pdf, 1), (listagem_pdf, 2)]

    Levanta FileNotFoundError se algum dos PDFs ainda nao existir (sinal de
    que essa etapa deve ser tentada de novo mais tarde).
    """
    escritor = PdfWriter()

    for caminho, copias in arquivos_e_copias:
        caminho = Path(caminho)
        if not caminho.exists():
            raise FileNotFoundError(f"PDF nao encontrado: {caminho}")
        for _ in range(copias):
            escritor.append(str(caminho))

    caminho_saida = Path(pasta_destino) / nome_saida
    with open(caminho_saida, "wb") as arquivo_saida:
        escritor.write(arquivo_saida)

    return caminho_saida
