"""Ferramenta de teste manual - so a parte de impressao (Ctrl+I) e salvar
as notas em PDF, sem passar pelo cabecalho nem pelo Gravar.

Util pra testar/ajustar so essa etapa, num carregamento que ja foi faturado
antes (a nota fiscal ja existe no Flex - "Impressao de Documento" so
reimprime o que ja foi gerado).

Uso:
    python testar_impressao.py <carregamento> [pedidos_esperados]

Ex: python testar_impressao.py 550541
"""
import sys
from pathlib import Path

import automacao_flex as flex
import db


def main() -> None:
    if len(sys.argv) < 2:
        print("Uso: python testar_impressao.py <carregamento> [pedidos_esperados]")
        return
    carregamento = sys.argv[1]
    esperados = int(sys.argv[2]) if len(sys.argv) > 2 else None

    # As notas vao pra mesma pasta do romaneio e do vale pallet (placa_romaneio)
    pasta = db.buscar_pasta_destino_do_carregamento(carregamento)
    if pasta is None:
        print(f"[AVISO] Nao achei a pasta do carregamento {carregamento} no banco - usando a pasta padrao.")
        pasta = Path(flex.config.PASTA_COMPARTILHADA) / f"notas_{carregamento}"
    print(f"Notas serao salvas em: {pasta}")

    app = flex.abrir_flex()
    flex.fazer_login(app)

    input(
        "Confere se o Flex esta na tela inicial (a mesma de depois do login). "
        "Pressione Enter para continuar (Ctrl+C para abortar)..."
    )
    flex._forcar_foco_no_flex(app)
    flex._esperar(1)

    arquivos = flex._imprimir_documentos(carregamento, Path(pasta), esperados)

    print()
    print(f"Terminou. {len(arquivos)} PDF(s) salvo(s):")
    for arquivo in arquivos:
        print(f"  {arquivo}")


if __name__ == "__main__":
    main()
