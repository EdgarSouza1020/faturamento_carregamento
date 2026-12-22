"""Etapa CAIXA: conferencia do vale pallet no FLEX (documento 6372).

Roda no worker_flex (Windows), DEPOIS do faturamento de cada romaneio: enquanto o
MHA espera a listagem sincronizar, o FLEX lanca no documento 6372 cada item do
vale pallet que tem valor na coluna "Quantidade" (= pendencia), grava, e salva o
documento em PDF (caixa_<loja>.pdf) na pasta do romaneio - ele entra no
IMPRIMIR.pdf junto com o resto. Um documento POR LOJA.

Quem le o PDF e decide o que lancar e pdf_utils.ler_vale_pallet; quem coordena
(estado no banco, tentativas, manual) e orquestrador.etapa_caixa. Este modulo so
mexe na tela do FLEX.

DEMORA DA 1a VEZ: depois de cada login do FLEX, o 1o produto digitado na tela 6372
demora ~2 min pra carregar (as demais vezes sao rapidas). Por isso a sessao e
marcada como "fria" ate o 1o produto carregar: na sessao fria o robo espera o tempo
FRIO e, se o FLEX ainda estiver sem responder, espera ele voltar. Reabrir o FLEX
(automacao_flex.reabrir_flex) cria um processo novo, ou seja, volta a ser fria.

PONTO SEM VOLTA: o Enter que confirma a gravacao do documento. Depois dele, qualquer
erro levanta CaixaJaGravada (o orquestrador NAO repete - repetir criaria o documento
2x - e manda pro faturamento imprimir na mao). Antes dele e seguro reabrir o FLEX e
refazer do zero (nada foi gravado).
"""
import time
from pathlib import Path

import win32gui
from pywinauto.keyboard import send_keys

import automacao_flex as flex
import config

# PID do processo do FLEX cujo 1o produto da tela 6372 ja carregou ("sessao quente").
_pid_sessao_quente = None


class CaixaJaGravada(RuntimeError):
    """O documento da CAIXA JA foi gravado no FLEX, mas algo falhou depois (ex: o PDF
    nao foi salvo). Nao pode refazer: gravaria o mesmo documento 2x."""


def _pid(app):
    return getattr(app, "process", None)


def sessao_quente(app) -> bool:
    return _pid(app) is not None and _pid(app) == _pid_sessao_quente


def _marcar_sessao_quente(app) -> None:
    global _pid_sessao_quente
    _pid_sessao_quente = _pid(app)


def _flex_sem_responder(app) -> bool:
    """True se a janela do FLEX esta "Nao respondendo" (travada carregando)."""
    try:
        return bool(win32gui.IsHungAppWindow(app.top_window().handle))
    except Exception:
        return False


def _esperar_produto_carregar(app, sessao_fria: bool) -> None:
    """Espera o produto aparecer depois do codigo + Enter."""
    if not sessao_fria:
        flex._esperar(config.CAIXA_ESPERA_PRODUTO_SEGUNDOS)
        return
    flex._esperar_com_contagem(
        config.CAIXA_ESPERA_PRODUTO_FRIO_SEGUNDOS,
        "CAIXA: 1o produto desta sessao do FLEX (a tela 6372 demora)",
    )
    # Ainda "sem responder"? Espera voltar (ate o teto) antes de digitar a quantidade.
    limite = time.monotonic() + config.CAIXA_ESPERA_PRODUTO_FRIO_MAX_SEGUNDOS
    while _flex_sem_responder(app) and time.monotonic() < limite:
        print("\rCAIXA: o FLEX ainda esta carregando o produto...      ", end="", flush=True)
        time.sleep(3)
    flex._esperar(3)


def quantidade_para_digitar(quantidade: float) -> str:
    """12.0 -> "12"; 1.5 -> "1,5" (o FLEX usa virgula decimal)."""
    quantidade = float(quantidade)
    return str(int(quantidade)) if quantidade.is_integer() else str(quantidade).replace(".", ",")


def _foco_no_flex(app) -> None:
    try:
        flex._forcar_foco_no_flex(app)
        flex._esperar(1)
    except Exception as erro:
        print(f"[caixa] Nao consegui forcar o foco no FLEX ({erro!r}) - sigo assim mesmo")


def _preencher_documento(app, loja: str, itens: list[dict], romaneio) -> None:
    """Abre o documento 6372, informa a unidade/loja e lanca cada item pendente."""
    flex._esperar(3)
    print(f"[caixa] Abre a tela de documento (CTRL + D) e digita {config.CAIXA_DOCUMENTO}")
    send_keys("^d")
    flex._esperar(1)
    send_keys(config.CAIXA_DOCUMENTO)
    flex._esperar(1)
    send_keys("{ENTER}")
    flex._esperar(1)
    send_keys("{ENTER}")
    flex._esperar_com_contagem(5, "Esperando carregar a tela")

    print("[caixa] ENTER na unidade 002")
    send_keys("{ENTER}")
    flex._esperar(1)

    print(f"[caixa] Unidade do vale pallet: {loja}")
    send_keys(loja)
    flex._esperar(2)
    for _ in range(8):  # pula os campos do cabecalho ate chegar na grade de produtos
        send_keys("{ENTER}")
        flex._esperar(1)

    fria = not sessao_quente(app)
    if fria:
        print("[caixa] Sessao 'fria' (1a vez desde o login do FLEX): o 1o produto vai demorar")
    for numero, item in enumerate(itens, start=1):
        quantidade = quantidade_para_digitar(item["quantidade"])
        print(f"[caixa] Item {numero}/{len(itens)}: codigo {item['codigo']} x {quantidade}")
        send_keys(str(item["codigo"]))
        flex._esperar(1)
        send_keys("{ENTER}")
        _esperar_produto_carregar(app, fria and numero == 1)
        if numero == 1:
            _marcar_sessao_quente(app)
        send_keys(quantidade)
        flex._esperar(2)
        send_keys("{ENTER}")
        flex._esperar(2)
        send_keys("{ENTER}")
        flex._esperar(2)

    try:
        flex.capturar_checkpoint(app, f"caixa_{loja}_{romaneio}")
    except Exception as erro:
        print(f"[caixa] Nao consegui salvar o checkpoint: {erro!r}")


TITULO_DADOS_ADICIONAIS = "Dados Adicionais Para NFe"


def _aguardar_dados_adicionais(app, timeout: float):
    """Espera a janela 'Dados Adicionais Para NFe' (aberta pelo Alt + E). None se nao veio."""
    limite = time.monotonic() + timeout * config.FATOR_ESPERA
    while time.monotonic() < limite:
        for janela in flex._janelas_visiveis() + flex._janelas_e_sub_janelas_do_flex(app):
            try:
                if janela.window_text().strip().lower().startswith(TITULO_DADOS_ADICIONAIS.lower()):
                    return janela
            except Exception:
                continue
        time.sleep(1)
    print(f"[caixa] Nao achei a janela {TITULO_DADOS_ADICIONAIS!r}. Janelas visiveis agora:")
    for janela in flex._janelas_visiveis():
        if janela.window_text():
            print(f"  - {janela.window_text()!r}")
    return None


def _gravar_e_salvar_pdf(app, loja: str, romaneio, destino: Path, ao_gravar) -> None:
    """Alt+E (romaneio), grava e salva o PDF. O Enter que confirma a gravacao e o
    ponto sem volta (ver CaixaJaGravada)."""
    # So depois de lancar TODOS os produtos com pendencia: Alt + E abre a nota
    # onde se digita o codigo do romaneio.
    print("[caixa] Alt + E: informa o romaneio na nota")
    send_keys("%e")
    janela = _aguardar_dados_adicionais(app, 30)
    if janela is None:
        # Nada foi gravado ainda: o orquestrador pode reabrir o FLEX e refazer.
        raise RuntimeError(f"a janela {TITULO_DADOS_ADICIONAIS!r} nao apareceu apos o Alt + E")
    flex._esperar(2)  # deixa a janela terminar de abrir
    try:
        # SEM o "Alt de mentirinha" do flex._forcar_foco: o Alt solto ativa o modo de menu
        # da janela e o 1o caractere digitado depois e engolido. O Alt+E que acabou de
        # abrir essa janela ja libera o Windows pra trazer ela pra frente.
        hwnd = janela.handle
        win32gui.ShowWindow(hwnd, 5)  # SW_SHOW
        win32gui.SetForegroundWindow(hwnd)
    except Exception as erro:
        print(f"[caixa] Nao consegui forcar o foco na janela de dados adicionais ({erro!r})")
    flex._esperar(2)
    print(f"[caixa] Digita o romaneio {romaneio}")
    send_keys(str(romaneio))
    flex._esperar(2)
    print("[caixa] Alt + F: fecha a janela de notas")
    send_keys("%f")
    flex._esperar_com_contagem(10, "Esperando o FLEX voltar da janela de notas")

    if config.CONFIRMAR_ANTES_DE_GRAVAR:
        flex.confirmar_acao_critica(
            app, f"CAIXA loja {loja} (romaneio {romaneio}): itens lancados. Vai gravar o documento {config.CAIXA_DOCUMENTO}."
        )

    print("[caixa] Confirma a gravacao do documento")
    send_keys("{ENTER}")
    # ---- A partir daqui o documento esta sendo gravado: NAO repetir ----
    if ao_gravar is not None:
        try:
            ao_gravar()
        except Exception as erro:
            print(f"[caixa] AVISO: nao consegui registrar a gravacao no banco ({erro!r})")

    try:
        flex._esperar_com_contagem(20, "Esperando gerar o codigo de transacao")
        print("[caixa] Enter na janela da transacao gerada")
        send_keys("{ENTER}")
        # O aviso "deseja imprimir?" demora a aparecer: se o Enter vier antes, cai na
        # grade de produtos e seleciona um produto (ex: 100005) em vez de confirmar.
        flex._esperar_com_contagem(15, "Aguardando o aviso de impressao")
        print("[caixa] Enter na confirmacao de impressao (sim)")
        send_keys("{ENTER}")
        flex._esperar_com_contagem(15, "Aguardando a escolha da impressora")
        print("[caixa] Enter na escolha da impressora (print to pdf)")
        send_keys("{ENTER}")
        flex._esperar(5)

        janela = flex._aguardar_janela_salvar(app, 90)
        # FLEX lento: o Enter da impressora pode ter sido "engolido". Aperta Enter ate
        # 4x (12s entre eles) e para assim que a janela de salvar aparecer.
        for tentativa in range(1, config.CAIXA_ENTERS_EXTRAS + 1):
            if janela is not None:
                break
            print(f"[caixa] Janela de salvar nao apareceu: Enter extra {tentativa}/{config.CAIXA_ENTERS_EXTRAS}")
            send_keys("{ENTER}")
            limite_espera = time.monotonic() + 12 * config.FATOR_ESPERA
            while janela is None and time.monotonic() < limite_espera:
                time.sleep(1)
                janela = flex._janela_salvar_pdf(app)
        if janela is None:
            raise RuntimeError("A janela de salvar o PDF da CAIXA nao apareceu")
        if destino.exists():
            destino.unlink()  # evita o aviso "substituir arquivo?"
        print(f"[caixa] Salvando {destino}")
        flex._preencher_e_confirmar_salvar(janela, destino)
        limite = time.monotonic() + 60
        while time.monotonic() < limite and not destino.exists():
            time.sleep(1)
        if not destino.exists():
            raise RuntimeError(f"O PDF da CAIXA nao foi salvo em {destino}")
        flex._esperar(2)
    except Exception as erro:
        raise CaixaJaGravada(
            f"documento {config.CAIXA_DOCUMENTO} da loja {loja} JA foi gravado no FLEX, mas {erro}"
        ) from erro


def _sair_da_tela() -> None:
    """Fecha a tela 6372 pra o proximo documento (faturamento) comecar limpo."""
    for tecla in [t.strip() for t in config.CAIXA_TECLAS_SAIR.split(",") if t.strip()]:
        send_keys(tecla)
        flex._esperar(3)


def lancar_caixa(app, loja, itens: list[dict], romaneio, pasta_destino, ao_gravar=None) -> Path:
    """Faz a CAIXA de UMA loja: lanca os `itens` ([{"codigo", "quantidade"}]) no
    documento 6372, grava e salva caixa_<loja>.pdf em `pasta_destino`. Devolve o PDF.

    `ao_gravar` (opcional) e chamada logo que a gravacao e confirmada - o
    orquestrador usa pra registrar no banco que esse documento ja existe.
    Levanta CaixaJaGravada se falhar DEPOIS da gravacao; qualquer outro erro
    significa que nada foi gravado (e seguro reabrir o FLEX e tentar de novo)."""
    loja = str(loja).strip().zfill(3)
    pasta_destino = Path(pasta_destino)
    pasta_destino.mkdir(parents=True, exist_ok=True)
    destino = pasta_destino / f"caixa_{loja}.pdf"
    with flex.TravaAutomacaoDesktop():
        _foco_no_flex(app)
        _preencher_documento(app, loja, itens, romaneio)
        _gravar_e_salvar_pdf(app, loja, romaneio, destino, ao_gravar)
        _sair_da_tela()
    return destino
