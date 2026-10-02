"""Ferramenta de validacao manual (nao faz parte da automacao em si).

Deixa rodar as funcoes do MHA UMA DE CADA VEZ, num romaneio real, com o
Chrome visivel - pra acompanhar e comparar com o que a pessoa faz manualmente.
Os PDFs gerados vao para data/saida/<placa>_<romaneio>/.

Uso:
    python validar_mha.py <romaneio>

Ex: python validar_mha.py 179736
"""
import sys
from pathlib import Path

import automacao_mha as m

PASTA_SAIDA = Path(__file__).resolve().parents[2] / "data" / "saida"


def main() -> None:
    if len(sys.argv) < 2:
        print("Uso: python validar_mha.py <romaneio>")
        return
    romaneio = sys.argv[1]

    print("Abrindo o Chrome (visivel) e fazendo login no MHA...")
    driver = m.criar_driver(headless=False)
    m.fazer_login(driver)

    placa = None
    try:
        while True:
            print()
            print(f"Romaneio: {romaneio}  |  Placa: {placa or '(ainda nao verificada)'}")
            print("1 - Verificar liberacao e pegar placa")
            print("2 - Gerar romaneio.pdf")
            print("3 - Gerar vale_pallet.pdf")
            print("4 - Gerar listagem.pdf (so depois de faturar tudo no FLEX)")
            print("5 - Confirmar saida da portaria (ACAO REAL, sem volta facil)")
            print("0 - Sair")
            escolha = input("Escolha: ").strip()

            if escolha == "1":
                placa = m.verificar_liberacao_e_pegar_placa(driver, romaneio)
                print("Placa:", placa or "ainda nao esta 'Saida Liberada'")

            elif escolha in ("2", "3", "4"):
                if not placa:
                    print("Roda a opcao 1 primeiro pra confirmar a placa.")
                    continue
                pasta = PASTA_SAIDA / f"{placa}_{romaneio}"
                if escolha == "2":
                    pdf = m.gerar_pdf_romaneio(driver, romaneio, pasta)
                elif escolha == "3":
                    pdf = m.gerar_pdf_vale_pallet(driver, romaneio, pasta)
                else:
                    loja = input("Codigo da loja (Agente): ").strip()
                    pdf = m.gerar_pdf_listagem(driver, romaneio, loja, pasta)
                print("Salvo em:", pdf)

            elif escolha == "5":
                if not placa:
                    print("Roda a opcao 1 primeiro pra confirmar a placa.")
                    continue
                m.confirmar_saida_portaria(driver, placa, pedir_confirmacao=True)
                print("Saida da portaria confirmada.")

            elif escolha == "0":
                break
            else:
                print("Opcao invalida.")
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
