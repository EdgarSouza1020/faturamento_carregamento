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


_RE_AGENTE = re.compile(r"^\s*Agente\s+(\d+)\s*-\s*(.+?)\s*$")
_RE_CABECALHO_VALE = re.compile(r"N[úu]mero\s+C[óo]digo\s+Produto")
_RE_NUMERO_VALE = re.compile(r"\d{1,3}(?:\.\d{3})*,\d+|\d+,\d+")


def _quantidade_do_vale(texto: str) -> float:
    return float(texto.replace(".", "").replace(",", "."))


def ler_vale_pallet(caminho) -> list[dict]:
    """Le o vale_pallet.pdf do MHA e devolve, por AGENTE (loja), os itens com
    valor na coluna "Quantidade" - cada um e uma PENDENCIA de pallet/vasilhame
    (a coluna "Quantidade Devolvida" nao conta).

    Retorno: [{"loja": "019", "agente": "GTOP DISTRIBUICAO LTDA",
               "itens": [{"codigo": "1142399", "descricao": "...", "quantidade": 12.0}]}]
    Todo agente lido aparece na lista, com `itens` vazio se nao tiver pendencia.
    Cada pagina do PDF e de um agente (um romaneio com 2 lojas = 2 paginas).

    Usa o texto em modo "layout" (colunas alinhadas com espacos) e atribui cada
    numero a coluna pela POSICAO - o texto cru do PDF sai fora de ordem
    (quantidade antes da descricao, codigo colado no fim da descricao).

    Levanta ValueError se nao achar a tabela de itens (layout mudou): melhor
    parar do que dar a conferencia por feita sem ter lido nada."""
    por_loja: dict[str, dict] = {}
    agente_atual = None
    linhas_de_item_lidas = 0

    for pagina in PdfReader(str(caminho)).pages:
        linhas = (pagina.extract_text(extraction_mode="layout") or "").splitlines()
        for linha in linhas:
            achou = _RE_AGENTE.match(linha)
            if achou:
                agente_atual = (achou.group(1).zfill(3), achou.group(2))
                break
        cabecalho = next((l for l in linhas if _RE_CABECALHO_VALE.search(l)), None)
        if cabecalho is None or agente_atual is None:
            continue

        # Colunas pela posicao dos titulos: "Codigo", 1a "Quantidade" e a coluna
        # "Quantidade Devolvida" (2a "Quantidade" na linha do titulo, ou - quando o
        # titulo quebra em 2 linhas - a palavra "Quantidade" na linha de cima).
        indice = linhas.index(cabecalho)
        col_codigo = re.search(r"C[óo]digo", cabecalho).start()
        quantidades = [m.start() for m in re.finditer("Quantidade", cabecalho)]
        if not quantidades:
            continue
        inicio_quantidade = quantidades[0] - 12
        inicio_devolvida = float("inf")
        if len(quantidades) > 1:
            inicio_devolvida = quantidades[1] - 2
        elif indice > 0 and "Quantidade" in linhas[indice - 1]:
            inicio_devolvida = linhas[indice - 1].index("Quantidade") - 2
        elif "Devolvida" in cabecalho:
            inicio_devolvida = cabecalho.index("Devolvida") - 6

        loja, nome_agente = agente_atual
        registro = por_loja.setdefault(loja, {"loja": loja, "agente": nome_agente, "itens": []})
        for linha in linhas[indice + 1:]:
            if linha.strip().startswith("Senhores motoristas"):
                break
            codigo = re.match(r"(\d{5,8})(?=\s)", linha[col_codigo:col_codigo + 12])
            if not codigo:
                continue
            linhas_de_item_lidas += 1
            numeros = [
                (m.group(), m.start() + inicio_quantidade)
                for m in _RE_NUMERO_VALE.finditer(linha[inicio_quantidade:])
            ]
            pendentes = [valor for valor, pos in numeros if pos < inicio_devolvida]
            if pendentes:
                descricao = " ".join(linha[col_codigo + len(codigo.group(1)):inicio_quantidade].split())
                registro["itens"].append({
                    "codigo": codigo.group(1),
                    "descricao": descricao,
                    "quantidade": _quantidade_do_vale(pendentes[0]),
                })

    if linhas_de_item_lidas == 0:
        raise ValueError(f"Nao achei a tabela de itens no vale pallet {caminho} (layout do PDF mudou?)")
    return list(por_loja.values())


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
