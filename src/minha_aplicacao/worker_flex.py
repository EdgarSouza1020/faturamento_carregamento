"""Worker do FLEX: fatura os carregamentos pendentes. Roda de plantao,
24h, numa maquina dedicada ao FLEX (VM ou fisica - ver README).

Fica em loop, de olho na tabela `fila_romaneios`, e fatura sozinho
qualquer carregamento pronto (romaneio liberado no MHA, com pedido ainda
pendente de nota). Nao faz nada do MHA - isso e outro processo,
`worker_mha.py`, rodando no Linux/Docker; os dois so se falam atraves do
banco (nenhum chama o outro diretamente).

So fecha o Flex quando o worker for parar (Ctrl+C ou erro fatal) - entre
um carregamento e outro, o Flex fica aberto, logado, de plantao.

Por padrao ainda pede confirmacao (Enter) antes de cada Gravar - ver
CONFIRMAR_ANTES_DE_GRAVAR no .env. Antes de rodar isso sem ninguem
acompanhando (ex: via Agendador de Tarefas), mude pra "false".

Uso:
    python worker_flex.py
"""
import sys
import time
from datetime import datetime, time as hora

import win32api
import win32event
import winerror

import automacao_flex
import config
import db
from orquestrador import executar_ciclo_flex

INTERVALO_SEGUNDOS = 30

# Mutex do Windows (mesma ideia da TravaAutomacaoDesktop em
# automacao_flex.py, mas pra outro fim): garante que ninguem suba um
# segundo worker_flex.py sem querer (ex: durante testes) enquanto o de
# plantao ja esta rodando - os dois pegando o mesmo carregamento pendente
# faturaria ele 2x.
NOME_TRAVA_INSTANCIA_UNICA = r"Global\WorkerFlex_InstanciaUnica"


def _garantir_instancia_unica():
    """Se ja tiver outro worker_flex.py rodando, termina na hora sem fazer nada."""
    handle = win32event.CreateMutex(None, False, NOME_TRAVA_INSTANCIA_UNICA)
    if win32api.GetLastError() == winerror.ERROR_ALREADY_EXISTS:
        print("Ja existe um worker_flex.py rodando nessa maquina - saindo sem fazer nada.")
        sys.exit(0)
    return handle  # precisa ficar viva ate o processo terminar - nao fechar


def _fora_do_expediente() -> bool:
    """True depois do horario de fim (ou no domingo), se RESPEITAR_HORARIO."""
    if not config.RESPEITAR_HORARIO:
        return False
    agora = datetime.now()
    dia = agora.weekday()  # 0 = segunda ... 5 = sabado, 6 = domingo
    if dia == 6:
        return True
    h, m = map(int, (config.HORA_FIM_SABADO if dia == 5 else config.HORA_FIM_SEMANA).split(":"))
    return agora.time() >= hora(h, m)


def main() -> None:
    _trava_instancia = _garantir_instancia_unica()
    if _fora_do_expediente():
        print("Fora do expediente - nao vou abrir o Flex. Saindo.")
        return

    app = None
    try:
        # Abertura inicial: se falhar (Flex lento, login errado de primeira...),
        # tenta de novo em vez de o worker morrer e a maquina ficar parada.
        while app is None:
            print("Abrindo o Flex e fazendo login...")
            try:
                app = automacao_flex.abrir_flex()
                automacao_flex.fazer_login(app)  # ja trata o aviso de e-mail/atualizacao
            except Exception as erro:
                print(f"[worker_flex] Nao consegui abrir/logar no Flex: {erro!r} - tento de novo em {INTERVALO_SEGUNDOS}s")
                if app is not None:
                    automacao_flex.fechar_flex(app)
                app = None
                time.sleep(INTERVALO_SEGUNDOS)

        print(f"Worker FLEX de plantao - verificando o banco a cada {INTERVALO_SEGUNDOS}s. Ctrl+C para parar.")
        while True:
            try:
                # Passou do horario de recebimento: o n8n nao traz mais nada
                # novo, entao so termina o que ja entrou (inclusive o que ainda
                # espera liberacao no MHA) e encerra quando nao sobrar nada.
                if _fora_do_expediente() and not db.existe_trabalho_do_flex_pendente():
                    print("[worker_flex] Fora do horario e nada mais pendente pro FLEX - encerrando.")
                    break
                # Alguem fechou o Flex (ou ele caiu)? Reabre antes de qualquer
                # coisa, sem contar como falha de nenhum carregamento.
                if not automacao_flex.flex_esta_vivo(app):
                    print("[worker_flex] O Flex nao esta aberto (fechou ou caiu) - reabrindo...")
                    app = automacao_flex.reabrir_flex(app)
                app = executar_ciclo_flex(app)
            except Exception as erro:  # nao deixa o worker morrer por 1 erro
                print(f"[worker_flex] Erro no ciclo: {erro!r}")
            time.sleep(INTERVALO_SEGUNDOS)
    except KeyboardInterrupt:
        print("Parando...")
    finally:
        if app is not None:
            automacao_flex.fechar_flex(app)


if __name__ == "__main__":
    main()
