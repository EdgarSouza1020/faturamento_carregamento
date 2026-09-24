"""Automacao RPA do ERP FLEX (via pywinauto)."""
import time
from datetime import datetime
from pathlib import Path

# Application (abre o programa)
from pywinauto import Application

# send_keys (manda teclas pro Windows)
from pywinauto.keyboard import send_keys
import pywintypes
import win32clipboard
import win32con
from PIL import ImageChops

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
    imagem = app.top_window().capture_as_image()
    if imagem is None:
        raise RuntimeError("Nao foi possivel capturar a tela (Pillow instalado?)")
    imagem.save(str(caminho))
    print(f"Checkpoint salvo em: {caminho}")
    return caminho


def confirmar_acao_critica(mensagem: str) -> None:
    """Pausa a automacao e espera Enter antes de uma acao sem volta facil.

    Usado antes do "Gravar" (e no MHA, antes do "Salvar" da portaria)
    enquanto estamos validando a automacao com carregamentos de verdade.
    Ctrl+C em vez de Enter aborta sem executar a acao.
    """
    input(f"[CONFIRMACAO] {mensagem} Pressione Enter para continuar (Ctrl+C para abortar)...")


_SENTINELA_AREA_TRANSFERENCIA = "##sem_resposta##"


def _definir_area_transferencia(texto: str) -> None:
    """Coloca `texto` na area de transferencia (tenta de novo se estiver ocupada)"""
    for _ in range(20):
        try:
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, texto)
            finally:
                win32clipboard.CloseClipboard()
            return
        except pywintypes.error:
            time.sleep(0.1)
    raise RuntimeError("Nao foi possivel acessar a area de transferencia")


def _ler_area_transferencia() -> str:
    """Le o texto da area de transferencia ("" se estiver vazia)"""
    for _ in range(20):
        try:
            win32clipboard.OpenClipboard()
            try:
                if not win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                    return ""
                return win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
            finally:
                win32clipboard.CloseClipboard()
        except pywintypes.error:
            time.sleep(0.1)
    raise RuntimeError("Nao foi possivel acessar a area de transferencia")


def _valor_da_celula_gerar() -> str:
    """Le a celula atual da coluna Gerar copiando com Ctrl+C.

    Devolve "Sim" ou "" (celula vazia: o FLEX limpa a area de transferencia).
    Antes de copiar, deixa um texto-sentinela na area de transferencia: se ele
    continuar la, o Ctrl+C nao chegou na tabela (foco em outro lugar) e a
    automacao para, em vez de apertar Enter no campo errado.
    """
    _definir_area_transferencia(_SENTINELA_AREA_TRANSFERENCIA)
    send_keys("^c")
    _esperar(0.3)
    valor = _ler_area_transferencia().strip()
    if valor == _SENTINELA_AREA_TRANSFERENCIA:
        raise RuntimeError("O Ctrl+C nao chegou na tabela (foco fora da coluna Gerar?)")
    if valor == "":
        return ""
    if valor.lower() == "sim":
        return "Sim"
    raise RuntimeError(f"Valor inesperado na coluna Gerar: {valor!r}")


LIMITE_DE_LINHAS = 100


def _foto_da_tela(app):
    imagem = app.top_window().capture_as_image()
    if imagem is None:
        raise RuntimeError("Nao foi possivel capturar a tela (Pillow instalado?)")
    return imagem.convert("RGB")


def _fotos_iguais(a, b) -> bool:
    return ImageChops.difference(a, b).getbbox() is None


def _mover_cursor(app, tecla: str) -> bool:
    """Aperta `tecla` ({DOWN} ou {UP}) e devolve True se o cursor andou.

    A linha selecionada da tabela e destacada, entao se o cursor andou a
    janela muda; na ultima (ou primeira) linha nada acontece e a foto fica
    igual. Se a tela nao mudou de primeira, espera um pouco e confere de novo
    (evita tomar um redesenho lento por "fim da tabela").
    """
    antes = _foto_da_tela(app)
    send_keys(tecla)
    _esperar(0.4)
    depois = _foto_da_tela(app)
    if _fotos_iguais(antes, depois):
        _esperar(0.8)
        depois = _foto_da_tela(app)
    return not _fotos_iguais(antes, depois)


def _garantir_sim_na_linha_atual(numero: int) -> None:
    if _valor_da_celula_gerar() == "Sim":
        print(f"Linha {numero}: ja esta Sim")
        return
    print(f"Linha {numero}: vazia, marcando")
    send_keys("{ENTER}")
    _esperar(0.5)
    if _valor_da_celula_gerar() != "Sim":
        raise RuntimeError(f"Linha {numero}: nao ficou 'Sim' depois do Enter")


def marcar_todas_as_linhas(app, quantidade_esperada=None) -> int:
    """Garante "Sim" na coluna Gerar de TODAS as linhas da tabela.

    Pressupoe o cursor na 1ª linha, coluna Gerar (onde o cabecalho termina).
    Desce linha por linha ate o cursor parar de andar (fim da tabela). Linha
    ja "Sim" fica como esta (Enter numa celula "Sim" limpa o campo); linha
    vazia recebe Enter e e conferida de novo. No fim relê tudo de baixo pra
    cima e levanta erro se alguma linha nao estiver "Sim".

    `quantidade_esperada` (opcional, ex: pedidos do carregamento no banco) so
    serve pra avisar se a tabela do FLEX tiver quantidade diferente.
    Devolve quantas linhas a tabela tem.
    """
    print("Percorrendo a coluna Gerar...")
    total = 1
    while True:
        _garantir_sim_na_linha_atual(total)
        if not _mover_cursor(app, "{DOWN}"):
            break
        total += 1
        if total > LIMITE_DE_LINHAS:
            raise RuntimeError(f"Mais de {LIMITE_DE_LINHAS} linhas na tabela - algo esta errado")

    print(f"A tabela tem {total} linha(s).")
    if quantidade_esperada is not None and total != quantidade_esperada:
        print(
            f"ATENCAO: o banco tem {quantidade_esperada} pedido(s) neste carregamento "
            f"e a tabela do FLEX tem {total}."
        )

    print("Releitura final, de baixo pra cima...")
    for numero in range(total, 0, -1):
        if _valor_da_celula_gerar() != "Sim":
            raise RuntimeError(f"Linha {numero}: nao esta 'Sim' na releitura final")
        if numero > 1 and not _mover_cursor(app, "{UP}"):
            raise RuntimeError(f"O cursor nao subiu da linha {numero} na releitura final")
    print("Todas as linhas estao com Sim")
    return total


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
    print("Enter na Observação (leva o cursor para a tabela)")
    send_keys("{ENTER}")
    _esperar(1)


def _finalizar_cabecalho_8050() -> None:
    """Campo final do cabecalho no documento 8050: so a Observação"""
    print("Enter na Observação")
    send_keys("{ENTER}")
    _esperar(1)


def faturar(app, loja, carregamento, quantidade_esperada=None) -> None:
    """Acessa o documento (8030 ou 8050) da loja, preenche o cabecalho e
    garante "Sim" na coluna Gerar de todas as linhas da tabela de pedidos.

    `quantidade_esperada` (opcional) e a quantidade de pedidos do carregamento
    segundo o banco; so gera um aviso se a tabela do FLEX tiver outra.
    """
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

    marcar_todas_as_linhas(app, quantidade_esperada)

    capturar_checkpoint(app, f"cabecalho_{carregamento}")

    # TODO: a partir daqui ainda falta -
    #   1) confirmar_acao_critica(...) antes do Gravar (deixei pronta acima)
    #   2) clicar em "Gravar" e confirmar o dialogo "Sim"
    #   3) capturar o numero da NF gerada
