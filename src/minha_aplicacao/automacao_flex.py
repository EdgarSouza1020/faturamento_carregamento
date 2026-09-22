"""Automacao RPA do ERP FLEX (via pywinauto)."""
import time

# Application (abre o programa)
from pywinauto import Application

# send_keys (manda teclas pro Windows)
from pywinauto.keyboard import send_keys

import config


def _esperar(segundos: float) -> None:
    """Multiplica os segundos pelo fator espera"""
    time.sleep(segundos * config.FATOR_ESPERA)


def abrir_flex():
    """Executa o .exe do FLEX"""
    print("Abrindo o Flex...")
    app = Application(backend="uia").start(config.CAMINHO_EXECUTAVEL_FLEX)
    _esperar(10)
    return app


def fazer_login(app):
    """Faz o Login no FLEX"""
    print("Fazendo Login...")

    # Aguardando a janela "Usuário e Senha de Acesso aparecer na tela"
    janela_login = app.window(title="Usuário e Senha De Acesso")
    janela_login.wait("visible", timeout=20)
    janela_login.set_focus()


    send_keys(config.LOGIN_FLEX)
    print("Digitando o usuario...")
    _esperar(2)
    send_keys("{ENTER}")
    _esperar(2)
    print("Digitando a senha...")
    send_keys(config.SENHA_FLEX)
    _esperar(2)
    send_keys("{ENTER}")
    print("Aguarda 5s até aparecer a janela de e-mail")
    _esperar(5)
    print("Aperta ESC pra fechar a janela de e-mail")
    send_keys("{ESC}")
    print("Espera 30seg pra ver se aparece a msg de atualização de sistema")
    _esperar(30)
    print("Aperta ESC pra fechar a janela de atualização")
    send_keys("{ESC}")

    # Aguardando a janela que contém "Rp One" no título e "TFHome" como classe aparecer
    print("Aguardando a janela principal do RP One aparecer...")
    janela_principal = app.window(title_re="RP One.*", class_name="TFHome")
    janela_principal.wait("visible", timeout=90)
    print("Login do flex Concluído!")
    print("Aperta ESC de precaução")
    send_keys("{ESC}")
    send_keys("{ESC}")
    send_keys("{ESC}")


   
def faturar(loja, carregamento) -> None:
    """Acessa o documento (8030 ou 8050) da loja e preenche o carregamento"""
    num_documento = config.documento_por_loja(loja)
    print("Abre tela de documento")
    _esperar(4)

    print(f"Acessando documento: {num_documento}")
    # Chapeuzinho é o CTRL
    send_keys("^d")
    _esperar(2)
    send_keys(num_documento)
    _esperar(2)
    send_keys("{ENTER}")
    send_keys("{ENTER}")
    _esperar(2)
    send_keys("002")
    _esperar(1)
    send_keys("{ENTER}")
    print(f"Digitando o carregamento: {carregamento}")
    send_keys(str(carregamento))
    send_keys("{ENTER}")
