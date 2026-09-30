"""Worker do MHA: liberacao, romaneio, vale pallet, listagem, arquivo final
e portaria - tudo que usa o Selenium do MHA. Roda no Linux/Docker.

Fica em loop, de olho na tabela `fila_faturamento`, e avanca sozinho cada
romaneio pelas etapas que dependem do MHA. A etapa de faturamento (FLEX)
NAO roda aqui - ela e outro processo, `worker_flex.py`, rodando numa VM
Windows dedicada; os dois so se falam atraves do banco (nenhum chama o
outro diretamente).

Uso:
    python worker_mha.py
"""
import time

import automacao_mha
from orquestrador import executar_ciclo_mha

INTERVALO_SEGUNDOS = 30


def main() -> None:
    print("Abrindo o Chrome e fazendo login no MHA...")
    driver = automacao_mha.criar_driver()
    automacao_mha.fazer_login(driver)

    print(f"Worker MHA rodando - verificando o banco a cada {INTERVALO_SEGUNDOS}s. Ctrl+C para parar.")
    try:
        while True:
            try:
                executar_ciclo_mha(driver)
            except Exception as erro:  # nao deixa o worker morrer por 1 erro
                print(f"[worker_mha] Erro no ciclo: {erro!r}")
            time.sleep(INTERVALO_SEGUNDOS)
    except KeyboardInterrupt:
        print("Parando...")
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
