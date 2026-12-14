"""Automacao RPA do ERP FLEX (via pywinauto)."""
import re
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
import win32event
import win32gui
import winerror
from PIL import ImageChops

import config

PASTA_CHECKPOINTS = Path(__file__).resolve().parent / "checkpoints"

# Janela "Salvar como" que o FLEX abre para cada nota impressa em PDF.
TITULO_JANELA_SALVAR_PDF = r"Salvar Saída de Impressão como"
ESPERA_PRIMEIRA_NOTA_SEGUNDOS = 30  # se a 1a janela nao aparecer em 30s, a impressao falhou (ver orquestrador)
ESPERA_PROXIMA_NOTA_SEGUNDOS = 45


def _esperar(segundos: float) -> None:
    """Multiplica os segundos pelo fator espera"""
    time.sleep(segundos * config.FATOR_ESPERA)


# Nome global (visivel entre sessoes/processos) da trava de teclado/mouse -
# QUALQUER automacao dessa maquina que tambem simula teclado (send_keys,
# pyautogui etc) deveria usar esse MESMO nome antes de mexer na tela, senao
# a trava so protege esta automacao contra ela mesma.
NOME_TRAVA_DESKTOP = r"Global\AutomacaoDesktop_TecladoMouse"
TIMEOUT_TRAVA_DESKTOP_SEGUNDOS = 1800  # 30min - teto de seguranca


class TravaAutomacaoDesktop:
    """Trava (mutex do Windows) pra garantir que so 1 automacao por vez
    mexe no teclado/mouse dessa maquina.

    O send_keys manda tecla pra janela que estiver em foco no Windows - se
    2 automacoes (esta e qualquer outra rodando na mesma sessao) mexerem no
    teclado ao mesmo tempo, uma pode "roubar" o foco da outra no meio de
    uma sequencia e atropelar o que a outra estava fazendo. Essa trava
    serializa isso: quem pegar primeiro, segura ate terminar; a outra
    espera (em vez de atropelar).

    E um mutex do Windows (nao um arquivo) - se o processo cair/travar sem
    soltar a trava, o Windows libera ela sozinho, entao nao fica "presa"
    pra sempre precisando limpeza manual.

    Uso:
        with TravaAutomacaoDesktop():
            send_keys(...)
    """

    def __init__(self, timeout_segundos: float = TIMEOUT_TRAVA_DESKTOP_SEGUNDOS):
        self._timeout_segundos = timeout_segundos
        self._handle = None

    def __enter__(self):
        self._handle = win32event.CreateMutex(None, False, NOME_TRAVA_DESKTOP)
        ja_estava_travado = win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS
        if ja_estava_travado:
            print(
                f"[trava] Outra automacao esta usando o teclado/mouse - "
                f"esperando liberar (max {self._timeout_segundos}s)..."
            )
        resultado = win32event.WaitForSingleObject(self._handle, int(self._timeout_segundos * 1000))
        if resultado != win32event.WAIT_OBJECT_0:
            win32api.CloseHandle(self._handle)
            self._handle = None
            raise TimeoutError(
                f"Nao consegui a trava do teclado/mouse em {self._timeout_segundos}s - "
                "outra automacao deve estar travada ou meio travada nessa maquina"
            )
        if ja_estava_travado:
            print("[trava] Liberado, continuando.")
        return self

    def __exit__(self, *_exc_info):
        if self._handle is not None:
            win32event.ReleaseMutex(self._handle)
            win32api.CloseHandle(self._handle)
            self._handle = None


def _forcar_foco(janela) -> None:
    """Traz `janela` (qualquer janela/dialogo do pywinauto) pra frente e
    garante que ela fica com o foco de verdade.

    O .set_focus() do pywinauto (backend UIA) so chama o SetFocus() da UI
    Automation, que e fraco: nao "rouba" o foco de outro processo de
    verdade (ex: depois de um input() no terminal, quem esta em primeiro
    plano no Windows e o terminal, nao o Flex).

    Por isso usamos win32gui.SetForegroundWindow direto (mais forte), com um
    Alt de mentirinha antes: o Windows so deixa OUTRO processo roubar o
    foco em primeiro plano depois de uma tecla como essa (e uma restricao
    de seguranca do proprio Windows, nao um bug nosso).
    """
    hwnd = janela.handle
    win32api.keybd_event(win32con.VK_MENU, 0, 0, 0)
    win32api.keybd_event(win32con.VK_MENU, 0, win32con.KEYEVENTF_KEYUP, 0)
    win32gui.ShowWindow(hwnd, win32con.SW_SHOW)
    win32gui.SetForegroundWindow(hwnd)


def _forcar_foco_no_flex(app) -> None:
    """Atalho de _forcar_foco pra janela principal (top_window) do Flex."""
    _forcar_foco(app.top_window())


def _esperar_com_contagem(segundos: float, motivo: str) -> None:
    """Como _esperar, mas mostra o tempo passando (1 linha atualizada a cada segundo)"""
    total = int(segundos * config.FATOR_ESPERA)
    for restante in range(total, 0, -1):
        print(f"\r{motivo}: faltam {restante}s ", end="", flush=True)
        time.sleep(1)
    print(f"\r{motivo}: concluido.{' ' * 20}")


def abrir_flex():
    """Executa o .exe do FLEX"""
    print("Abrindo o Flex...")
    app = Application(backend="uia").start(config.CAMINHO_EXECUTAVEL_FLEX)
    _esperar_com_contagem(10, "Aguardando o Flex abrir")
    return app


def fechar_flex(app) -> None:
    """Fecha o Flex (processo inteiro) - usar quando o worker for parar.

    app.kill() fecha na forca (igual terminar pelo Gerenciador de Tarefas),
    em vez de tentar fechar "educadamente" pelos menus - evita a automacao
    travar esperando algum dialogo de confirmacao de saida que a gente nao
    mapeou. So deve ser chamado quando nao ha nada pendente (nenhum
    documento aberto no meio do preenchimento).
    """
    print("Fechando o Flex...")
    try:
        app.kill()
    except Exception as erro:
        print(f"[AVISO] Nao consegui fechar o Flex sozinho: {erro!r}")


def flex_esta_vivo(app) -> bool:
    """True se o processo do Flex ainda esta rodando. False se alguem fechou
    o Flex (ou ele caiu sozinho) - o worker usa isso pra reabrir antes de
    tentar faturar, sem gastar tentativa de nenhum carregamento."""
    try:
        return bool(app.is_process_running())
    except Exception:
        return False


def reabrir_flex(app):
    """Fecha o Flex e abre de novo do zero (com login) - usar depois de um
    erro no meio do preenchimento de um carregamento, quando a tela pode
    ter ficado num estado desconhecido (ex: documento meio aberto).

    Mais lento que tentar um ESC de recuperacao, mas bem mais confiavel:
    garante um estado limpo de verdade, sem depender de adivinhar o que
    ficou aberto na tela - e funciona mesmo se o Flex tiver travado de vez
    (ESC nao adianta nada num app travado; fechar na forca sempre funciona).

    Retorna o NOVO objeto `app` - quem chamou precisa passar a usar esse
    daqui pra frente (o antigo processo foi fechado).
    """
    print("[recuperacao] Fechando e abrindo o Flex de novo, do zero...")
    fechar_flex(app)
    _esperar(2)
    novo_app = abrir_flex()
    fazer_login(novo_app)
    return novo_app


def fazer_login(app):
    """Faz o Login no FLEX"""
    with TravaAutomacaoDesktop():
        _fazer_login(app)


def _fazer_login(app):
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


def _percentual_de_mudanca(a, b) -> float:
    """% de pixels que mudaram de forma visivel entre duas fotos da tela.

    A bolinha girando e uma mudanca minuscula (fracao de 1%); uma janela de
    aviso e bem maior. Fotos de tamanhos diferentes (outra janela passou a
    ser a do topo) NAO sao comparaveis: devolve 0% (nao conta como aviso) -
    antes contava como 100% e causava falso positivo logo aos 60s."""
    if a.size != b.size:
        return 0.0
    diferenca = ImageChops.difference(a, b).convert("L")
    # Ignora ruido leve (antialiasing, etc): so conta pixel que mudou bastante.
    mudados = diferenca.point(lambda p: 255 if p > 40 else 0).histogram()[255]
    return 100.0 * mudados / (a.size[0] * a.size[1])


def _foto_da_tela_inteira():
    """Print da TELA TODA (nao da janela do topo): o tamanho e sempre o mesmo,
    e qualquer aviso desenhado por cima do Flex aparece na imagem."""
    from PIL import ImageGrab
    return ImageGrab.grab(all_screens=False).convert("RGB")


def _foto_ou_none(app):
    try:
        return _foto_da_tela_inteira()
    except Exception as erro:
        print(f"[tela] Nao consegui tirar o print: {erro!r}")
        return None


def _esperar_aviso(app, foto_inicial, teto: float, motivo: str, minimo: float = 60, intervalo: float = 30) -> None:
    """Espera o Flex terminar de processar e mostrar um aviso.

    Em vez de esperar o tempo fixo `teto` sempre: espera `minimo` segundos e,
    depois, a cada `intervalo` segundos compara a tela com `foto_inicial`
    (tirada logo depois da acao que disparou o processamento). Mudanca
    pequena (a bolinha girando) = continua esperando; mudanca grande (um aviso
    apareceu) = segue. Veja config.ESPERA_POR_IMAGEM pros modos "off",
    "observar" e "ligado".

    Se estourar o `teto` sem detectar nada, SEGUE do mesmo jeito (com aviso
    no log) - nunca lanca erro: o Gravar pode ter dado certo, e tratar isso
    como falha faria a nota ser gerada 2x numa nova tentativa."""
    modo = config.ESPERA_POR_IMAGEM
    if modo not in ("observar", "ligado") or foto_inicial is None:
        _esperar_com_contagem(teto, motivo)
        return

    inicio = time.monotonic()
    teto_real = teto * config.FATOR_ESPERA
    detectado_em = None
    _esperar_com_contagem(minimo, motivo)
    while True:
        decorrido = time.monotonic() - inicio
        foto = _foto_ou_none(app)
        if foto is not None:
            percentual = _percentual_de_mudanca(foto_inicial, foto)
            print(
                f"[tela] {motivo}: {int(decorrido)}s, mudanca na tela: {percentual:.2f}% "
                f"(limiar {config.LIMIAR_MUDANCA_TELA_PERCENT}%) "
                f"[tamanho base {foto_inicial.size}, agora {foto.size}]"
            )
            if detectado_em is None and percentual >= config.LIMIAR_MUDANCA_TELA_PERCENT:
                detectado_em = int(decorrido)
                print(f"[tela] {motivo}: aviso detectado aos {detectado_em}s")
                if modo == "ligado":
                    return
        restante = teto_real - (time.monotonic() - inicio)
        if restante < 1:  # (_esperar_com_contagem trunca pra inteiro: <1s viraria loop sem espera)
            if modo == "ligado":
                print(f"[AVISO] {motivo}: nao detectei o aviso em {int(teto_real)}s - seguindo assim mesmo")
            return
        _esperar_com_contagem(min(intervalo * config.FATOR_ESPERA, restante) / config.FATOR_ESPERA, motivo)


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


class CarregamentoIncompleto(RuntimeError):
    """A tabela do FLEX nao tem a mesma quantidade de linhas que o banco."""


def marcar_todas_as_linhas(app, quantidade_esperada=None, quantidades_aceitas=None) -> int:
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
    # `quantidades_aceitas` pode ser uma funcao: assim o banco e consultado AGORA,
    # na hora da conferencia, e nao minutos antes (o carregamento pode ter
    # ganhado pedidos enquanto o robo preenchia o cabecalho e marcava as linhas).
    aceitas = set(quantidades_aceitas() if callable(quantidades_aceitas) else (quantidades_aceitas or ()))
    if quantidade_esperada is not None:
        aceitas.add(quantidade_esperada)
    if aceitas and total not in aceitas:
        # Tabela do FLEX com quantidade diferente do banco: o carregamento ainda
        # esta sendo carregado no ERP (o banco recebe os pedidos aos poucos).
        # Gravar agora faturaria so uma parte (ja aconteceu: 9 de 18). Para
        # ANTES do Gravar; o orquestrador espera e tenta de novo.
        raise CarregamentoIncompleto(
            f"A tabela do FLEX tem {total} linha(s) e o banco tem {quantidade_esperada} pedido(s) "
            "neste carregamento - nao gravo ate as duas baterem"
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
    """Acessa o documento (8030 ou 8050) da loja, preenche o cabecalho,
    GRAVA (gera a nota fiscal) e IMPRIME (salva os PDFs) - usada pelas
    ferramentas de teste (testar_flex.py, descobrir_grade.py), que querem
    o fluxo inteiro numa chamada so.

    `quantidade_esperada` (opcional) e a quantidade de pedidos do carregamento
    segundo o banco; so gera um aviso se a tabela do FLEX tiver outra.
    `pasta_destino` e onde os PDFs das notas sao salvos (um por nota).
    Retorna a lista de PDFs salvos.
    Com `gravar=False` para no checkpoint, sem Gravar nem imprimir (retorna []).

    Em producao (worker_flex.py), ver gravar_carregamento/imprimir_carregamento
    - as mesmas duas partes, só que chamadas separadamente, pra nunca
    arriscar repetir o Gravar numa recuperacao de erro na impressao."""
    with TravaAutomacaoDesktop():
        _preencher_cabecalho_e_marcar_linhas(app, loja, carregamento, quantidade_esperada)
        if not gravar:
            return []
        _confirmar_e_gravar(app, carregamento)
        return _imprimir_documentos(app, carregamento, _pasta_ou_padrao(pasta_destino, carregamento), quantidade_esperada)


def _preencher_cabecalho_e_marcar_linhas(app, loja, carregamento, quantidade_esperada, quantidades_aceitas=None) -> None:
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

    marcar_todas_as_linhas(app, quantidade_esperada, quantidades_aceitas)
    capturar_checkpoint(app, f"cabecalho_{carregamento}")


def _confirmar_e_gravar(app, carregamento) -> None:
    if config.CONFIRMAR_ANTES_DE_GRAVAR:
        confirmar_acao_critica(
            app,
            f"Carregamento {carregamento}: a tabela esta com todas as linhas em 'Sim'. "
            "Vai clicar em Gravar (gera a nota fiscal de verdade).",
        )
    _gravar_e_gerar_documentos(app)


def _pasta_ou_padrao(pasta_destino, carregamento) -> Path:
    if pasta_destino is None:
        return Path(config.PASTA_COMPARTILHADA) / f"notas_{carregamento}"
    return Path(pasta_destino)


def gravar_carregamento(app, loja, carregamento, quantidade_esperada=None, quantidades_aceitas=None) -> None:
    """So PREENCHE o cabecalho e GRAVA (gera a nota fiscal de verdade) -
    nao imprime (ver imprimir_carregamento).

    De proposito separada da impressao: quem chama (orquestrador.etapa_faturar)
    so chama essa funcao se o banco disser que esse carregamento AINDA NAO
    foi gravado - assim, se a etapa de IMPRIMIR falhar e precisar reabrir o
    Flex, a recuperacao pula direto pra imprimir de novo, sem repetir o
    Gravar (evita gerar a mesma nota fiscal 2x)."""
    with TravaAutomacaoDesktop():
        _preencher_cabecalho_e_marcar_linhas(app, loja, carregamento, quantidade_esperada, quantidades_aceitas)
        _confirmar_e_gravar(app, carregamento)


def imprimir_carregamento(
    app, carregamento, pasta_destino=None, quantidade_esperada=None, modo_descoberta=False,
    espera_precaucao=110, enter_extra=False,
) -> list[Path]:
    """So IMPRIME/salva as notas em PDF - pressupoe que o Gravar desse
    carregamento ja aconteceu antes (ver gravar_carregamento). Funciona
    tambem pra reimprimir uma nota ja gerada em outra execucao (mesma
    ideia de sempre usada por testar_impressao.py)."""
    with TravaAutomacaoDesktop():
        return _imprimir_documentos(
            app, carregamento, _pasta_ou_padrao(pasta_destino, carregamento), quantidade_esperada, modo_descoberta,
            espera_precaucao, enter_extra,
        )


def _gravar_e_gerar_documentos(app) -> None:
    """Gravar -> confirma geracao -> fecha os avisos, ate voltar a tela inicial"""
    _esperar(5)
    print("Clica em Gravar")
    send_keys("%+g")
    _esperar(2)
    foto_base = _foto_ou_none(app)
    _esperar_aviso(app, foto_base, 300, "Esperando aparecer a confirmacao de geracao")
    print("Confirma Geracao? (SIM)")
    send_keys("{ENTER}")
    _esperar(3)
    foto_base = _foto_ou_none(app)
    _esperar_aviso(app, foto_base, 400, "Esperando concluir a geracao dos documentos")
    print("Aperta Enter no pop-up (Documentos Gerados!)")
    send_keys("{ENTER}")
    _esperar_com_contagem(5, "Aguarda 5s de precuação")
    print("Confirma Impressao? (NAO)")
    send_keys("{RIGHT}")
    _esperar_com_contagem(3, "Aguarda 3seg")
    send_keys("{ENTER}")
    _esperar_com_contagem(5, "Aguardando")
    print("ALT + S 2 vezes para fechar")
    send_keys("%s")
    _esperar(3)
    send_keys("%s")
    _esperar(3)


def _imprimir_documentos(
    app, carregamento, pasta_destino: Path, quantidade_esperada=None, modo_descoberta=False,
    espera_precaucao=110, enter_extra=False,
) -> list[Path]:
    """Na tela inicial: Ctrl+I (Impressao de Documento), imprime o carregamento
    e salva cada nota em PDF em `pasta_destino`.

    `espera_precaucao`: segundos de espera depois de confirmar as lojas. Na
    1a tentativa o Flex precisa de bastante tempo (110s); nas repeticoes
    (ver orquestrador._imprimir_com_tentativas) bastam 10s."""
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
    print("Aguarda 7s de precaução")
    _esperar(7)
    print("Enter pra confirmar todas as lojas")
    send_keys("{ENTER}")
    _esperar_com_contagem(espera_precaucao, "Espera de precaução")
    print("Clica em NÃO no aviso pra reenviar e-mail")
    send_keys("{RIGHT}")
    _esperar(2)
    send_keys("{ENTER}")
    _esperar(2)
    print("Aperta Enter no aviso final")
    send_keys("{ENTER}")
    _esperar(2)
    if enter_extra:
        # Nas repeticoes (2a e 3a tentativa) o Flex precisa de mais 1 Enter aqui.
        print("Enter extra no final (repeticao da impressao)")
        send_keys("{ENTER}")
        _esperar(2)


    # # VÁRIOS ESC's para "CONTORNAR" o problema do ERRO DE IMPRESSAO DO FLEX
    # send_keys("{ESC}")
    # _esperar(1)
    # send_keys("{ESC}")
    # _esperar(1)
    # send_keys("{ESC}")
    # _esperar(1)
    # send_keys("{ESC}")
    # _esperar(1)
   
    
        
    # # REPETINDO TODO O FLUXO DEPOIS DE CONTORNAR O ERRO
    # print("Acessando CTRL+I (Impressao de Documento)")
    # send_keys("^i")
    # _esperar(2)
    # print("Navega ate o campo carregamento")
    # send_keys("{DOWN}")
    # _esperar(1)
    # send_keys("{DOWN}")
    # _esperar(1)
    # print(f"Preenche o carregamento: {carregamento}")
    # send_keys(str(carregamento))
    # _esperar_com_contagem(4, "Aguardando")
    # send_keys("{ENTER}")
    # print("Aguarda 10s de precaução")
    # _esperar(10)
    # print("Enter pra confirmar todas as lojas")
    # send_keys("{ENTER}")
    # _esperar_com_contagem(10, "Espera de precaução")
    # print("Clica em NÃO no aviso pra reenviar e-mail")
    # send_keys("{RIGHT}")
    # _esperar(2)
    # send_keys("{ENTER}")
    # _esperar(2)
    # print("Aperta Enter no aviso final")
    # send_keys("{ENTER}")
    # _esperar(2)
    
        
    return _salvar_notas_em_pdf(app, carregamento, pasta_destino, quantidade_esperada, modo_descoberta)


def _janelas_visiveis():
    """Todas as janelas de nivel superior visiveis no Windows agora"""
    try:
        return list(Desktop(backend="uia").windows(visible_only=True))
    except Exception:
        return []


def _janelas_e_sub_janelas_do_flex(app):
    """Janelas do proprio Flex (topo) + qualquer dialogo "enterrado" dentro
    delas na arvore da UI Automation.

    Alguns dialogos antigos (comum em apps Delphi/VB, que e o caso do Flex)
    sao criados como "filhos" (owned) da janela principal em vez de janela
    independente - nesse caso eles NAO aparecem numa busca so pelo nivel
    superior do Desktop (Desktop().windows()), so dentro da arvore do
    proprio app. Por isso procuramos nos dois lugares.
    """
    encontradas = []
    try:
        principais = list(app.windows(visible_only=False))
    except Exception:
        principais = []
    for janela in principais:
        encontradas.append(janela)
        try:
            encontradas.extend(janela.descendants(control_type="Window"))
        except Exception:
            pass
    return encontradas


def _titulo_bate(titulo: str) -> bool:
    return bool(titulo) and re.match(TITULO_JANELA_SALVAR_PDF, titulo, re.IGNORECASE) is not None


def _janela_salvar_pdf(app):
    """Retorna a janela "Salvar como" se estiver aberta, senao None.

    Procura primeiro no nivel superior do Desktop, depois dentro da arvore
    do proprio Flex (ver _janelas_e_sub_janelas_do_flex). Compara pelo
    titulo (comeco da string, sem diferenciar maiusculas de minusculas) em
    vez de usar o title_re do proprio pywinauto - assim, se o titulo real
    vier um pouco diferente do esperado, o diagnostico de
    _aguardar_janela_salvar mostra o titulo de verdade pra gente ajustar.
    """
    for janela in _janelas_visiveis() + _janelas_e_sub_janelas_do_flex(app):
        if _titulo_bate(janela.window_text()):
            return janela
    return None


def _aguardar_janela_salvar(app, timeout: float):
    """Espera a janela "Salvar como" aparecer (mostrando o tempo). None se nao veio"""
    limite = time.monotonic() + timeout * config.FATOR_ESPERA
    while time.monotonic() < limite:
        janela = _janela_salvar_pdf(app)
        if janela is not None:
            print()
            return janela
        print(f"\rEsperando a janela de salvar: faltam {int(limite - time.monotonic())}s ", end="", flush=True)
        time.sleep(1)
    print()
    print(f"Nao encontrei nenhuma janela com titulo comecando com {TITULO_JANELA_SALVAR_PDF!r}.")
    print("Janelas do Desktop agora:")
    for janela in _janelas_visiveis():
        if janela.window_text():
            print(f"  - {janela.window_text()!r}")
    print("Janelas/dialogos dentro do proprio Flex agora:")
    for janela in _janelas_e_sub_janelas_do_flex(app):
        if janela.window_text():
            print(f"  - {janela.window_text()!r} (control_type={janela.element_info.control_type!r})")
    return None


def _preencher_e_confirmar_salvar(janela, caminho: Path) -> None:
    """Preenche o nome do arquivo na janela de salvar e confirma.

    Em vez de colar (Ctrl+V) e mandar Enter pelo teclado do Windows - que
    depende do foco estar exatamente no campo certo, e esse dialogo ja
    provou ser complicado com foco -, escreve o caminho direto no campo
    usando o ValuePattern da propria UI Automation (set_edit_text) e clica
    no botao "Salvar" pelo elemento. Nenhum dos dois passos depende de qual
    janela esta em primeiro plano no Windows.
    """
    campos = janela.descendants(control_type="Edit")
    if not campos:
        print("[AVISO] Nao achei nenhum campo de texto (Edit) na janela de salvar. Elementos encontrados:")
        for elemento in janela.descendants():
            print(f"  - {elemento.element_info.control_type} | {elemento.window_text()!r}")
        raise RuntimeError("Janela de salvar sem campo de nome de arquivo reconhecivel")

    # Essa janela e o dialogo padrao do Windows (Explorer) de "Salvar como" -
    # tem VARIOS "Edit" na tela (ate os campos da propria listagem de
    # arquivos contam como Edit pro UIA). O campo de nome de arquivo de
    # verdade e sempre o auto_id "1001" (constante do proprio Windows nesse
    # tipo de dialogo). So usa o primeiro Edit como ultimo recurso, se por
    # algum motivo o 1001 nao existir.
    campo = next((c for c in campos if c.element_info.automation_id == "1001"), campos[0])
    print(f"Campo de nome do arquivo (auto_id={campo.element_info.automation_id!r}): {campo.window_text()!r}")
    try:
        campo.set_edit_text(str(caminho))
    except Exception as erro:
        # Alguns campos tem o tipo "Edit" no UIA mas nao implementam o
        # ValuePattern (comum em controles customizados) - nesse caso
        # set_edit_text falha. Plano B: clique real (da foco de verdade,
        # mesmo sem HWND proprio) + colar pelo teclado.
        print(f"[AVISO] Escrever direto no campo falhou ({type(erro).__name__}: {erro}) - tentando por teclado")
        campo.click_input()
        _esperar(1)
        send_keys("^a")
        _esperar(1)
        _definir_area_transferencia(str(caminho))
        send_keys("^v")
    _esperar(1)

    botoes = janela.descendants(control_type="Button")
    # Mesma logica do campo de nome: nesse dialogo padrao do Windows, o
    # botao de confirmar e sempre o auto_id "1" (o "2" e o Cancelar). Usa o
    # texto como plano B, caso essa convencao mude em outra versao do Windows.
    botao_salvar = next((b for b in botoes if b.element_info.automation_id == "1"), None)
    if botao_salvar is None:
        botao_salvar = next(
            (b for b in botoes if "salvar" in b.window_text().lower() or "save" in b.window_text().lower()),
            None,
        )
    try:
        if botao_salvar is None:
            raise RuntimeError("botao 'Salvar' nao encontrado na janela")
        print(f"Clicando no botao {botao_salvar.window_text()!r}")
        botao_salvar.click_input()
    except Exception as erro:
        print(f"[AVISO] Clicar no botao Salvar falhou ({type(erro).__name__}: {erro}) - tentando ENTER")
        _forcar_foco(janela)
        send_keys("{ENTER}")


def _descobrir_janela_salvar(janela) -> None:
    """So salva a arvore de controles da janela de salvar num arquivo, sem
    escrever nem clicar em nada - uso pra descobrir os campos certos
    (nome do arquivo, pasta) sem risco de sobrescrever algo sem querer.

    `janela` aqui e um UIAWrapper "cru" (veio de .windows()/.descendants()),
    que nao tem o print_control_identifiers() do WindowSpecification - por
    isso montamos a lista de controles na mao com .descendants().
    """
    PASTA_CHECKPOINTS.mkdir(exist_ok=True)
    saida = PASTA_CHECKPOINTS / "controles_janela_salvar.txt"
    with open(saida, "w", encoding="utf-8") as arquivo:
        arquivo.write(f"Janela: {janela.window_text()!r} (control_type={janela.element_info.control_type!r})\n\n")
        for elemento in janela.descendants():
            info = elemento.element_info
            arquivo.write(
                f"control_type={info.control_type!r}  auto_id={info.automation_id!r}  "
                f"name={elemento.window_text()!r}  rectangle={info.rectangle}\n"
            )
    print(f"[modo descoberta] Controles da janela de salvar em: {saida}")
    print("[modo descoberta] Nao mexi em nada nessa janela - fecha ela manualmente (NAO clica em Salvar).")


def _salvar_notas_em_pdf(
    app, carregamento, pasta_destino: Path, quantidade_esperada=None, modo_descoberta=False
) -> list[Path]:
    """O FLEX so gera uma nota por vez: para cada nota abre a janela "Salvar
    como" sozinho. Salva uma a uma (nf_<carregamento>_<n>.pdf) e para quando
    nao aparece mais janela nova.
    """
    pasta_destino.mkdir(parents=True, exist_ok=True)
    salvos: list[Path] = []
    while True:
        espera = ESPERA_PROXIMA_NOTA_SEGUNDOS if salvos else ESPERA_PRIMEIRA_NOTA_SEGUNDOS
        janela = _aguardar_janela_salvar(app, espera)
        if janela is None:
            break

        if modo_descoberta:
            _descobrir_janela_salvar(janela)
            return salvos

        numero = len(salvos) + 1
        caminho = pasta_destino / f"nf_{carregamento}_{numero:02d}.pdf"
        if caminho.exists():
            caminho.unlink()  # reexecucao: evita o aviso "substituir arquivo?"
        print(f"Salvando nota {numero}: {caminho}")
        _preencher_e_confirmar_salvar(janela, caminho)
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
