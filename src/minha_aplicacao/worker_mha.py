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
import time

import automacao_mha
from limpeza import limpar_pastas_antigas
from orquestrador import executar_ciclo_mha, pegar_e_zerar_falhas_do_ciclo

INTERVALO_SEGUNDOS = 30
CICLOS_COM_FALHA_PARA_RELOGIN = 3
INTERVALO_LIMPEZA_SEGUNDOS = 6 * 3600  # limpeza das pastas antigas (limpeza.py)


def main() -> None:
    print("Abrindo o Chrome e fazendo login no MHA...")
    driver = automacao_mha.criar_driver()
    automacao_mha.fazer_login(driver)

    print(f"Worker MHA rodando - verificando o banco a cada {INTERVALO_SEGUNDOS}s. Ctrl+C para parar.")
    ciclos_com_falha = 0
    proxima_limpeza = 0.0
    try:
        while True:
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
