"""Ferramenta de teste manual do automacao_flex.py, ate o ponto que ja
esta pronto (login + abrir tela do documento + preencher cabecalho).

Para no checkpoint (screenshot) - ainda NAO clica em Gravar, entao e
seguro rodar sem risco de gerar nota fiscal errada.

Uso:
    python testar_flex.py <loja> <carregamento>

Ex: python testar_flex.py 011 5499534
"""
import sys

import automacao_flex as flex


def main() -> None:
    if len(sys.argv) < 3:
        print("Uso: python testar_flex.py <loja> <carregamento>")
        return
    loja, carregamento = sys.argv[1], sys.argv[2]

    app = flex.abrir_flex()
    flex.fazer_login(app)
    flex.faturar(app, loja, carregamento)

    print()
    print("Terminou o que ja esta pronto (parou no checkpoint, sem Gravar).")
    print("Confere o screenshot na pasta checkpoints/ e a tela do FLEX na VNC/maquina local.")


if __name__ == "__main__":
    main()
