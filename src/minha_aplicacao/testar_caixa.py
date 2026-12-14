"""Ferramenta de teste manual da etapa CAIXA (caixa.py + pdf_utils.ler_vale_pallet).

Dois modos:

1) So LER o vale pallet (nao abre o FLEX, roda em qualquer maquina):
       python testar_caixa.py <vale_pallet.pdf>
   Mostra, por loja, os itens com valor na coluna "Quantidade" (as pendencias que a
   CAIXA vai lancar). Use pra conferir a leitura de PDFs reais antes de ligar a etapa.

2) EXECUTAR no FLEX (na maquina do FLEX), UMA loja do PDF:
       python testar_caixa.py <vale_pallet.pdf> --executar <loja> <romaneio> [--pasta <pasta>]
   Abre o FLEX, faz login e lanca a CAIXA daquela loja na tela 6372. SEMPRE pede
   Enter antes de gravar o documento (Ctrl+C aborta sem gravar). O PDF da CAIXA
   (caixa_<loja>.pdf) e salvo em --pasta (padrao: a mesma pasta do vale pallet).
   Na 1a vez depois do login o 1o produto demora ~2 min - e esperado.

O FLEX fica aberto no fim, pra voce conferir a tela e se o fechamento
(config.CAIXA_TECLAS_SAIR) deixou ela limpa.

Ex:  python testar_caixa.py ..\\..\\data\\saida\\REA7A18_179823\\vale_pallet.pdf
     python testar_caixa.py C:\\...\\vale_pallet.pdf --executar 019 183654
"""
import sys
from pathlib import Path

import orquestrador
import pdf_utils


def _mostrar(lojas) -> None:
    for loja in lojas:
        print(f"\nLoja {loja['loja']} - {loja['agente']}")
        if not loja["itens"]:
            print("  (sem pendencias - nada a lancar)")
        for numero, item in enumerate(loja["itens"], start=1):
            print(f"  {numero}. codigo {item['codigo']}  quantidade {item['quantidade']:g}  - {item['descricao']}")
    pendencias = [loja for loja in lojas if loja["itens"]]
    print(f"\nResumo: {orquestrador.descrever_pendencias_caixa(pendencias) or 'nenhuma pendencia'}")


def main() -> None:
    argumentos = sys.argv[1:]
    if not argumentos:
        print(__doc__)
        return
    vale = Path(argumentos[0])
    lojas = pdf_utils.ler_vale_pallet(vale)
    _mostrar(lojas)

    if "--executar" not in argumentos:
        return
    posicao = argumentos.index("--executar")
    if len(argumentos) < posicao + 3:
        print("\nUso: python testar_caixa.py <vale_pallet.pdf> --executar <loja> <romaneio> [--pasta <pasta>]")
        return
    loja_pedida = argumentos[posicao + 1].strip().zfill(3)
    romaneio = argumentos[posicao + 2]
    pasta = Path(argumentos[argumentos.index("--pasta") + 1]) if "--pasta" in argumentos else vale.parent

    alvo = next((loja for loja in lojas if loja["loja"] == loja_pedida), None)
    if alvo is None or not alvo["itens"]:
        print(f"\nA loja {loja_pedida} nao tem pendencias nesse vale pallet - nada a executar.")
        return

    # Import aqui (e nao la em cima): so existe no Windows, e o modo 1 roda em qualquer lugar.
    import automacao_flex as flex
    import caixa
    import config

    config.CONFIRMAR_ANTES_DE_GRAVAR = True  # no teste, SEMPRE confirma antes de gravar
    app = flex.abrir_flex()
    flex.fazer_login(app)
    pdf = caixa.lancar_caixa(app, loja_pedida, alvo["itens"], romaneio, pasta)
    print(f"\nTerminou. PDF da CAIXA salvo em: {pdf}")
    print("(O FLEX continua aberto de proposito: confira a tela e se ela ficou limpa.)")


if __name__ == "__main__":
    main()
