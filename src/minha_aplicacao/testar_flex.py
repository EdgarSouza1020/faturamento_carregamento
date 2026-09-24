"""Ferramenta de teste manual do automacao_flex.py, ate o ponto que ja
esta pronto (login + abrir tela do documento + preencher cabecalho +
marcar "Sim" na coluna Gerar de todas as linhas).

Para no checkpoint (screenshot) - ainda NAO clica em Gravar, entao e
seguro rodar sem risco de gerar nota fiscal errada.

Uso:
    python testar_flex.py <loja> <carregamento> [pedidos_esperados]

`pedidos_esperados` e opcional: se informado, o script avisa quando a tabela
do FLEX tiver quantidade de linhas diferente.

Ex: python testar_flex.py 403 550541
"""
import sys

import automacao_flex as flex


def main() -> None:
    if len(sys.argv) < 3:
        print("Uso: python testar_flex.py <loja> <carregamento> [pedidos_esperados]")
        return
    loja, carregamento = sys.argv[1], sys.argv[2]
    esperados = int(sys.argv[3]) if len(sys.argv) > 3 else None

    app = flex.abrir_flex()
    flex.fazer_login(app)
    flex.faturar(app, loja, carregamento, esperados)

    print()
    print("Terminou o que ja esta pronto (parou no checkpoint, sem Gravar).")
    print("Confere o screenshot na pasta checkpoints/ e a tela do FLEX.")


if __name__ == "__main__":
    main()
