"""Etapas do fluxo (fila_romaneios), usadas pelos workers.

MHA e FLEX rodam em MAQUINAS DIFERENTES (MHA no Linux/Docker, FLEX numa VM
Windows dedicada) - por isso este modulo nao roda nada sozinho, ele so
define as etapas. Quem roda de verdade sao:

    worker_mha.py   -> etapas 1, 2, 4, 5, 6 (tudo que usa o driver do MHA)
    worker_flex.py  -> etapas 3 e 3b (as unicas que usam o app do FLEX)

As etapas, na ordem em que cada romaneio avanca:
    1. liberacao       -> MHA: confere "Saida Liberada" e pega a placa
    2. docs MHA        -> MHA: gera romaneio.pdf e vale_pallet.pdf
    3. faturamento     -> FLEX: fatura cada pedido pendente (gera a NF)
    3b. CAIXA          -> FLEX: confere o vale pallet (documento 6372) - 1 PDF por loja
    4. listagem        -> MHA: gera listagem.pdf (so depois de tudo faturado)
    5. arquivo final   -> junta NF(s) + romaneio + vale pallet + CAIXA + listagem num
                           unico PDF pronto pra portaria imprimir
    6. portaria        -> MHA: exclui a linha "Saida Liberada" (fecha o ciclo)

As duas maquinas nunca se chamam diretamente - cada worker so fica de olho
no mesmo banco (fila_romaneios) e age quando a etapa dele fica pronta.

Duas pastas de saida, com papeis diferentes (ver config.py):
- PASTA_TRABALHO (subpasta "pasta_auxiliar" dentro da PASTA_COMPARTILHADA):
  onde cada romaneio guarda seus arquivos "soltos" (romaneio.pdf,
  vale_pallet.pdf, listagem_*.pdf, nf_*.pdf) enquanto ainda esta sendo
  processado - visivel tanto do Linux quanto da VM Windows (etapa 5 junta
  arquivo gerado pelo MHA com arquivo gerado pelo FLEX, entao os dois
  precisam enxergar o mesmo lugar).
- PASTA_COMPARTILHADA: so recebe o IMPRIMIR.pdf final, copiado pra la na
  etapa 5 - e a unica coisa que quem for imprimir ve.

IMPORTANTE sobre `pasta_destino` (coluna de fila_romaneios): guarda so a
parte RELATIVA do caminho (ex: "2026-10-06/MJK0F95_180466"), NUNCA um
caminho absoluto. Linux e Windows enxergam a MESMA pasta de rede por
enderecos de texto diferentes (ex: "/DKR/volumes/..." no Linux,
"X:\\...\\pasta_auxiliar\\..." no Windows) - se o banco guardasse o caminho
absoluto de quem criou a pasta (sempre o worker_mha, no Linux), o
worker_flex (Windows) leria esse MESMO texto e o Windows interpretaria
errado (gerou bug real: notas "salvas com sucesso" num canto qualquer do
disco C:, nao na pasta de rede). A funcao _pasta_local() abaixo e o unico
lugar que faz essa conversao: relativo (do banco) + PASTA_TRABALHO (local
de cada maquina) = caminho absoluto certo pra cada lado.
"""
import re
import shutil
import time
from datetime import date
from pathlib import Path

from selenium.common.exceptions import UnexpectedAlertPresentException

# automacao_flex NAO e importado aqui em cima de proposito: ele puxa
# pywin32/pywinauto, que so existem no Windows. O worker_mha.py (Linux) usa
# so as funcoes deste modulo que NAO precisam de automacao_flex - se o
# import estivesse aqui no topo, carregar este arquivo no Linux ja
# quebraria na hora, mesmo sem nunca chamar nada do Flex. O import mora
# dentro de etapa_faturar (unica funcao que usa automacao_flex).
import automacao_mha
import config
import db
import pdf_utils
from pdf_utils import listagem_com_nota_fiscal, montar_pdf_final

MAX_TENTATIVAS_LIBERACAO = 20  # ~10 min de tentativas, com loop de 30s
# Banco e FLEX com quantidade de pedidos diferente (carregamento ainda sendo
# montado no ERP): quantas conferencias por carregamento antes de desistir.
MAX_CONFERENCIAS_CARREGAMENTO = 5
_conferencias_divergentes = {}

# Quantas vezes o MHA refaz romaneio.pdf / vale_pallet.pdf quando o arquivo
# some da pasta antes de montar o arquivo final (contador em memoria, por
# romaneio - zera se o worker_mha reiniciar).
MAX_REFAZER_DOCS_MHA = 3
COPIAS_ROMANEIO_POR_LOJA = 3  # copias do romaneio.pdf no IMPRIMIR.pdf, por loja

# Falhas seguidas (erro/pop-up do MHA) num mesmo romaneio antes de desistir.
MAX_FALHAS_MHA = 6
_falhas_mha: dict[int, int] = {}
# Pop-up "Saida do deposito Liberado !" do MHA (aviso de sucesso): quantas vezes
# por romaneio e ignorado antes de contar como falha.
MAX_AVISOS_LIBERADO = 10
_avisos_liberado: dict[int, int] = {}

# Quantas falhas de MHA aconteceram no ciclo atual - o worker_mha usa isso pra
# decidir se precisa refazer o login (ver pegar_e_zerar_falhas_do_ciclo).
_falhas_no_ciclo = 0


def pegar_e_zerar_falhas_do_ciclo() -> int:
    global _falhas_no_ciclo
    total, _falhas_no_ciclo = _falhas_no_ciclo, 0
    return total
_refeitos_docs: dict[int, int] = {}

# Listagem que saiu sem informacoes (contadores em memoria, por romaneio): quantas
# vezes ja veio vazia e a partir de que hora (time.time()) pode tentar de novo.
_listagens_vazias: dict[int, int] = {}
_listagem_proxima_tentativa: dict[int, float] = {}


def _pasta_local(info) -> Path:
    """Converte o `pasta_destino` relativo (do banco) no caminho absoluto
    de VERDADE nesta maquina - cada lado (Linux/Windows) tem sua propria
    PASTA_TRABALHO, com sintaxe de caminho diferente pra mesma pasta de
    rede. Ver nota no topo do arquivo."""
    return Path(config.PASTA_TRABALHO) / info["pasta_destino"]


def _resumo_erro(erro, limite: int = 200) -> str:
    """Texto do erro pronto pra e-mail/WhatsApp: tira as linhas de traco, os
    'Erro'/'OK' soltos e as quebras de linha das janelas do FLEX."""
    texto = re.sub(r"-{3,}", "\n", str(erro))
    partes = [p.strip(" '\"") for p in re.split(r"[\r\n]+", texto)]
    partes = [p for p in partes if p and p.lower() not in ("erro", "ok")]
    resumo = " - ".join(partes).replace(": - ", ": ") or type(erro).__name__
    return resumo[:limite]


def _fechar_alerta_preso(driver) -> str | None:
    """O MHA as vezes abre um alert() nativo do navegador (fora do controle
    da Selenium) que a automacao nao esperava. Enquanto ele ficar na tela,
    QUALQUER comando seguinte no driver falha com UnexpectedAlertPresentException
    - sempre o MESMO erro, pra sempre, ate alguem fechar esse alert (e isso
    bloqueia os outros romaneios tambem, nao so o que disparou o alerta,
    porque o driver e compartilhado entre todos).

    Fecha ele (aceita, equivalente a clicar "OK") pra desbloquear o proximo
    ciclo, e devolve o texto dele (se conseguir ler) so pra aparecer no log
    e a gente entender o que o MHA estava reclamando.

    Le o texto e aceita em passos separados: mesmo se a leitura do texto
    falhar por algum motivo, ainda tenta aceitar (o importante e
    desbloquear o driver - o texto e so um bonus pro diagnostico)."""
    try:
        alerta = driver.switch_to.alert
    except Exception:
        return None
    try:
        texto = alerta.text
    except Exception:
        texto = None
    try:
        alerta.accept()
    except Exception:
        pass
    return texto


# Ultimo aviso/erro do MHA por romaneio (texto do pop-up, ex: "ORA-01830 ..."): vai pro
# motivo do e-mail quando o romaneio desiste, pra o faturamento/TI saberem o que o MHA disse.
_ultimo_aviso_mha: dict[int, str] = {}


def _tratar_falha_mha(info, erro, driver=None, etapa="MHA"):
    """Uma falha em um romaneio nao pode derrubar os outros. `etapa` so entra
    no motivo do e-mail, pra o faturamento saber onde o robo parou."""
    romaneio = info["romaneio"]
    if isinstance(erro, automacao_mha.RomaneioForaDaLista):
        db.marcar_saiu_do_mha(info["id"])
        print(
            f"[mha] ALERTA: romaneio {romaneio} nao esta mais na lista do MHA "
            "(caminhao ja saiu) - marcado como 'saiu_do_mha' e ignorado daqui pra frente"
        )
        return
    elif isinstance(erro, UnexpectedAlertPresentException) and driver is not None:
        texto_alerta = _fechar_alerta_preso(driver)
        if texto_alerta is None:
            # O proprio erro do Selenium costuma trazer o texto do pop-up.
            texto_alerta = getattr(erro, "alert_text", None) or str(erro)
        if "liberado" in str(texto_alerta).lower():
            # "Saida do deposito Liberado !" e um aviso de SUCESSO do proprio MHA,
            # nao um erro: fecha o pop-up e tenta de novo no proximo ciclo, sem
            # contar falha. So conta se se repetir demais (algo preso de verdade).
            avisos = _avisos_liberado.get(info["id"], 0) + 1
            _avisos_liberado[info["id"]] = avisos
            if avisos <= MAX_AVISOS_LIBERADO:
                return
        print(
            f"[mha] ALERTA: o MHA abriu um pop-up inesperado na etapa {etapa}, romaneio {romaneio} "
            f"(texto do alerta: {texto_alerta!r}) - fechei o pop-up"
        )
        _ultimo_aviso_mha[info["id"]] = " ".join(str(texto_alerta).split())[:200]
    else:
        print(f"[mha] ERRO na etapa {etapa}, romaneio {romaneio}: {erro!r}")
        _ultimo_aviso_mha[info["id"]] = _resumo_erro(erro)

    # Mesmo romaneio falhando ciclo apos ciclo nao pode ficar tentando pra
    # sempre (sem ninguem saber): depois de MAX_FALHAS_MHA seguidas vira
    # "faturar manualmente" e o faturamento e avisado por e-mail.
    global _falhas_no_ciclo
    _falhas_no_ciclo += 1
    falhas = _falhas_mha.get(info["id"], 0) + 1
    _falhas_mha[info["id"]] = falhas
    if falhas >= MAX_FALHAS_MHA:
        detalhe = _ultimo_aviso_mha.pop(info["id"], None)
        db.marcar_romaneio_precisa_manual(
            info["id"],
            f"Problema na etapa {etapa} (MHA): {falhas} falhas seguidas do robo"
            + (f" - o MHA respondeu: {detalhe}" if detalhe else "")
            + ". Conferir no MHA o que ja foi feito e concluir manualmente.",
        )
        print(
            f"[mha] Romaneio {romaneio}: {falhas} falhas seguidas no MHA - desisti, "
            "marcado pra faturar MANUALMENTE"
        )
    else:
        print(f"[mha] Romaneio {romaneio}: falha {falhas}/{MAX_FALHAS_MHA}, tenta de novo no proximo ciclo")


def etapa_verificar_liberacao(driver):
    # Nunca liberado no MHA depois do prazo: sai da fila (1 linha de log so).
    for abandonado in db.abandonar_pendentes_antigos():
        print(
            f"[liberacao] Romaneio {abandonado['romaneio']} nunca foi liberado no MHA em "
            f"{config.PRAZO_PENDENTE_LIBERACAO_HORAS:g}h - abandonado (status saiu_do_mha)"
        )

    for info in db.buscar_romaneios_aguardando_liberacao():
        fila_id, romaneio = info["id"], info["romaneio"]
        try:
            # PRIMEIRA coisa, antes de qualquer consulta ao MHA: romaneio com
            # carregamentos demais nao e feito pelo robo (so olha o banco, rapido).
            qtd_carregamentos = len(db.buscar_carregamentos_do_romaneio(fila_id))
            if qtd_carregamentos > config.MAX_CARREGAMENTOS_POR_ROMANEIO:
                motivo = (
                    f"Não realizado pelo robô porque o romaneio tem {qtd_carregamentos} carregamentos "
                    f"(o máximo é {config.MAX_CARREGAMENTOS_POR_ROMANEIO})"
                )
                db.marcar_ignorado_carregamentos_lojas(fila_id, None, motivo)
                print(f"[liberacao] Romaneio {romaneio} ignorado: {motivo}")
                continue

            placa = automacao_mha.verificar_liberacao_e_pegar_placa(driver, romaneio)

            if placa:
                # Placa TOP pode ser da unidade 001 (outro processo, nao e o
                # robo que fatura). Confere ANTES de marcar liberado: se a
                # leitura falhar, o romaneio continua 'pendente' e tenta de novo.
                if automacao_mha.placa_comeca_com_top(placa) and automacao_mha.romaneio_tem_unidade_001(driver, romaneio):
                    db.marcar_ignorado_unidade_001(fila_id, placa)
                    print(f"[liberacao] Romaneio {romaneio} (placa {placa}) e da unidade 001 - ignorado, nao e feito pelo robo")
                    continue
                # O banco recebe os carregamentos aos poucos (o n8n insere conforme o
                # ERP libera): no momento desta checagem ele pode ter so 1 ou 2 de 3.
                # O MHA, ao contrario, ja mostra TODAS as lojas do romaneio - por isso
                # o limite de carregamentos tambem e conferido por aqui.
                carregamentos = db.buscar_carregamentos_do_romaneio(fila_id)
                lojas = {
                    codigo.lstrip("0") or "0"
                    for codigo in automacao_mha.agentes_do_romaneio(driver, romaneio)
                }
                if len(lojas) > config.MAX_CARREGAMENTOS_POR_ROMANEIO:
                    motivo = (
                        f"Não realizado pelo robô porque o romaneio tem {len(lojas)} lojas no MHA "
                        f"(o máximo é {config.MAX_CARREGAMENTOS_POR_ROMANEIO} carregamentos)"
                    )
                    db.marcar_ignorado_carregamentos_lojas(fila_id, placa, motivo)
                    print(f"[liberacao] Romaneio {romaneio} (placa {placa}) ignorado: {motivo}")
                    continue
                # Com mais de 1 carregamento, o romaneio precisa ter o MESMO
                # numero de lojas (ex: 2 carregamentos = 2 lojas). Senao o robo
                # nao faz nada e o faturamento e avisado por e-mail.
                if len(carregamentos) > 1 and len(lojas) != len(carregamentos):
                    motivo = (
                        f"Não realizado pelo robô porque são {len(carregamentos)} carregamentos "
                        f"e {len(lojas)} loja(s) no romaneio"
                    )
                    db.marcar_ignorado_carregamentos_lojas(fila_id, placa, motivo)
                    print(f"[liberacao] Romaneio {romaneio} (placa {placa}) ignorado: {motivo}")
                    continue
                db.marcar_liberado(fila_id, placa)
                # Organizado por data (dia da liberacao) e depois por
                # placa+romaneio - sem isso, vira uma unica pasta com
                # centenas de subpastas misturadas depois de alguns meses.
                # A data fica fixa assim que a pasta e criada aqui, mesmo
                # que o romaneio demore dias pra fechar. So a parte
                # RELATIVA vai pro banco (ver nota no topo do arquivo).
                subcaminho = f"{date.today().isoformat()}/{placa}_{romaneio}"
                pasta = Path(config.PASTA_TRABALHO) / subcaminho
                pasta.mkdir(parents=True, exist_ok=True)
                db.definir_pasta_destino(fila_id, subcaminho)
                print(f"[liberacao] Romaneio {romaneio} liberado, placa {placa}")
            elif info["tentativas_liberacao"] >= MAX_TENTATIVAS_LIBERACAO:
                # Ja esgotou as tentativas "rapidas": segue so conferindo, sem
                # log (enchia). Passado o prazo, abandonar_pendentes_antigos tira da fila.
                pass
            else:
                db.incrementar_tentativa_liberacao(fila_id)
        except Exception as erro:
            _tratar_falha_mha(info, erro, driver, "LIBERACAO")


def etapa_gerar_documentos_mha(driver):
    for info in db.buscar_romaneios_liberados_pendentes("status_romaneio_doc"):
        try:
            pasta = _pasta_local(info)
            automacao_mha.gerar_pdf_romaneio(driver, info["romaneio"], pasta)
            db.marcar_status(info["id"], "status_romaneio_doc")
            _falhas_mha.pop(info["id"], None)
            print(f"[mha] Romaneio doc gerado para {info['romaneio']}")
        except Exception as erro:
            _tratar_falha_mha(info, erro, driver, "ROMANEIO")

    for info in db.buscar_romaneios_liberados_pendentes("status_vale_pallet"):
        try:
            pasta = _pasta_local(info)
            salvo = automacao_mha.gerar_pdf_vale_pallet(driver, info["romaneio"], pasta)
            if salvo is None:
                # Sem vale pallet nesse romaneio: normal, segue sem ele.
                db.marcar_sem_vale_pallet(info["id"])
            db.marcar_status(info["id"], "status_vale_pallet")
            _falhas_mha.pop(info["id"], None)
            if salvo is None:
                print(f"[mha] Romaneio {info['romaneio']} nao possui vale pallet - seguindo sem ele")
            else:
                print(f"[mha] Vale pallet gerado para {info['romaneio']}")
        except Exception as erro:
            _tratar_falha_mha(info, erro, driver, "VALE PALLET")


def _imprimir_com_tentativas(app, carregamento, pasta, quantidade_esperada):
    """Tenta a impressao (CTRL+I + salvar os PDFs) ate MAX_TENTATIVAS_IMPRESSAO
    vezes. Cada falha (ex: a janela de salvar nao apareceu) reabre o Flex do
    zero e refaz SO a impressao - nunca o Gravar.

    Retorna (app, impresso): `app` pode ser um objeto novo (Flex reaberto);
    `impresso` e False se todas as tentativas falharam."""
    import automacao_flex  # ver comentario la em cima dos imports do arquivo

    for tentativa in range(1, config.MAX_TENTATIVAS_IMPRESSAO + 1):
        try:
            # 1a tentativa espera 110s depois de confirmar as lojas; as
            # repeticoes (Flex ja reaberto e "aquecido") esperam so 10s.
            automacao_flex.imprimir_carregamento(
                app, carregamento, pasta, quantidade_esperada,
                espera_precaucao=110 if tentativa == 1 else 30,
                enter_extra=tentativa > 1,
            )
            return app, True
        except Exception as erro:
            print(
                f"[flex] Impressao do carregamento {carregamento} falhou "
                f"({tentativa}/{config.MAX_TENTATIVAS_IMPRESSAO}): {erro!r}"
            )
            # Reabre mesmo na ultima tentativa, pra deixar o Flex limpo pro proximo da fila.
            app = automacao_flex.reabrir_flex(app)
    return app, False


def _pedidos_fora_do_gravar(carregamento, pedidos):
    """Pedidos que entraram no banco depois do Gravar (carregamento ainda sendo
    carregado no ERP): o robo NAO os faturou. Ficam pendentes + manual, e o
    faturamento e avisado por e-mail."""
    db.marcar_pedidos_precisa_manual(
        [p["id"] for p in pedidos],
        f"{len(pedidos)} pedido(s) do carregamento {carregamento} chegaram depois que o robo ja tinha "
        "faturado o resto. Faturar esses pedidos manualmente.",
    )
    print(
        f"[flex] Carregamento {carregamento}: {len(pedidos)} pedido(s) chegaram depois do Gravar - "
        "nao faturados, marcados pra faturar MANUALMENTE"
    )


_aguardando_estabilidade: set[str] = set()


def _estourou_limite_de_carregamentos(info) -> bool:
    """O romaneio ficou com MAIS carregamentos que o limite (os pedidos chegam aos
    poucos no banco: na liberacao ele podia ter 2 e agora tem 3). Nesse caso o robo
    NAO faz mais nada nele - vira 'nao realizado pelo robo' e o faturamento e avisado.
    Devolve True se estourou."""
    qtd = len(db.buscar_carregamentos_do_romaneio(info["id"]))
    limite = config.MAX_CARREGAMENTOS_POR_ROMANEIO
    if qtd <= limite:
        return False
    ja_gravados = db.contar_carregamentos_gravados(info["id"])
    motivo = f"Não realizado pelo robô porque o romaneio tem {qtd} carregamentos (o máximo é {limite})"
    if ja_gravados:
        motivo += (
            f". O robô já tinha faturado {ja_gravados} carregamento(s) antes de perceber - conferir no FLEX "
            "o que já foi gerado e finalizar o restante manualmente"
        )
    db.marcar_ignorado_carregamentos_lojas(info["id"], info.get("placa"), motivo)
    print(f"[flex] Romaneio {info['romaneio']} ignorado: {motivo}")
    return True


def etapa_faturar(app):
    """Retorna o `app` do Flex a usar daqui pra frente - normalmente o
    mesmo que foi passado, mas pode ser um NOVO objeto se algum carregamento
    deu erro e precisou reabrir o Flex (ver automacao_flex.reabrir_flex)."""
    import automacao_flex  # ver comentario la em cima dos imports do arquivo

    for info in db.buscar_romaneios_prontos_para_faturar():
        # CAIXA do romaneio que acabou de ser faturado, ANTES de comecar este.
        app = _caixa_antes_do_proximo(app)
        if _estourou_limite_de_carregamentos(info):
            continue
        db.marcar_inicio_faturamento(info["id"])
        pedidos = db.buscar_pedidos_pendentes_de_faturamento(info["id"])

        # A tela do FLEX abre 1x por carregamento e fatura todos os pedidos
        # daquele carregamento juntos - por isso agrupamos antes de chamar.
        por_carregamento: dict[str, list[dict]] = {}
        for pedido in pedidos:
            por_carregamento.setdefault(pedido["carregamento"], []).append(pedido)

        for carregamento, pedidos_do_carregamento in por_carregamento.items():
            # Descartado (descartar.py) enquanto o robo trabalhava: larga o romaneio
            # aqui, antes de abrir o proximo carregamento no FLEX.
            if not db.romaneio_em_andamento(info["id"]):
                print(f"[flex] Romaneio {info['romaneio']} foi descartado/concluido - largando, sigo pro proximo")
                break
            # Chegou carregamento novo no banco enquanto o robo trabalhava e o romaneio
            # passou do limite? Para aqui (nao abre mais nenhum carregamento no FLEX).
            if _estourou_limite_de_carregamentos(info):
                break
            loja = pedidos_do_carregamento[0]["loja"]
            try:
                # So grava se esse carregamento AINDA NAO tiver sido gravado
                # antes (ver automacao_flex.gravar_carregamento) - essencial
                # numa recuperacao apos erro na impressao: sem essa checagem,
                # reabrir o Flex e tentar de novo geraria a mesma nota fiscal
                # 2x (o Gravar ja tinha dado certo, so a impressao falhou).
                ja_gravado = db.carregamento_esta_gravado(carregamento)
                if ja_gravado:
                    # Recuperacao: so valem os pedidos que o Gravar JA cobriu.
                    # Pedido que chegou no banco depois nao foi faturado.
                    novos = [p for p in pedidos_do_carregamento if p["status_gravado"] != "feito"]
                    pedidos_do_carregamento = [p for p in pedidos_do_carregamento if p["status_gravado"] == "feito"]
                    if novos:
                        _pedidos_fora_do_gravar(carregamento, novos)
                ids = [p["id"] for p in pedidos_do_carregamento]
                if not ids:
                    continue
                if not ja_gravado:
                    # Ainda esta chegando pedido nesse carregamento? Espera estabilizar:
                    # o banco e o FLEX podem estar com a mesma quantidade PARCIAL (o
                    # ERP ainda liberando) e a conferencia abaixo passaria mesmo assim.
                    minutos = db.minutos_desde_ultima_linha_do_carregamento(carregamento)
                    if minutos is not None and minutos < config.ESTABILIDADE_CARREGAMENTO_MINUTOS:
                        if carregamento not in _aguardando_estabilidade:
                            _aguardando_estabilidade.add(carregamento)
                            print(
                                f"[flex] Carregamento {carregamento}: chegou pedido novo ha {minutos:.1f} min - espero "
                                f"{config.ESTABILIDADE_CARREGAMENTO_MINUTOS:g} min sem pedido novo antes de faturar"
                            )
                        continue
                    _aguardando_estabilidade.discard(carregamento)
                    # O FLEX so vale se a tabela tiver a mesma quantidade de linhas
                    # que o banco (senao o carregamento ainda esta sendo carregado
                    # no ERP e o Gravar faturaria so uma parte). O banco e consultado
                    # na hora da conferencia (funcao), nao antes do preenchimento.
                    automacao_flex.gravar_carregamento(
                        app, loja, carregamento, len(ids),
                        quantidades_aceitas=lambda: (len(ids), db.contar_pedidos_do_carregamento(carregamento)),
                    )
                    db.marcar_pedidos_gravados(ids)
                app, impresso = _imprimir_com_tentativas(app, carregamento, _pasta_local(info), len(ids))
                if not impresso:
                    # A nota JA foi gerada no Flex (o Gravar deu certo) - so a
                    # impressao nao saiu. Nao adianta repetir mais: o
                    # faturamento imprime na mao.
                    db.marcar_carregamento_precisa_manual(
                        carregamento,
                        f"A nota do carregamento {carregamento} JA foi gerada no FLEX, mas a impressao (CTRL+I) "
                        f"falhou {config.MAX_TENTATIVAS_IMPRESSAO}x. Imprimir/salvar os PDFs manualmente.",
                    )
                    print(
                        f"[flex] Carregamento {carregamento}: impressao falhou "
                        f"{config.MAX_TENTATIVAS_IMPRESSAO}x - marcado pra faturar MANUALMENTE, seguindo pro proximo"
                    )
                    continue
                db.marcar_pedidos_faturados(ids)
                _conferencias_divergentes.pop(carregamento, None)
                print(f"[flex] Carregamento {carregamento} faturado ({len(ids)} pedido(s))")
                # Pedido que entrou no banco ENQUANTO o robo faturava (cerca de
                # minutos) nao foi faturado: nao pode ficar como 'feito'.
                atrasados = [
                    p for p in db.buscar_pedidos_pendentes_de_faturamento(info["id"])
                    if p["carregamento"] == carregamento and p["id"] not in ids
                ]
                if atrasados:
                    _pedidos_fora_do_gravar(carregamento, atrasados)
            except automacao_flex.CarregamentoIncompleto as erro:
                # Banco e FLEX divergem (o ERP ainda esta montando o carregamento):
                # NAO grava. Fecha e reabre o FLEX, e no proximo ciclo o banco e
                # consultado de novo. Depois de MAX_CONFERENCIAS_CARREGAMENTO
                # divergencias seguidas, manda pro faturamento fazer na mao.
                conferencias = _conferencias_divergentes.get(carregamento, 0) + 1
                _conferencias_divergentes[carregamento] = conferencias
                if conferencias >= MAX_CONFERENCIAS_CARREGAMENTO:
                    db.marcar_pedidos_precisa_manual(
                        [p["id"] for p in pedidos_do_carregamento],
                        f"O robo nao faturou: banco e FLEX continuaram com quantidades diferentes apos "
                        f"{conferencias} conferencias ({erro}). Faturar manualmente.",
                    )
                    _conferencias_divergentes.pop(carregamento, None)
                    print(
                        f"[flex] Carregamento {carregamento}: {erro} - divergente apos {conferencias} "
                        "conferencias, nao faturado, marcado pra faturar MANUALMENTE"
                    )
                else:
                    print(
                        f"[flex] Carregamento {carregamento}: {erro} - fecho o FLEX e confiro de novo "
                        f"({conferencias}/{MAX_CONFERENCIAS_CARREGAMENTO})"
                    )
                app = automacao_flex.reabrir_flex(app)
            except Exception as erro:
                falhas = db.registrar_falha_faturamento(carregamento)
                if falhas >= config.MAX_TENTATIVAS_FATURAMENTO:
                    db.marcar_carregamento_precisa_manual(
                        carregamento,
                        f"Erro no FLEX no carregamento {carregamento} ({falhas} tentativas). "
                        f"Ultimo erro: {_resumo_erro(erro)}. "
                        "Conferir no FLEX se a nota ja foi gerada antes de faturar.",
                    )
                    print(
                        f"[flex] ERRO no carregamento {carregamento}: {erro!r} - {falhas} falha(s), "
                        "desisti: marcado pra faturar MANUALMENTE, seguindo pro proximo"
                    )
                else:
                    print(
                        f"[flex] ERRO no carregamento {carregamento}: {erro!r} - falha {falhas}/"
                        f"{config.MAX_TENTATIVAS_FATURAMENTO}, tenta de novo no proximo ciclo"
                    )
                app = automacao_flex.reabrir_flex(app)
    return app


_falhas_caixa: dict[int, int] = {}


def descrever_pendencias_caixa(pendencias) -> str:
    """'loja 019: 1142399 x12, 1574140 x1; loja 201: ...' - pro motivo do e-mail."""
    return "; ".join(
        f"loja {p['loja']}: " + ", ".join(f"{i['codigo']} x{i['quantidade']:g}" for i in p["itens"])
        for p in pendencias
    )


def _caixa_para_manual(fila_id, causa, pendencias) -> None:
    """CAIXA com problema: NAO trava o romaneio. Marca caixa_manual (a etapa conta como
    feita, o IMPRIMIR.pdf sai sem a CAIXA) e o n8n avisa so a parte da CAIXA."""
    texto = f"Problema na etapa CAIXA (vale pallet, documento {config.CAIXA_DOCUMENTO} no FLEX): {causa}."
    if pendencias:
        texto += f" Pendências do vale pallet a lançar: {descrever_pendencias_caixa(pendencias)}."
    db.marcar_caixa_manual(fila_id, texto)


def _fazer_caixa_do_romaneio(app, info):
    """CAIXA de UM romaneio: le o vale pallet e, por loja com pendencia, lanca o
    documento 6372. Devolve o `app` (novo, se o FLEX precisou ser reaberto)."""
    import automacao_flex  # ver comentario la em cima dos imports do arquivo
    import caixa

    fila_id, romaneio = info["id"], info["romaneio"]
    pasta = _pasta_local(info)
    vale = pasta / "vale_pallet.pdf"

    if info.get("sem_vale_pallet"):
        db.marcar_status(fila_id, "status_caixa")
        print(f"[caixa] Romaneio {romaneio} nao possui vale pallet - nada a conferir")
        return app

    if not vale.exists():
        # Marcado como gerado, mas o arquivo nao esta na pasta: pede pro MHA gerar de
        # novo (mesma regra do arquivo final). Depois de algumas vezes, vira manual.
        tentativas = _refeitos_docs.get(fila_id, 0) + 1
        _refeitos_docs[fila_id] = tentativas
        if tentativas > MAX_REFAZER_DOCS_MHA:
            _caixa_para_manual(fila_id, f"o vale_pallet.pdf nao esta na pasta apos {MAX_REFAZER_DOCS_MHA} tentativas", [])
            print(f"[caixa] ERRO: vale pallet do romaneio {romaneio} continua faltando - marcado pra MANUAL")
        else:
            db.marcar_status(fila_id, "status_vale_pallet", "pendente")
            print(f"[caixa] Faltou o vale pallet do romaneio {romaneio} - peco pro MHA gerar de novo ({tentativas}/{MAX_REFAZER_DOCS_MHA})")
        return app

    try:
        lojas_lidas = pdf_utils.ler_vale_pallet(vale)
    except Exception as erro:
        falhas = _falhas_caixa.get(fila_id, 0) + 1
        _falhas_caixa[fila_id] = falhas
        print(f"[caixa] Nao consegui ler o vale pallet do romaneio {romaneio} ({falhas}/{config.MAX_TENTATIVAS_CAIXA}): {erro!r}")
        if falhas >= config.MAX_TENTATIVAS_CAIXA:
            _caixa_para_manual(fila_id, f"nao consegui ler o vale pallet ({_resumo_erro(erro)})", [])
        return app

    pendencias = [loja for loja in lojas_lidas if loja["itens"]]
    if not pendencias:
        db.marcar_status(fila_id, "status_caixa")
        print(f"[caixa] Romaneio {romaneio}: vale pallet sem pendencias - nada a lancar")
        return app

    estado = info.get("caixa_lojas") or {}

    def restantes():
        """Lojas cuja CAIXA ainda nao terminou (as 'impressa' ja estao feitas)."""
        return [p for p in pendencias if estado.get(p["loja"]) != "impressa"]

    for pendencia in pendencias:
        loja = pendencia["loja"]
        if estado.get(loja) == "impressa":
            continue
        if estado.get(loja) == "gravada":
            # Ja gravou no FLEX numa tentativa anterior e nao deu pra salvar o PDF: nunca
            # repete (criaria o documento 2x).
            _caixa_para_manual(fila_id, f"o documento da loja {loja} ja foi gravado no FLEX, mas o PDF nao foi salvo", restantes())
            print(f"[caixa] Romaneio {romaneio}: loja {loja} ja gravada sem PDF - marcado pra MANUAL")
            return app
        if not db.romaneio_em_andamento(fila_id):
            print(f"[caixa] Romaneio {romaneio} foi descartado/concluido - largando")
            return app
        try:
            caixa.lancar_caixa(
                app, loja, pendencia["itens"], romaneio, pasta,
                ao_gravar=lambda loja=loja: db.marcar_caixa_loja(fila_id, loja, "gravada"),
            )
            db.marcar_caixa_loja(fila_id, loja, "impressa")
            estado[loja] = "impressa"
            _falhas_caixa.pop(fila_id, None)
            print(f"[caixa] Romaneio {romaneio}: CAIXA da loja {loja} feita ({len(pendencia['itens'])} item(ns))")
        except caixa.CaixaJaGravada as erro:
            _caixa_para_manual(fila_id, str(erro), restantes())
            print(f"[caixa] ERRO no romaneio {romaneio}: {erro} - marcado pra MANUAL")
            return automacao_flex.reabrir_flex(app)
        except Exception as erro:
            falhas = _falhas_caixa.get(fila_id, 0) + 1
            _falhas_caixa[fila_id] = falhas
            print(f"[caixa] ERRO no romaneio {romaneio} (loja {loja}): {erro!r} - falha {falhas}/{config.MAX_TENTATIVAS_CAIXA}")
            if falhas >= config.MAX_TENTATIVAS_CAIXA:
                _caixa_para_manual(fila_id, f"erro no FLEX ({_resumo_erro(erro)})", restantes())
                print(f"[caixa] Romaneio {romaneio}: desisti da CAIXA - marcado pra MANUAL")
            # Nada foi gravado (senao seria CaixaJaGravada): FLEX limpo e tenta de novo.
            return automacao_flex.reabrir_flex(app)

    db.marcar_status(fila_id, "status_caixa")
    print(f"[caixa] Romaneio {romaneio}: CAIXA concluida")
    return app


def etapa_caixa(app):
    """CAIXA (conferencia do vale pallet no FLEX): roda logo DEPOIS do faturamento do
    romaneio e ANTES do proximo faturamento (ver _caixa_antes_do_proximo). Faz 1
    romaneio por chamada.

    Com CAIXA_ATIVA=false (padrao) so marca a etapa como feita e segue."""
    for info in db.buscar_romaneios_prontos_para_caixa():
        if not config.CAIXA_ATIVA:
            db.marcar_status(info["id"], "status_caixa")
            continue
        return _fazer_caixa_do_romaneio(app, info)
    return app


def _caixa_antes_do_proximo(app):
    """Roda a CAIXA de todo romaneio ja faturado ate cada um terminar (feita OU virou
    'CAIXA manual' depois das tentativas). So entao o FLEX parte pro proximo
    faturamento. Tentativas que falham sao refeitas na hora, ate o limite."""
    tentativas: dict[int, int] = {}
    while True:
        prontos = db.buscar_romaneios_prontos_para_caixa()
        if not prontos:
            return app
        fila_id = prontos[0]["id"]
        tentativas[fila_id] = tentativas.get(fila_id, 0) + 1
        if tentativas[fila_id] > config.MAX_TENTATIVAS_CAIXA + 2:
            # Rede de seguranca contra laco infinito (nao deveria acontecer).
            print(f"[caixa] Romaneio {prontos[0]['romaneio']}: sem progresso na CAIXA - sigo pro faturamento")
            return app
        app = etapa_caixa(app)


def etapa_listagem(driver):
    for info in db.buscar_romaneios_prontos_para_listagem():
        fila_id, romaneio = info["id"], info["romaneio"]
        # Espera de uma listagem que veio vazia (ver abaixo) - nao e sleep: os
        # outros romaneios seguem andando e este so e pulado ate dar a hora.
        if time.time() < _listagem_proxima_tentativa.get(fila_id, 0):
            continue
        try:
            pasta = _pasta_local(info)
            # A listagem e emitida 1x por loja (nao 1x pro romaneio
            # inteiro) - gera uma pra cada loja distinta que tem pedido
            # nesse romaneio, e so marca "feito" depois de gerar todas.
            vazias = []
            # Notas de tele-vendas (o robo nao fatura) saem sem NF na listagem - e normal.
            carrinhos_tele_vendas = db.buscar_carrinhos_tele_vendas(fila_id)
            for loja in db.buscar_lojas_do_romaneio(fila_id):
                arquivo = automacao_mha.gerar_pdf_listagem(driver, romaneio, loja, pasta)
                if not listagem_com_nota_fiscal(arquivo, carrinhos_tele_vendas):
                    vazias.append(str(loja).strip().zfill(3))

            if vazias:
                # O MHA ainda nao recebeu as faturas do FLEX: a coluna "Nota
                # Fiscal ERP" saiu vazia. Gera de novo daqui a pouco.
                tentativas = _listagens_vazias.get(fila_id, 0) + 1
                _listagens_vazias[fila_id] = tentativas
                if tentativas >= config.MAX_TENTATIVAS_LISTAGEM:
                    db.marcar_romaneio_precisa_manual(
                        fila_id,
                        f"Problema na etapa LISTAGEM (MHA): a coluna 'Nota Fiscal ERP' continuou vazia apos "
                        f"{tentativas} tentativas. O faturamento no FLEX deu certo - imprimir as notas e a "
                        "listagem manualmente e finalizar a saida no MHA.",
                    )
                    print(
                        f"[mha] ERRO: listagem do romaneio {romaneio} (loja(s) {', '.join(vazias)}) continua sem "
                        f"Nota Fiscal ERP apos {tentativas} tentativas - marcado pra faturar MANUALMENTE"
                    )
                else:
                    _listagem_proxima_tentativa[fila_id] = time.time() + config.ESPERA_ENTRE_TENTATIVAS_LISTAGEM
                    print(
                        f"[mha] Listagem do romaneio {romaneio} (loja(s) {', '.join(vazias)}) saiu sem Nota Fiscal ERP "
                        f"(MHA ainda sincronizando com o FLEX) - gero de novo em {config.ESPERA_ENTRE_TENTATIVAS_LISTAGEM}s "
                        f"({tentativas}/{config.MAX_TENTATIVAS_LISTAGEM})"
                    )
                continue

            db.marcar_status(fila_id, "status_listagem")
            _listagens_vazias.pop(fila_id, None)
            _listagem_proxima_tentativa.pop(fila_id, None)
            print(f"[mha] Listagem gerada para {romaneio}")
        except Exception as erro:
            _tratar_falha_mha(info, erro, driver, "LISTAGEM")


def etapa_montar_arquivo_final():
    for info in db.buscar_romaneios_prontos_para_arquivo_final():
        # Erro aqui (ex: disco cheio) so afeta ESTE romaneio: conta como falha
        # (apos MAX_FALHAS_MHA vira "faturar manualmente" + e-mail) e nao
        # derruba o resto do ciclo (outros romaneios, portaria...).
        try:
            _montar_arquivo_final_do_romaneio(info)
        except Exception as erro:
            _tratar_falha_mha(info, erro, etapa="ARQUIVO FINAL")


def _montar_arquivo_final_do_romaneio(info):
    pasta = _pasta_local(info)

    # As NFs em PDF sao salvas pelo automacao_flex.py dentro dessa mesma
    # pasta (um arquivo por nota, prefixo "nf_").
    notas_pdf = sorted(pasta.glob("nf_*.pdf"))
    if not notas_pdf:
        return  # notas ainda nao apareceram na pasta - tenta de novo no proximo ciclo

    # Uma listagem por loja (ver etapa_listagem) - junta todas as que
    # ja foram geradas pra esse romaneio.
    listagens_pdf = sorted(pasta.glob("listagem_*.pdf"))

    # Documentos do MHA que estao marcados como 'feito' mas NAO estao na
    # pasta (ex: o romaneio.pdf nao foi salvo): volta o status pra
    # 'pendente' pro MHA gerar de novo. Depois de algumas tentativas sem
    # sucesso, vira erro (faturamento avisado por e-mail).
    sem_vale = bool(info.get("sem_vale_pallet"))
    docs_obrigatorios = [("romaneio.pdf", "status_romaneio_doc")]
    if not sem_vale:  # romaneio sem vale pallet e normal: nao exige o arquivo
        docs_obrigatorios.append(("vale_pallet.pdf", "status_vale_pallet"))
    faltando = [
        (arquivo, coluna)
        for arquivo, coluna in docs_obrigatorios
        if not (pasta / arquivo).exists()
    ]
    if faltando:
        tentativas = _refeitos_docs.get(info["id"], 0) + 1
        _refeitos_docs[info["id"]] = tentativas
        nomes = ", ".join(a for a, _ in faltando)
        if tentativas > MAX_REFAZER_DOCS_MHA:
            db.marcar_romaneio_precisa_manual(
                info["id"],
                f"Problema na etapa ARQUIVO FINAL: {nomes} nao foi salvo na pasta apos "
                f"{MAX_REFAZER_DOCS_MHA} tentativas. Gerar o documento no MHA e imprimir manualmente.",
            )
            print(
                f"[pdf] ERRO: {nomes} do romaneio {info['romaneio']} continua faltando apos "
                f"{MAX_REFAZER_DOCS_MHA} tentativas - marcado pra faturar MANUALMENTE"
            )
        else:
            for _, coluna in faltando:
                db.marcar_status(info["id"], coluna, "pendente")
            print(
                f"[pdf] Faltou {nomes} do romaneio {info['romaneio']} - vou gerar de novo "
                f"({tentativas}/{MAX_REFAZER_DOCS_MHA})"
            )
        return

    arquivos_e_copias = [(nf, 1) for nf in notas_pdf]
    # 3 romaneios POR LOJA: 2 lojas = 6, 3 lojas = 9 (as lojas sao as mesmas da
    # listagem - ver etapa_listagem).
    lojas = {str(loja).strip().zfill(3) for loja in db.buscar_lojas_do_romaneio(info["id"])}
    copias_romaneio = COPIAS_ROMANEIO_POR_LOJA * max(1, len(lojas))
    arquivos_e_copias.append((pasta / "romaneio.pdf", copias_romaneio))
    if not sem_vale:
        arquivos_e_copias.append((pasta / "vale_pallet.pdf", 1))
    # CAIXA (conferencia do vale pallet): um documento por loja, impresso junto.
    arquivos_e_copias += [(caixa_pdf, 1) for caixa_pdf in sorted(pasta.glob("caixa_*.pdf"))]
    arquivos_e_copias += [(listagem, 2) for listagem in listagens_pdf]

    try:
        arquivo_final = montar_pdf_final(pasta, arquivos_e_copias)
    except FileNotFoundError as erro:
        print(f"[pdf] Ainda falta arquivo para {info['romaneio']}: {erro}")
        return

    # So o IMPRIMIR.pdf vai pra pasta "publica" (PASTA_COMPARTILHADA) -
    # os soltos ficam na pasta de trabalho. info["pasta_destino"] ja E
    # a parte relativa (<data>/<placa>_<romaneio>) - reaproveita ela
    # em vez de recalcular a data de hoje aqui, pra nao desencontrar
    # se isso rodar perto da meia-noite.
    pasta_publica = Path(config.PASTA_COMPARTILHADA) / info["pasta_destino"]
    pasta_publica.mkdir(parents=True, exist_ok=True)
    shutil.copy2(arquivo_final, pasta_publica / arquivo_final.name)

    db.marcar_status(info["id"], "status_arquivo_final")
    _falhas_mha.pop(info["id"], None)
    print(f"[pdf] Arquivo final montado e copiado pra {pasta_publica}")


def etapa_portaria(driver):
    for info in db.buscar_romaneios_prontos_para_portaria():
        try:
            automacao_mha.confirmar_saida_portaria(driver, info["placa"])
            db.marcar_status(info["id"], "status_portaria")
            _falhas_mha.pop(info["id"], None)
            print(f"[mha] Portaria confirmada para {info['romaneio']}")
        except UnexpectedAlertPresentException as erro:
            texto = _fechar_alerta_preso(driver) or getattr(erro, "alert_text", None) or str(erro)
            texto_norm = texto.lower()
            if "nenhum ve" in texto_norm and "pendente" in texto_norm:
                # A busca pela placa na Saida (Deposito) nao achou veiculo
                # pendente: o caminhao ja saiu (dado baixa na mao, ou uma
                # tentativa anterior ja salvou). Nao ha mais nada a fazer
                # na portaria - fecha o ciclo em vez de tentar pra sempre.
                db.marcar_status(info["id"], "status_portaria")
                _falhas_mha.pop(info["id"], None)
                print(
                    f"[mha] Portaria do romaneio {info['romaneio']}: o MHA nao tem mais veiculo pendente "
                    f"(placa {info['placa']}) - caminhao ja saiu, marcado como concluido"
                )
            else:
                _tratar_falha_mha(info, erro, driver, "PORTARIA")
        except Exception as erro:
            _tratar_falha_mha(info, erro, driver, "PORTARIA")


def executar_ciclo_mha(driver):
    """Tudo que usa o driver do MHA - roda em worker_mha.py (Linux/Docker)."""
    etapa_verificar_liberacao(driver)
    etapa_gerar_documentos_mha(driver)
    etapa_listagem(driver)
    etapa_montar_arquivo_final()
    etapa_portaria(driver)


def executar_ciclo_flex(app):
    """A unica etapa que usa o app do FLEX - roda em worker_flex.py (VM Windows).

    Retorna o `app` a usar no proximo ciclo (ver etapa_faturar). A CAIXA de um
    romaneio vem ANTES do proximo faturamento (tambem entre dois romaneios,
    dentro de etapa_faturar): o proximo so comeca quando a CAIXA anterior terminou ou
    virou 'CAIXA manual'."""
    app = _caixa_antes_do_proximo(app)
    app = etapa_faturar(app)
    return _caixa_antes_do_proximo(app)
