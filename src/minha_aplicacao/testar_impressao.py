"""Ferramenta de teste manual - so a parte de impressao (Ctrl+I) e salvar
as notas em PDF, sem passar pelo cabecalho nem pelo Gravar.

Util pra testar/ajustar so essa etapa, num carregamento que ja foi faturado
antes (a nota fiscal ja existe no Flex - "Impressao de Documento" so
reimprime o que ja foi gerado).

Uso:
    python testar_impressao.py <carregamento> [pedidos_esperados] [--descobrir]

--descobrir: para assim que a janela de salvar aparecer e so salva a arvore
de controles dela em checkpoints/controles_janela_salvar.txt - NAO escreve
nem clica em nada. Uso pra descobrir os campos certos (nome do arquivo,
pasta) sem risco de sobrescrever um arquivo por engano. Depois, feche a
janela manualmente (Cancelar, NAO Salvar).

Ex: python testar_impressao.py 550541
Ex: python testar_impressao.py 550541 --descobrir
"""
import sys
from pathlib import Path

import automacao_flex as flex
import db


def main() -> None:
    descobrir = "--descobrir" in sys.argv
    argumentos = [a for a in sys.argv[1:] if a != "--descobrir"]
    if len(argumentos) < 1:
        print("Uso: python testar_impressao.py <carregamento> [pedidos_esperados] [--descobrir]")
        return
    carregamento = argumentos[0]
    esperados = int(argumentos[1]) if len(argumentos) > 1 else None

    # As notas vao pra mesma pasta do romaneio e do vale pallet (placa_romaneio).
    # O banco guarda so a parte RELATIVA (ver nota em orquestrador.py) - cada
    # maquina monta o caminho completo com a sua propria PASTA_TRABALHO.
    subcaminho = db.buscar_pasta_destino_do_carregamento(carregamento)
    if subcaminho is None:
        print(f"[AVISO] Nao achei a pasta do carregamento {carregamento} no banco - usando a pasta padrao.")
        pasta = Path(flex.config.PASTA_COMPARTILHADA) / f"notas_{carregamento}"
    else:
        pasta = Path(flex.config.PASTA_TRABALHO) / subcaminho
    print(f"Notas serao salvas em: {pasta}")

    app = flex.abrir_flex()
    flex.fazer_login(app)

    input(
        "Confere se o Flex esta na tela inicial (a mesma de depois do login). "
        "Pressione Enter para continuar (Ctrl+C para abortar)..."
    )
    flex._forcar_foco_no_flex(app)
    flex._esperar(1)

    arquivos = flex._imprimir_documentos(app, carregamento, Path(pasta), esperados, modo_descoberta=descobrir)

    if descobrir:
        return

    print()
    print(f"Terminou. {len(arquivos)} PDF(s) salvo(s):")
    for arquivo in arquivos:
        print(f"  {arquivo}")


if __name__ == "__main__":
    main()
