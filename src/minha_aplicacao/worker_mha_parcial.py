"""Worker parcial: só a parte do MHA (liberação + romaneio + vale pallet).

Fica em loop, de olho na tabela `fila_faturamento`, e age sozinho quando
encontra um romaneio novo - sem precisar digitar nada. E um "pedaco" do
orquestrador.py (que tambem faz FLEX, listagem e portaria - ainda nao
prontos); reaproveita as mesmas funcoes dele, entao nao e codigo
descartavel. Quando o FLEX estiver pronto, troca-se este script pelo
orquestrador.py completo.

Uso:
    python worker_mha_parcial.py
"""
import time

import automacao_mha
from orquestrador import etapa_gerar_documentos_mha, etapa_verificar_liberacao

INTERVALO_SEGUNDOS = 15  # mais curto que os 30s do orquestrador final, pra acompanhar melhor


def main() -> None:
    print("Abrindo o Chrome (visivel) e fazendo login no MHA...")
    driver = automacao_mha.criar_driver(headless=False)
    automacao_mha.fazer_login(driver)

    print(f"Worker rodando - verificando o banco a cada {INTERVALO_SEGUNDOS}s. Ctrl+C para parar.")
    try:
        while True:
            try:
                etapa_verificar_liberacao(driver)
                etapa_gerar_documentos_mha(driver)
            except Exception as erro:  # nao deixa o worker morrer por 1 erro
                print(f"[worker] Erro no ciclo: {erro!r}")
            time.sleep(INTERVALO_SEGUNDOS)
    except KeyboardInterrupt:
        print("Parando...")
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
