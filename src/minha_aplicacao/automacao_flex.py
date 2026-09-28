"""Automacao RPA do ERP FLEX (via pywinauto)."""
import time
from datetime import datetime
from pathlib import Path

# Application (abre o programa)
from pywinauto import Application, Desktop

# send_keys (manda teclas pro Windows)
from pywinauto.keyboard import send_keys
import pywintypes
import win32api
import win32clipboard
import win32con
import win32gui
from PIL import ImageChops

import config

PASTA_CHECKPOINTS = Path(__file__).resolve().parents[2] / "checkpoints"

# Janela "Salvar como" que o FLEX abre para cada nota impressa em PDF.
TITULO_JANELA_SALVAR_PDF = r"Salvar Saída de Impressão como"
ESPERA_PRIMEIRA_NOTA_SEGUNDOS = 180
ESPERA_PROXIMA_NOTA_SEGUNDOS = 60


def _esperar(segundos: float) -> None:
    """Multiplica os segundos pelo fator espera"""
    time.sleep(segundos * config.FATOR_ESPERA)


def _forcar_foco_no_flex(app) -> None:
    """Traz a janela do Flex pra frente e garante que ela fica com o foco.

    O app.top_window().set_focus() do pywinauto (backend UIA) so chama o
    SetFocus() da UI Automation, que e fraco: nao "rouba" o foco de outro
    processo de verdade. Depois de um input() no terminal (ex: as
    confirmacoes antes do Gravar), quem esta em primeiro plano no Windows e
    o terminal, nao o Flex - e o SetFocus() da UIA sozinho nao resolve isso.

    Por isso usamos win32gui.SetForegroundWindow direto (mais forte), com um
    Alt de mentirinha antes: o Windows so deixa OUTRO processo roubar o
    foco em primeiro plano depois de uma tecla como essa (e uma restricao
    de seguranca do proprio Windows, nao um bug nosso).
    """
    hwnd = app.top_window().handle
    win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
    win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
    win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
    win32gui.SetForegroundWindow(hwnd)


def _esperar_com_contagem(segundos: float, motivo: str) -> None:
    """Como _esperar, mas mostra o tempo passando (1 linha atualizada a cada segundo)"""
    total = int(segundos * config.FATOR_ESPERA)
    for restante in range(total, 0, -1):
        print(f"\r{motivo}: faltam {restante}s ", end="", flush=True)
        time.sleep(1)
    print(f"\r{motivo}: concluido.{' ' * 20}")


def _aguardar_dialogo_do_flex(app, ignorar: set, timeout: float, motivo: str):
    """Espera ate aparecer uma janela do Flex diferente das listadas em
    `ignorar` (ex: a janela principal do documento) - sinal de que um
    dialogo novo apareceu (confirmacao, aviso etc), em vez de um tempo fixo.

    Usa isso no lugar de _esperar_com_contagem quando o tempo de
    processamento do Flex varia (ex: depende da quantidade de linhas do
    carregamento) - assim a automacao segue assim que o dialogo aparece,
    sem esperar o tempo maximo toda vez. `timeout` continua sendo o teto de
    seguranca, caso o dialogo esperado nunca apareca.

    Retorna o handle da janela nova (uso pra "ignorar" ela tambem na espera
    seguinte, ate ela realmente fechar).
    """
    limite = time.monotonic() + timeout * config.FATOR_ESPERA
    while time.monotonic() < limite:
        try:
            atual = app.top_window().handle
        except Exception:
            atual = None
        if atual is not None and atual not in ignorar:
            print()
            return atual
        restante = int(limite - time.monotonic())
        print(f"\r{motivo}: aguardando (max {restante}s) ", end="", flush=True)
        time.sleep(1)
    print()
    raise RuntimeError(f"{motivo}: nenhum dialogo novo apareceu em {timeout}s")


def abrir_flex():
    """Executa o .exe do FLEX"""
    print("Abrindo o Flex...")
    app = Application(backend="uia").start(config.CAMINHO_EXECUTAVEL_FLEX)
    _esperar_com_contagem(10, "Aguardando o Flex abrir")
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
    _esperar_com_contagem(5, "Aguardando a janela de e-mail")
    print("Aperta ESC pra fechar a janela de e-mail")
    send_keys("{ESC}")
    _esperar_com_contagem(30, "Esperando a msg de atualização de sistema")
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


def confirmar_acao_critica(app, mensagem: str) -> None:
    """Pausa a automacao e espera Enter antes de uma acao sem volta facil.

    Usado antes do "Gravar", enquanto estamos validando a automacao com
    carregamentos de verdade. Ctrl+C em vez de Enter aborta sem executar a acao.

    O send_keys do pywinauto manda as teclas pra janela que estiver com foco
    no Windows - ao apertar Enter aqui, o foco vai pro terminal. Por isso,
    depois da confirmacao, devolvemos o foco pra janela do FLEX antes de
    continuar (senao os proximos comandos "vazam" pro terminal).
    """
    input(f"[CONFIRMACAO] {mensagem} Pressione Enter para continuar (Ctrl+C para abortar)...")
    _forcar_foco_no_flex(app)
    _esperar(1)  # da tempo do Windows terminar a troca de foco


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


def faturar(app, loja, carregamento, quantidade_esperada=None, pasta_destino=None, gravar=True) -> list[Path]:
    """Acessa o documento (8030 ou 8050) da loja, preenche o cabecalho e
    garante "Sim" na coluna Gerar de todas as linhas da tabela de pedidos.

    `quantidade_esperada` (opcional) e a quantidade de pedidos do carregamento
    segundo o banco; so gera um aviso se a tabela do FLEX tiver outra.
    `pasta_destino` e onde os PDFs das notas sao salvos (um por nota).
    Retorna a lista de PDFs salvos.
    Com `gravar=False` para no checkpoint, sem Gravar nem imprimir (retorna []).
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
    if not gravar:
        return []

    confirmar_acao_critica(
        app,
        f"Carregamento {carregamento}: a tabela esta com todas as linhas em 'Sim'. "
        "Vai clicar em Gravar (gera a nota fiscal de verdade).",
    )
    _gravar_e_gerar_documentos(app)

    if pasta_destino is None:
        pasta_destino = Path(config.PASTA_COMPARTILHADA) / f"notas_{carregamento}"
    return _imprimir_documentos(carregamento, Path(pasta_destino), quantidade_esperada)


def _gravar_e_gerar_documentos(app) -> None:
    """Gravar -> confirma geracao -> fecha os avisos, ate voltar a tela inicial"""
    janela_documento = app.top_window().handle
    _esperar(5)
    print("Clica em Gravar")
    send_keys("%+g")

    dialogo_confirmacao = _aguardar_dialogo_do_flex(
        app, {janela_documento}, 300, "Esperando aparecer a confirmacao de geracao"
    )
    print("Confirma Geracao? (SIM)")
    send_keys("{ENTER}")

    _aguardar_dialogo_do_flex(
        app,
        {janela_documento, dialogo_confirmacao},
        300,
        "Esperando concluir a geracao dos documentos",
    )
    print("Aperta Enter no pop-up (Documentos Gerados!)")
    send_keys("{ENTER}")
    print("Confirma Impressao? (NAO)")
    send_keys("{RIGHT}")
    _esperar(1)
    send_keys("{ENTER}")
    _esperar_com_contagem(5, "Aguardando")
    print("ALT + S 2 vezes para fechar")
    send_keys("%s")
    _esperar(1)
    send_keys("%s")
    _esperar(1)


def _imprimir_documentos(carregamento, pasta_destino: Path, quantidade_esperada=None) -> list[Path]:
    """Na tela inicial: Ctrl+I (Impressao de Documento), imprime o carregamento
    e salva cada nota em PDF em `pasta_destino`."""
    _esperar_com_contagem(8, "Aguardando a tela inicial")
    print("Acessando CTRL+I (Impressao de Documento)")
    send_keys("^i")
    _esperar(2)
    print("Navega ate o campo carregamento")
    send_keys("{DOWN}")
    _esperar(1)
    send_keys("{DOWN}")
    _esperar(1)
    print(f"Preenche o carregamento: {carregamento}")
    send_keys(str(carregamento))
    _esperar_com_contagem(4, "Aguardando")
    send_keys("{ENTER}")
    _esperar(2)
    print("Enter pra confirmar todas as lojas")
    send_keys("{ENTER}")
    _esperar(2)
    print("Clica em NÃO no aviso pra reenviar e-mail")
    send_keys("{RIGHT}")
    _esperar(2)
    send_keys("{ENTER}")
    _esperar(2)
    print("Aperta Enter no aviso final")
    send_keys("{ENTER}")
    _esperar(2)
    return _salvar_notas_em_pdf(carregamento, pasta_destino, quantidade_esperada)


def _janela_salvar_pdf():
    """Retorna a janela "Salvar como" se estiver aberta, senao None"""
    janela = Desktop(backend="uia").window(title_re=TITULO_JANELA_SALVAR_PDF, visible_only=True)
    return janela if janela.exists() else None


def _aguardar_janela_salvar(timeout: float):
    """Espera a janela "Salvar como" aparecer (mostrando o tempo). None se nao veio"""
    limite = time.monotonic() + timeout * config.FATOR_ESPERA
    while time.monotonic() < limite:
        janela = _janela_salvar_pdf()
        if janela is not None:
            print()
            return janela
        print(f"\rEsperando a janela de salvar: faltam {int(limite - time.monotonic())}s ", end="", flush=True)
        time.sleep(1)
    print()
    return None


def _salvar_notas_em_pdf(carregamento, pasta_destino: Path, quantidade_esperada=None) -> list[Path]:
    """O FLEX so gera uma nota por vez: para cada nota abre a janela "Salvar
    como" sozinho. Salva uma a uma (nf_<carregamento>_<n>.pdf) e para quando
    nao aparece mais janela nova.
    """
    pasta_destino.mkdir(parents=True, exist_ok=True)
    salvos: list[Path] = []
    while True:
        espera = ESPERA_PROXIMA_NOTA_SEGUNDOS if salvos else ESPERA_PRIMEIRA_NOTA_SEGUNDOS
        janela = _aguardar_janela_salvar(espera)
        if janela is None:
            break
        numero = len(salvos) + 1
        caminho = pasta_destino / f"nf_{carregamento}_{numero:02d}.pdf"
        if caminho.exists():
            caminho.unlink()  # reexecucao: evita o aviso "substituir arquivo?"
        print(f"Salvando nota {numero}: {caminho}")
        # cola o caminho completo (evita problemas de send_keys com caracteres especiais)
        _definir_area_transferencia(str(caminho))
        janela.set_focus()
        send_keys("^v")
        _esperar(1)
        send_keys("{ENTER}")
        limite = time.monotonic() + 60
        while time.monotonic() < limite and not caminho.exists():
            time.sleep(1)
        if not caminho.exists():
            raise RuntimeError(f"Nota {numero} do carregamento {carregamento} nao foi salva em {caminho}")
        salvos.append(caminho)
        _esperar(2)  # deixa a janela fechar antes de procurar a proxima

    if not salvos:
        raise RuntimeError(f"Nenhuma janela de salvar PDF apareceu para o carregamento {carregamento}")
    print(f"{len(salvos)} nota(s) salva(s) em {pasta_destino}")
    if quantidade_esperada is not None and len(salvos) != quantidade_esperada:
        print(f"[AVISO] Esperava {quantidade_esperada} nota(s) e salvou {len(salvos)} - conferir")
    return salvos
