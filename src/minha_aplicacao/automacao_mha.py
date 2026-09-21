"""Automacao de login no sistema MHA - ArMHAzena."""
import time
import unicodedata
from datetime import datetime
from pathlib import Path

from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.webdriver import WebDriver
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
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

PASTA_EVIDENCIAS_ERRO = Path(__file__).resolve().parents[2] / "evidencias_erro"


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


if __name__ == "__main__":
    driver_mha = criar_driver()
    try:
        fazer_login(driver_mha)
        time.sleep(5)
    finally:
        driver_mha.quit()
