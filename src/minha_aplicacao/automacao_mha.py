"""Automacao de login no sistema MHA - ArMHAzena."""
import shutil
import tempfile
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.webdriver import WebDriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

import config

URL_LOGIN = "https://mha.redetop.com.br/arMHAzena/frameset.htm"
FRAME_LOGIN = "frmPrincipal"
FRAME_PRINCIPAL = "frmPrincipal"

CAMPO_COMPANHIA = "txtCpnCodigo"
CAMPO_PLANTA = "txtpltCodigo"
CAMPO_USUARIO = "txtusrcodigo"
CAMPO_SENHA = "txtusrSenha"
BOTAO_LOGIN = "btnLogin"

PASTA_EVIDENCIAS_ERRO = Path(__file__).resolve().parent / "evidencias_erro"


def criar_driver(headless: bool | None = None) -> WebDriver:
    """Cria e retorna uma instancia do Chrome WebDriver.

    Se `headless` nao for informado, usa a variavel HEADLESS do .env
    (util para rodar visivel em dev e headless no servidor Linux).
    """
    if headless is None:
        headless = config.HEADLESS

    options = Options()
    options.add_argument("--window-size=1280,900")
    if headless:
        options.add_argument("--headless=new")
        # Dentro de Docker o Chrome roda como root, e a sandbox de
        # seguranca dele recusa iniciar nessa condicao (e por isso o erro
        # era "Chrome instance exited" sem mais detalhe nenhum). --no-sandbox
        # desliga essa checagem - seguro aqui porque o container ja e
        # isolado por si so. --disable-dev-shm-usage evita o Chrome travar
        # por causa do /dev/shm pequeno que o Docker da por padrao.
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.add_argument("--disable-gpu")
    # PDF baixa direto em vez de abrir no visualizador do Chrome; a pasta de
    # destino e definida a cada exportacao (ver _exportar_pdf_do_visualizador).
    options.add_experimental_option(
        "prefs",
        {
            "download.prompt_for_download": False,
            "plugins.always_open_pdf_externally": True,
            # Sem isso o Chrome trava o 2o download automatico do mesmo site.
            "profile.default_content_setting_values.automatic_downloads": 1,
        },
    )
    return WebDriver(options=options)


def capturar_evidencia_erro(driver: WebDriver, etapa: str) -> None:
    """Salva screenshot e HTML da pagina no momento de uma falha.

    Como isso roda headless num servidor sem tela, essa e a unica forma
    de "ver" o que a automacao estava vendo quando o erro aconteceu.
    """
    PASTA_EVIDENCIAS_ERRO.mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = PASTA_EVIDENCIAS_ERRO / f"{timestamp}_{etapa}"

    driver.save_screenshot(f"{base}.png")
    with open(f"{base}.html", "w", encoding="utf-8") as arquivo:
        arquivo.write(driver.page_source)


def fazer_login(driver: WebDriver) -> None:
    """Acessa o MHA e realiza o login usando as credenciais do .env."""
    try:
        driver.get(URL_LOGIN)

        wait = WebDriverWait(driver, 20)
        wait.until(EC.frame_to_be_available_and_switch_to_it((By.NAME, FRAME_LOGIN)))

        wait.until(
            EC.visibility_of_element_located((By.ID, CAMPO_COMPANHIA))
        ).send_keys(config.COMPANHIA_MHA)
        driver.find_element(By.ID, CAMPO_PLANTA).send_keys(config.PLANTA_MHA)
        driver.find_element(By.ID, CAMPO_USUARIO).send_keys(config.USUARIO_MHA)
        driver.find_element(By.ID, CAMPO_SENHA).send_keys(config.SENHA_MHA)
        driver.find_element(By.ID, BOTAO_LOGIN).click()

        driver.switch_to.default_content()
    except Exception:
        driver.switch_to.default_content()
        capturar_evidencia_erro(driver, "falha_login")
        raise


def mha_no_ar() -> bool:
    """False se o site do MHA esta fora do ar (sem resposta ou erro 5xx).
    Qualquer outra resposta HTTP conta como 'no ar'. Certificado nao e conferido
    - aqui so interessa saber se o servidor responde."""
    import ssl
    import urllib.error
    import urllib.request

    contexto = ssl.create_default_context()
    contexto.check_hostname = False
    contexto.verify_mode = ssl.CERT_NONE
    try:
        urllib.request.urlopen(URL_LOGIN, timeout=15, context=contexto)
        return True
    except urllib.error.HTTPError as erro:
        return erro.code < 500
    except Exception:
        return False


def sessao_ativa(driver: WebDriver) -> bool:
    """True se o MHA ainda responde logado (consegue abrir uma tela do menu).
    Sessao expirada/Chrome travado = False. Tambem serve de 'keep-alive': mexer
    no MHA de tempos em tempos evita o timeout por inatividade da sessao."""
    try:
        abrir_tela(driver, PAGINA_ROMANEIO_SAIDA)
        return True
    except Exception:
        return False


PAGINA_ROMANEIO_SAIDA = "frmRomaneioSaida.aspx?Titulo=Romaneio de Saída por Agente"
TABELA_VEICULOS = "VeiculoControleGridView"
STATUS_SAIDA_LIBERADA = "saida liberada"


def _normalizar(texto: str) -> str:
    """Minusculas e sem acento, para comparar textos da tela sem surpresa."""
    sem_acento = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return " ".join(sem_acento.lower().split())


def abrir_tela(driver: WebDriver, pagina: str, timeout: int = 20) -> None:
    """Abre uma tela do MHA dentro do frame principal e espera ela carregar.

    O menu do MHA e so uma lista de links com destino no frame `frmPrincipal`;
    abrir a pagina direto pelo endereco evita ter que clicar em cada pasta.
    """
    driver.switch_to.default_content()
    driver.switch_to.frame(FRAME_PRINCIPAL)
    driver.execute_script("window.__tela_antiga = true;")
    driver.switch_to.default_content()
    driver.execute_script(
        "window.frames[arguments[0]].location.href = arguments[1];",
        FRAME_PRINCIPAL,
        pagina,
    )

    def _carregou(drv):
        drv.switch_to.default_content()
        drv.switch_to.frame(FRAME_PRINCIPAL)
        return drv.execute_script(
            "return typeof window.__tela_antiga === 'undefined' "
            "&& document.readyState === 'complete';"
        )

    try:
        WebDriverWait(driver, timeout).until(_carregou)
    except Exception:
        driver.switch_to.default_content()
        capturar_evidencia_erro(driver, "falha_abrir_tela")
        raise


def consultar_veiculo_por_romaneio(driver: WebDriver, romaneio: str) -> dict | None:
    """Procura o romaneio na tela 'Romaneio de Saida por Agente'.

    Retorna {"placa": ..., "status": ...} se o romaneio aparece na lista de
    veiculos, ou None se ainda nao aparece.
    """
    abrir_tela(driver, PAGINA_ROMANEIO_SAIDA)
    try:
        WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.ID, TABELA_VEICULOS))
        )
    except TimeoutException:
        return None  # tela sem nenhum veiculo listado (a tabela nem existe)

    linhas = driver.find_elements(By.CSS_SELECTOR, f"#{TABELA_VEICULOS} tr")
    cabecalho = [_normalizar(c.text) for c in linhas[0].find_elements(By.TAG_NAME, "th")]
    if not {"placa", "status", "romaneio"} <= set(cabecalho):
        # A tabela existe mas sem o cabecalho de veiculos: e a tela "sem registros"
        # (nenhum caminhao na lista, comum a noite). Nao e erro - o romaneio
        # simplesmente ainda nao aparece. (Antes isso virava ValueError em loop.)
        return None
    col_placa = cabecalho.index("placa")
    col_status = cabecalho.index("status")
    col_romaneio = cabecalho.index("romaneio")

    for linha in linhas[1:]:
        celulas = [c.text.strip() for c in linha.find_elements(By.TAG_NAME, "td")]
        if len(celulas) > col_romaneio and celulas[col_romaneio] == str(romaneio).strip():
            return {"placa": celulas[col_placa], "status": celulas[col_status]}
    return None


def verificar_liberacao_e_pegar_placa(driver: WebDriver, romaneio: str) -> str | None:
    """Retorna a placa se o romaneio estiver com 'Saida Liberada', senao None."""
    veiculo = consultar_veiculo_por_romaneio(driver, romaneio)
    if veiculo and _normalizar(veiculo["status"]) == STATUS_SAIDA_LIBERADA:
        return veiculo["placa"]
    return None


CLIENTE_DEPOSITANTE = "1"
NOME_PDF_VISUALIZADOR = "CrystalReportViewer1.pdf"
PAUSA_CARREGAR_RELATORIO = 1


class RomaneioForaDaLista(LookupError):
    """O romaneio nao aparece mais em "Veiculos Disponiveis" (o caminhao ja saiu)."""


def _selecionar_veiculo_do_romaneio(driver: WebDriver, romaneio: str) -> None:
    """Na tela de Romaneio de Saida, preenche o cliente e abre o romaneio."""
    abrir_tela(driver, PAGINA_ROMANEIO_SAIDA)
    # clear() antes: ao reabrir a tela o campo pode voltar ja preenchido com "1"
    # (o navegador restaura o valor) e o send_keys viraria "11", que o MHA recusa.
    campo = driver.find_element(By.ID, "CDPCODIGOTextBox")
    campo.clear()
    campo.send_keys(CLIENTE_DEPOSITANTE, Keys.TAB)
    time.sleep(2)  # a tela recarrega ao sair do campo

    driver.switch_to.default_content()
    driver.switch_to.frame(FRAME_PRINCIPAL)
    linhas = driver.find_elements(By.CSS_SELECTOR, f"#{TABELA_VEICULOS} tr")
    for linha in linhas[1:]:
        celulas = [c.text.strip() for c in linha.find_elements(By.TAG_NAME, "td")]
        if len(celulas) > 10 and celulas[10] == str(romaneio).strip():
            linha.find_element(By.CSS_SELECTOR, "input[type=image]").click()
            WebDriverWait(driver, 20).until(
                EC.presence_of_element_located((By.ID, "GridView1"))
            )
            return
    raise RomaneioForaDaLista(f"Romaneio {romaneio} nao encontrado na lista de veiculos do MHA")


PREFIXO_PLACA_TOP = "TOP"
GRADE_AGENTES_ROMANEIO = "GridView1"
UNIDADE_001 = "1"  # comparada sem zeros a esquerda ("1", "001" e "0001" sao a mesma unidade)


def placa_comeca_com_top(placa: str | None) -> bool:
    return bool(placa) and placa.strip().upper().startswith(PREFIXO_PLACA_TOP)


def agentes_do_romaneio(driver: WebDriver, romaneio: str) -> list[str]:
    """Abre o romaneio na tela de Romaneio de Saida e devolve os codigos (coluna
    "Codigo") da tabela "Agentes do romaneio" - so le, nao marca nem clica em nada.

    Levanta LookupError se a coluna "Codigo" nao existir (a tela mudou): melhor
    parar e tentar de novo do que decidir sobre uma unidade sem ter lido ela."""
    try:
        _selecionar_veiculo_do_romaneio(driver, romaneio)
        linhas = driver.find_elements(By.CSS_SELECTOR, f"#{GRADE_AGENTES_ROMANEIO} tr")
        celulas_cabecalho = linhas[0].find_elements(By.TAG_NAME, "th") or linhas[0].find_elements(By.TAG_NAME, "td")
        cabecalho = [_normalizar(c.text) for c in celulas_cabecalho]
        if "codigo" not in cabecalho:
            raise LookupError(f"Coluna 'Codigo' nao encontrada em Agentes do romaneio: {cabecalho}")
        col_codigo = cabecalho.index("codigo")

        codigos = []
        for linha in linhas[1:]:
            celulas = [c.text.strip() for c in linha.find_elements(By.TAG_NAME, "td")]
            if len(celulas) > col_codigo and celulas[col_codigo]:
                codigos.append(celulas[col_codigo])
        return codigos
    except RomaneioForaDaLista:
        raise
    except Exception:
        capturar_evidencia_erro(driver, "falha_agentes_romaneio")
        raise


def romaneio_tem_unidade_001(driver: WebDriver, romaneio: str) -> bool:
    return any(codigo.lstrip("0") == UNIDADE_001 for codigo in agentes_do_romaneio(driver, romaneio))


def _exportar_pdf_do_visualizador(driver: WebDriver, destino: Path, tentativas: int = 3) -> Path:
    """Na janela do relatorio (Crystal Reports), faz Imprimir > Exportar (PDF).

    Baixa o PDF para uma pasta temporaria curta (o caminho da pasta final pode
    passar do limite de 260 caracteres do Windows, e o Chrome nao grava nesse
    caso) e depois move para `destino`. Retorna o caminho do PDF salvo.

    Se o clique em Exportar vier antes do relatorio terminar de carregar, o
    download fica preso; nesse caso recarrega o visualizador e tenta de novo.
    """
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    pasta_temp = Path(tempfile.mkdtemp(prefix="mha_"))
    espera = WebDriverWait(driver, 30)

    try:
        for tentativa in range(1, tentativas + 1):
            pasta_tentativa = pasta_temp / str(tentativa)
            pasta_tentativa.mkdir(parents=True, exist_ok=True)
            driver.execute_cdp_cmd(
                "Browser.setDownloadBehavior",
                {"behavior": "allow", "downloadPath": str(pasta_tentativa)},
            )

            time.sleep(PAUSA_CARREGAR_RELATORIO)
            espera.until(
                EC.element_to_be_clickable((By.ID, "CrystalReportViewer1_toptoolbar_print"))
            ).click()
            espera.until(
                EC.element_to_be_clickable((By.CSS_SELECTOR, "a[id$='_dialog_submitBtn']"))
            ).click()

            baixado = pasta_tentativa / NOME_PDF_VISUALIZADOR
            fim = time.time() + 20
            while time.time() < fim:
                if (
                    baixado.exists()
                    and not list(pasta_tentativa.glob("*.crdownload"))
                    and baixado.stat().st_size > 0
                ):
                    if destino.exists():
                        destino.unlink()
                    shutil.move(str(baixado), str(destino))
                    return destino
                time.sleep(0.5)

            driver.refresh()  # download preso: recarrega o visualizador e tenta de novo

        raise TimeoutException(f"PDF nao foi baixado apos {tentativas} tentativas: {destino.name}")
    finally:
        shutil.rmtree(pasta_temp, ignore_errors=True)


def _abrir_relatorio_e_exportar(driver: WebDriver, clicar, destino: Path) -> Path:
    """Executa `clicar()` (que abre o relatorio numa janela nova), exporta e fecha.

    `clicar` e uma funcao sem argumentos que faz o clique no botao/link.
    """
    janela_original = driver.current_window_handle
    janelas_antes = set(driver.window_handles)

    clicar()
    WebDriverWait(driver, 30).until(lambda d: len(d.window_handles) > len(janelas_antes))
    nova = (set(driver.window_handles) - janelas_antes).pop()

    driver.switch_to.window(nova)
    try:
        return _exportar_pdf_do_visualizador(driver, destino)
    finally:
        driver.close()
        driver.switch_to.window(janela_original)


def _conferir_arquivo_salvo(caminho: Path) -> None:
    """Garante que o PDF realmente esta na pasta (existe e nao esta vazio).
    Sem isso, o romaneio era marcado como 'feito' mesmo quando o arquivo nao
    chegou na pasta, e o arquivo final nunca era montado."""
    caminho = Path(caminho)
    if not caminho.exists() or caminho.stat().st_size == 0:
        raise FileNotFoundError(f"PDF nao foi salvo na pasta: {caminho}")


def gerar_pdf_romaneio(driver: WebDriver, romaneio: str, pasta_destino) -> Path:
    """Gera o 'Romaneio de Acompanhamento de Carga' e salva romaneio.pdf."""
    destino = Path(pasta_destino) / "romaneio.pdf"
    try:
        _selecionar_veiculo_do_romaneio(driver, romaneio)
        # Marca as lojas do romaneio (cada uma vira uma secao no relatorio).
        for caixa in driver.find_elements(By.CSS_SELECTOR, "#GridView1 input[id$=chkbxItem]"):
            if not caixa.is_selected():
                caixa.click()
        salvo = _abrir_relatorio_e_exportar(
            driver,
            lambda: driver.find_element(By.ID, "btnGerarRelatorio").click(),
            destino,
        )
        _conferir_arquivo_salvo(salvo)
        return salvo
    except Exception:
        capturar_evidencia_erro(driver, "falha_gerar_romaneio")
        raise


PAGINA_VALE_PALLET = "frmValePalletGerencial.aspx?Titulo=Gerenciar Vale Pallet"
GRADE_VALE_PALLET = "ValePalletGridView"
# Link "Imprimir" de cada vale (New$N). O link "Cancelar" (Delete$N) fica logo
# ao lado e NUNCA pode ser clicado pelo robo - por isso filtramos pelo href.
LINKS_IMPRIMIR_VALE = f"#{GRADE_VALE_PALLET} a[href*='New$']"


def _linhas_do_vale_pallet(driver: WebDriver):
    driver.switch_to.default_content()
    driver.switch_to.frame(FRAME_PRINCIPAL)
    return driver.find_elements(By.CSS_SELECTOR, LINKS_IMPRIMIR_VALE)


def gerar_pdf_vale_pallet(driver: WebDriver, romaneio: str, pasta_destino) -> Path | None:
    """Gera o 'Recibo de Entrega de Pallets' do romaneio e salva vale_pallet.pdf.

    O PDF gerado por QUALQUER linha "Imprimir" ja traz o recibo de todas as
    lojas do romaneio (uma pagina por loja). Por isso clicamos so no primeiro.
    Retorna None se o romaneio nao tem nenhum vale pallet.
    """
    destino = Path(pasta_destino) / "vale_pallet.pdf"
    try:
        abrir_tela(driver, PAGINA_VALE_PALLET)
        driver.find_element(By.ID, "chkCopCodigo").click()
        driver.find_element(By.ID, "txtCopCodigoDe").send_keys(str(romaneio))
        driver.find_element(By.ID, "txtCopCodigoAte").send_keys(str(romaneio))
        driver.find_element(By.ID, "PesquisarButton").click()
        time.sleep(4)  # a pesquisa recarrega a tela; a grade so existe se houver vales

        if not _linhas_do_vale_pallet(driver):
            return None

        salvo = _abrir_relatorio_e_exportar(
            driver, lambda: _linhas_do_vale_pallet(driver)[0].click(), destino
        )
        _conferir_arquivo_salvo(salvo)
        return salvo
    except Exception:
        capturar_evidencia_erro(driver, "falha_gerar_vale_pallet")
        raise


PAGINA_LISTAGEM_VOLUME = "frmVolumeExpedicao.aspx?Titulo=Volume de expedição"


def gerar_pdf_listagem(driver: WebDriver, romaneio: str, loja: str, pasta_destino) -> Path:
    """Gera a 'Listagem de Volume de Expedicao' do romaneio e salva listagem.pdf.

    A tela tem 2 passos: primeiro filtra por romaneio e clica 'Listagem', o
    que abre um 2o formulario (outros campos, mesmo frame); preenche o
    romaneio e o Agente (codigo da loja) de novo ali e clica 'Visualizar'
    pra abrir o relatorio.

    So faz sentido chamar isso depois de faturar todos os pedidos do
    romaneio - antes disso a coluna "Nota Fiscal ERP" do relatorio vem vazia.

    A listagem e emitida uma vez POR LOJA (nao uma vez so pro romaneio
    inteiro) - por isso o nome do arquivo leva a loja, e essa funcao deve
    ser chamada 1x pra cada loja distinta que tem pedido nesse romaneio.
    """
    # O campo Agente no MHA exige o codigo com 3 digitos (ex: "019", nao
    # "19") - mesma convencao de config.documento_por_loja. Sem isso, a
    # pesquisa nao acha nada e a listagem sai vazia (bug real: loja "19"
    # nao retornou os itens, loja "019" retorna).
    loja_formatada = str(loja).strip().zfill(3)
    destino = Path(pasta_destino) / f"listagem_{loja_formatada}.pdf"
    try:
        abrir_tela(driver, PAGINA_LISTAGEM_VOLUME)
        driver.find_element(By.ID, "chkUsarRomaneio").click()
        driver.find_element(By.ID, "txtCopCodigoDe").send_keys(str(romaneio))
        driver.find_element(By.ID, "txtCopCodigoAte").send_keys(str(romaneio))
        driver.find_element(By.ID, "btnListagem").click()

        driver.switch_to.default_content()
        driver.switch_to.frame(FRAME_PRINCIPAL)
        WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.ID, "chkListagemUsarRomaneio"))
        ).click()
        driver.find_element(By.ID, "txtListagemRomaneioDe").send_keys(str(romaneio))
        driver.find_element(By.ID, "txtListagemRomaneioAte").send_keys(str(romaneio))

        # Agente = codigo da loja
        driver.find_element(By.ID, "chkUsarAgecodigo").click()
        driver.find_element(By.ID, "txtAgecodigoDe").send_keys(loja_formatada)
        driver.find_element(By.ID, "txtAgeCodigoAte").send_keys(loja_formatada)

        return _abrir_relatorio_e_exportar(
            driver, lambda: driver.find_element(By.ID, "btnVisualizar").click(), destino
        )
    except Exception:
        capturar_evidencia_erro(driver, "falha_gerar_listagem")
        raise


PAGINA_PORTARIA_SAIDA = "frmPortariaSaida.aspx?Titulo=Saida (Depósito)"


def confirmar_acao_critica(mensagem: str) -> None:
    """Pausa a automacao e espera Enter antes de uma acao sem volta facil.

    Usado antes do "Salvar" da portaria (e do "Gravar" no FLEX) enquanto
    estamos validando a automacao com carregamentos de verdade. Ctrl+C em
    vez de Enter aborta sem executar a acao.
    """
    input(f"[CONFIRMACAO] {mensagem} Pressione Enter para continuar (Ctrl+C para abortar)...")


def confirmar_saida_portaria(driver: WebDriver, placa: str, pedir_confirmacao: bool = None) -> None:
    """Registra a saida do deposito (Controle de Portaria > Saida (Deposito)).

    Preenche Peso Saida e Km Saida com 0 (igual o manual) e clica em
    'Salvar (Confirmar Saida do Deposito)'. Essa acao fecha o ciclo do
    romaneio no MHA e NAO tem volta facil.

    `pedir_confirmacao=None` (padrao) usa config.CONFIRMAR_SAIDA_PORTARIA -
    passa True/False explicito pra forcar, independente do .env (ex: o
    validar_mha.py sempre forca True, por ser uma ferramenta manual onde
    ja tem alguem olhando a tela).
    """
    if pedir_confirmacao is None:
        pedir_confirmacao = config.CONFIRMAR_SAIDA_PORTARIA
    try:
        abrir_tela(driver, PAGINA_PORTARIA_SAIDA)
        driver.find_element(By.ID, "chkPlaca").click()
        driver.find_element(By.ID, "txtPlaca").send_keys(str(placa))
        driver.find_element(By.ID, "btnPesquisar").click()

        WebDriverWait(driver, 20).until(
            EC.element_to_be_clickable((By.CSS_SELECTOR, "input[type=image][alt=Selecionar]"))
        ).click()

        WebDriverWait(driver, 20).until(
            EC.presence_of_element_located((By.ID, "txtpesosaida"))
        )
        driver.find_element(By.ID, "txtpesosaida").send_keys("0")
        driver.find_element(By.ID, "txtKmSaida").send_keys("0")

        if pedir_confirmacao:
            confirmar_acao_critica(
                f"Confere a tela do MHA: placa {placa}, Peso Saida e Km Saida = 0."
            )

        driver.find_element(By.ID, "btnSalvar").click()
    except Exception:
        capturar_evidencia_erro(driver, "falha_confirmar_saida_portaria")
        raise


if __name__ == "__main__":
    driver_mha = criar_driver()
    try:
        fazer_login(driver_mha)
        time.sleep(5)
    finally:
        driver_mha.quit()
