"""Worker do MHA: liberacao, romaneio, vale pallet, listagem, arquivo final
e portaria - tudo que usa o Selenium do MHA. Roda no Linux/Docker.

Fica em loop, de olho na tabela `fila_romaneios`, e avanca sozinho cada
romaneio pelas etapas que dependem do MHA. A etapa de faturamento (FLEX)
NAO roda aqui - ela e outro processo, `worker_flex.py`, rodando numa VM
Windows dedicada; os dois so se falam atraves do banco (nenhum chama o
outro diretamente).

Uso:
    python worker_mha.py

Pra descartar um romaneio cancelado, ver descartar.py.
"""
import os
import threading
import time

import automacao_mha
from limpeza import limpar_pastas_antigas
from orquestrador import executar_ciclo_mha, pegar_e_zerar_falhas_do_ciclo

INTERVALO_SEGUNDOS = 30
CICLOS_COM_FALHA_PARA_RELOGIN = 3
INTERVALO_LIMPEZA_SEGUNDOS = 6 * 3600  # limpeza das pastas antigas (limpeza.py)


CHECAGEM_SESSAO_SEGUNDOS = 5 * 60      # confere (e mantem viva) a sessao do MHA
RELOGIN_FORCADO_SEGUNDOS = 60 * 60     # refaz o login do zero a cada 1h
LIMITE_TRAVADO_SEGUNDOS = 30 * 60  # sem fechar um ciclo por tanto tempo = travado
_ultimo_sinal_de_vida = time.time()


def _vigia_de_travamento() -> None:
    """Se o worker parar de rodar ciclos (travou em algo - Chrome, tunel SSH,
    banco - sem dar erro), derruba o processo. O Docker (--restart unless-stopped)
    sobe o container de novo sozinho, sem ninguem precisar reiniciar na mao."""
    while True:
        time.sleep(60)
        parado = time.time() - _ultimo_sinal_de_vida
        if parado > LIMITE_TRAVADO_SEGUNDOS:
            print(f"[worker_mha] TRAVADO ha {parado / 60:.0f} min sem concluir um ciclo - reiniciando o processo", flush=True)
            os._exit(1)


def main() -> None:
    threading.Thread(target=_vigia_de_travamento, daemon=True).start()
    print("Abrindo o Chrome e fazendo login no MHA...")
    driver = automacao_mha.criar_driver()
    automacao_mha.fazer_login(driver)

    print(f"Worker MHA rodando - verificando o banco a cada {INTERVALO_SEGUNDOS}s. Ctrl+C para parar.")
    ciclos_com_falha = 0
    proxima_limpeza = 0.0
    global _ultimo_sinal_de_vida
    # 1a checagem so daqui a 5 min: logo apos o login o MHA ainda esta logando.
    mha_fora = False
    proxima_checagem_sessao = time.time() + CHECAGEM_SESSAO_SEGUNDOS
    proximo_relogin_forcado = time.time() + RELOGIN_FORCADO_SEGUNDOS
    try:
        while True:
            _ultimo_sinal_de_vida = time.time()

            # MHA fora do ar: nao roda o ciclo. Senao cada ciclo conta como falha
            # dos romaneios e, em ~3 min, eles viram "faturar manualmente" sem
            # culpa. Quando o site volta, a sessao antiga morreu: refaz o login.
            if not automacao_mha.mha_no_ar():
                if not mha_fora:
                    print("[worker_mha] MHA FORA DO AR - ciclos pausados ate o site voltar (nenhum romaneio e penalizado)")
                    mha_fora = True
                time.sleep(INTERVALO_SEGUNDOS)
                continue
            if mha_fora:
                print("[worker_mha] MHA voltou ao ar - refazendo o login...")
                mha_fora = False
                proxima_checagem_sessao = 0.0
                proximo_relogin_forcado = 0.0

            # A sessao do MHA expira por inatividade (principalmente de noite) e
            # o robo so ia perceber quando chegasse um romaneio. Entao: a cada
            # 5 min confere se continua logado (e isso ja mantem a sessao viva),
            # e a cada 1h refaz o login do zero de qualquer jeito.
            if time.time() >= proxima_checagem_sessao:
                proxima_checagem_sessao = time.time() + CHECAGEM_SESSAO_SEGUNDOS
                forcado = time.time() >= proximo_relogin_forcado
                if forcado or not automacao_mha.sessao_ativa(driver):
                    print("[worker_mha] " + ("Renovando o login..." if forcado else "Sessao do MHA caiu - refazendo o login..."))
                    try:
                        driver.quit()
                    except Exception:
                        pass
                    try:
                        driver = automacao_mha.criar_driver()
                        automacao_mha.fazer_login(driver)
                        print("[worker_mha] Login refeito.")
                        proximo_relogin_forcado = time.time() + RELOGIN_FORCADO_SEGUNDOS
                    except Exception as erro:
                        print(f"[worker_mha] Nao consegui refazer o login: {erro!r} - tento de novo em 1 min")
                        proxima_checagem_sessao = time.time() + 60
                        time.sleep(INTERVALO_SEGUNDOS)
                        continue

            if time.time() >= proxima_limpeza:
                limpar_pastas_antigas()
                proxima_limpeza = time.time() + INTERVALO_LIMPEZA_SEGUNDOS
            try:
                executar_ciclo_mha(driver)
            except Exception as erro:  # nao deixa o worker morrer por 1 erro
                print(f"[worker_mha] Erro no ciclo: {erro!r}")
                pegar_e_zerar_falhas_do_ciclo()
                ciclos_com_falha += 1
            else:
                ciclos_com_falha = ciclos_com_falha + 1 if pegar_e_zerar_falhas_do_ciclo() else 0

            # Varios ciclos seguidos com falha (ex: sessao do MHA expirada, que
            # gera pop-ups sem parar): refaz o login do zero.
            if ciclos_com_falha >= CICLOS_COM_FALHA_PARA_RELOGIN:
                print(f"[worker_mha] {ciclos_com_falha} ciclos seguidos com falha - refazendo o login no MHA...")
                try:
                    driver.quit()
                except Exception:
                    pass
                try:
                    driver = automacao_mha.criar_driver()
                    automacao_mha.fazer_login(driver)
                    print("[worker_mha] Login refeito.")
                except Exception as erro:
                    print(f"[worker_mha] Nao consegui refazer o login: {erro!r} - tento de novo no proximo ciclo")
                    time.sleep(INTERVALO_SEGUNDOS)
                    continue
                ciclos_com_falha = 0
            time.sleep(INTERVALO_SEGUNDOS)
    except KeyboardInterrupt:
        print("Parando...")
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
