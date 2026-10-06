"""Ferramenta de teste manual do automacao_flex.py, ate o ponto que ja
esta pronto (login + abrir tela do documento + preencher cabecalho +
marcar "Sim" na coluna Gerar de todas as linhas).

Roda o fluxo completo. Antes do Gravar (gera NF de verdade) pede confirmacao
(Ctrl+C aborta). Use --sem-gravar para parar no checkpoint, sem risco.

Uso:
    python testar_flex.py <loja> <carregamento> [pedidos_esperados] [--sem-gravar]

`pedidos_esperados` e opcional: se informado, o script avisa quando a tabela
do FLEX tiver quantidade de linhas diferente.

Ex: python testar_flex.py 403 550541
"""
import sys
from pathlib import Path

import automacao_flex as flex
import config
import db


def main() -> None:
    argumentos = [a for a in sys.argv[1:] if a != "--sem-gravar"]
    gravar = "--sem-gravar" not in sys.argv
    if len(argumentos) < 2:
        print("Uso: python testar_flex.py <loja> <carregamento> [pedidos_esperados] [--sem-gravar]")
        return
    loja, carregamento = argumentos[0], argumentos[1]
    esperados = int(argumentos[2]) if len(argumentos) > 2 else None

    # As notas vao pra mesma pasta do romaneio e do vale pallet (placa_romaneio).
    # O banco guarda so a parte RELATIVA (ver nota em orquestrador.py) - cada
    # maquina monta o caminho completo com a sua propria PASTA_TRABALHO.
    subcaminho = db.buscar_pasta_destino_do_carregamento(carregamento)
    if subcaminho is None:
        print(f"[AVISO] Nao achei a pasta do carregamento {carregamento} no banco - usando a pasta padrao.")
        pasta = None
    else:
        pasta = Path(config.PASTA_TRABALHO) / subcaminho
        print(f"Notas serao salvas em: {pasta}")

    app = flex.abrir_flex()
    flex.fazer_login(app)
    arquivos = flex.faturar(app, loja, carregamento, esperados, pasta_destino=pasta, gravar=gravar)

    print()
    if gravar:
        print(f"Terminou. {len(arquivos)} PDF(s) salvo(s):")
        for arquivo in arquivos:
            print(f"  {arquivo}")
        flex.fechar_flex(app)
    else:
        # --sem-gravar: nao fecha - o objetivo e vc conferir a tela/checkpoint
        print("Parou no checkpoint, sem Gravar. Confere o screenshot em checkpoints/.")
        print("(Flex continua aberto de proposito, pra vc conferir a tela.)")


if __name__ == "__main__":
    main()
