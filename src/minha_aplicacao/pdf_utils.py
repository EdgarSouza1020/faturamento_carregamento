"""Junta os PDFs gerados (NF, romaneio, vale pallet, listagem) em um unico
arquivo, pronto pra portaria imprimir com um clique so (Ctrl+P uma vez).
"""
import re
from pathlib import Path

from pypdf import PdfReader, PdfWriter


def listagem_com_nota_fiscal(caminho, carrinhos_sem_nf=()) -> bool:
    """True se a listagem tem pelo menos 1 linha de volume e TODAS as linhas
    tem algo escrito na coluna "Nota Fiscal ERP".

    `carrinhos_sem_nf`: carrinhos de notas de tele-vendas, que o robo nao fatura
    - a linha desses carrinhos PODE ficar sem nota fiscal (e a unica excecao).

    Usa o texto em modo "layout" (mantem as colunas alinhadas com espacos). Os
    valores ficam alguns caracteres deslocados em relacao ao titulo, entao cada
    valor da linha e atribuido a coluna cujo titulo esta MAIS PERTO (os titulos
    ficam a 15+ caracteres um do outro). Linha de volume = linha que comeca
    colada na margem esquerda (o rodape "Pagina" vem indentado)."""
    def _celulas(linha):  # [(posicao, texto)], separando por 2+ espacos
        return [(m.start(), m.group()) for m in re.finditer(r"\S+(?: \S+)*", linha)]

    isentos = {str(c).strip().lstrip("0") for c in carrinhos_sem_nf} - {""}
    total_linhas = 0
    for pagina in PdfReader(str(caminho)).pages:
        linhas = (pagina.extract_text(extraction_mode="layout") or "").splitlines()
        cabecalho = next((l for l in linhas if "Nota Fiscal ERP" in l and "Controle Portaria" in l), None)
        if cabecalho is None:
            continue
        titulos = _celulas(cabecalho)
        nomes = [texto for _, texto in titulos]
        coluna_nf, coluna_carrinho = nomes.index("Nota Fiscal ERP"), nomes.index("Carrinho")
        for linha in linhas[linhas.index(cabecalho) + 1:]:
            if not linha or linha[0].isspace():
                continue
            total_linhas += 1
            texto_por_coluna: dict[int, str] = {}
            for posicao, texto in _celulas(linha):
                coluna = min(range(len(titulos)), key=lambda i, p=posicao: abs(titulos[i][0] - p))
                texto_por_coluna[coluna] = texto_por_coluna.get(coluna, "") + texto
            if coluna_nf in texto_por_coluna:
                continue
            if texto_por_coluna.get(coluna_carrinho, "").strip().lstrip("0") in isentos:
                continue  # tele-vendas: sem NF e normal
            return False
    return total_linhas > 0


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

    # Grava num arquivo temporario e so renomeia no fim: se o disco encher (ou
    # qualquer erro de escrita) no meio, NAO fica um IMPRIMIR.pdf de 0 KB (ou
    # pela metade) na pasta parecendo valido - o temporario e apagado.
    caminho_saida = Path(pasta_destino) / nome_saida
    caminho_temp = caminho_saida.with_name(caminho_saida.name + ".tmp")
    try:
        with open(caminho_temp, "wb") as arquivo_saida:
            escritor.write(arquivo_saida)
        caminho_temp.replace(caminho_saida)
    except BaseException:
        caminho_temp.unlink(missing_ok=True)
        raise

    return caminho_saida
