"""Automacao RPA do ERP FLEX (via pywinauto)."""
import time
from datetime import datetime
from pathlib import Path

# Application (abre o programa)
from pywinauto import Application

# send_keys (manda teclas pro Windows)
from pywinauto.keyboard import send_keys

import config

PASTA_CHECKPOINTS = Path(__file__).resolve().parents[2] / "checkpoints"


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


   
def capturar_checkpoint(app, nome: str) -> Path:
    """Salva um screenshot da janela atual do FLEX, pra conferir visualmente
    se os campos foram preenchidos certo antes de seguir pra proxima etapa.
    """
    PASTA_CHECKPOINTS.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    caminho = PASTA_CHECKPOINTS / f"{timestamp}_{nome}.png"
    app.top_window().capture_as_image().save(str(caminho))
    print(f"Checkpoint salvo em: {caminho}")
    return caminho


def confirmar_acao_critica(mensagem: str) -> None:
    """Pausa a automacao e espera Enter antes de uma acao sem volta facil.

    Usado antes do "Gravar" (e no MHA, antes do "Salvar" da portaria)
    enquanto estamos validando a automacao com carregamentos de verdade.
    Ctrl+C em vez de Enter aborta sem executar a acao.
    """
    input(f"[CONFIRMACAO] {mensagem} Pressione Enter para continuar (Ctrl+C para abortar)...")


def _finalizar_cabecalho_8030() -> None:
    """Campos finais do cabecalho no documento 8030: L Pgto e Portador"""
    print("Seleciona 1º opção de L Pgto")
    send_keys("{ENTER}")
    _esperar(1)
    send_keys("{ENTER}")
    _esperar(1)
    print("Seleciona 1º opção de Portador")
    send_keys("{ENTER}")
    _esperar(1)
    send_keys("{ENTER}")
    _esperar(1)


def _finalizar_cabecalho_8050() -> None:
    """Campo final do cabecalho no documento 8050: so a Observação"""
    print("Enter na Observação")
    send_keys("{ENTER}")
    _esperar(1)


def faturar(app, loja, carregamento) -> None:
    """Acessa o documento (8030 ou 8050) da loja e preenche o cabecalho"""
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
    print("Preenchendo Unidade 002")
    send_keys(config.UNIDADE_FATURAMENTO)
    _esperar(1)
    send_keys("{ENTER}")
    print(f"Digitando o carregamento: {carregamento}")
    send_keys(str(carregamento))
    send_keys("{ENTER}")
    _esperar(1)
    print("Pula Data Mvto")
    send_keys("{ENTER}")
    _esperar(1)
    print("Pula dt Emissão")
    send_keys("{ENTER}")
    _esperar(1)
    print("Pula Dt Saída")
    send_keys("{ENTER}")
    _esperar(1)
    print("Seleciona 1º opção de Espécie")
    send_keys("{ENTER}")
    _esperar(1)
    send_keys("{ENTER}")
    _esperar(1)

    # A partir daqui a sequencia de campos muda conforme o documento.
    if num_documento == "8030":
        _finalizar_cabecalho_8030()
    elif num_documento == "8050":
        _finalizar_cabecalho_8050()
    else:
        raise ValueError(f"Documento {num_documento} sem sequencia de teclas definida")

    capturar_checkpoint(app, f"cabecalho_{carregamento}")

    # TODO: a partir daqui ainda falta -
    #   1) marcar "Gerar = Sim" nos pedidos pendentes da grade
    #   2) confirmar_acao_critica(...) antes do Gravar (deixei pronta acima)
    #   3) clicar em "Gravar" e confirmar o dialogo "Sim"
    #   4) capturar o numero da NF gerada
