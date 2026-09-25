"""Ferramenta de apoio (nao faz parte da automacao em si).

Roda o faturar() ate o cabecalho ficar preenchido e a grade de pedidos
aparecer, e salva num arquivo texto a arvore de controles da janela - pra
descobrir se o pywinauto consegue ler as celulas da grade (coluna "Gerar").

Uso:
    python descobrir_grade.py <loja> <carregamento>

Ex: python descobrir_grade.py 011 5499534

Gera: checkpoints/controles_grade_<carregamento>.txt
"""
import contextlib
import sys

import automacao_flex as flex


def main() -> None:
    if len(sys.argv) < 3:
        print("Uso: python descobrir_grade.py <loja> <carregamento>")
        return
    loja, carregamento = sys.argv[1], sys.argv[2]

    app = flex.abrir_flex()
    flex.fazer_login(app)
    flex.faturar(app, loja, carregamento, gravar=False)

    flex.PASTA_CHECKPOINTS.mkdir(exist_ok=True)
    saida = flex.PASTA_CHECKPOINTS / f"controles_grade_{carregamento}.txt"
    janela = app.top_window()
    try:
        janela.print_control_identifiers(filename=str(saida))
    except TypeError:
        with open(saida, "w", encoding="utf-8") as arquivo:
            with contextlib.redirect_stdout(arquivo):
                janela.print_control_identifiers()

    print(f"Pronto! Arquivo salvo em: {saida}")


if __name__ == "__main__":
    main()
