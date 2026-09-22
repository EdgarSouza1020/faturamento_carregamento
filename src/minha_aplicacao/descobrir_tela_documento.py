"""Ferramenta de apoio (nao faz parte da automacao em si).

Abre a tela de lancamento de um documento do FLEX (ex: 8030) e salva num
arquivo texto a arvore de controles (campos, botoes, grade) - pra sabermos
os identificadores certos sem precisar adivinhar, igual foi feito com a
tela de login (ver TITULO_TELA_LOGIN em config.py).

Como usar, na VNC, com o FLEX ainda FECHADO:
    python descobrir_tela_documento.py 8030

Ao final, manda o conteudo do arquivo "controles_doc_8030.txt" que ele gera
nesta mesma pasta.
"""
import sys
from pathlib import Path

from pywinauto.keyboard import send_keys

import automacao_flex as flex

numero_documento = sys.argv[1] if len(sys.argv) > 1 else "8030"

app = flex.abrir_flex()
flex.fazer_login(app)  # ja trata o aviso de e-mail/atualizacao internamente

print(f"Abrindo a tela do documento {numero_documento}...")
send_keys("^d")
flex._esperar(2)
send_keys(numero_documento)
flex._esperar(2)
send_keys("{ENTER}")
send_keys("{ENTER}")
flex._esperar(4)

saida = Path(__file__).parent / f"controles_doc_{numero_documento}.txt"
janela = app.top_window()
try:
    # Versoes mais novas do pywinauto salvam direto num arquivo.
    janela.print_control_identifiers(filename=str(saida))
except TypeError:
    # Versoes mais antigas nao tem esse parametro: redireciona a saida.
    import contextlib

    with open(saida, "w", encoding="utf-8") as arquivo:
        with contextlib.redirect_stdout(arquivo):
            janela.print_control_identifiers()

print(f"Pronto! Arquivo salvo em: {saida}")
print("Manda o conteudo desse arquivo de volta.")
input("Pressione Enter para fechar essa janela do script (o FLEX continua aberto)...")
