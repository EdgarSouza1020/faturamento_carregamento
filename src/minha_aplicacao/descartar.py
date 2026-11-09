"""Descarta romaneio(s) em andamento: os dois workers (MHA e FLEX) deixam de
pegar ele no proximo ciclo, sem precisar reiniciar nada.

So mexe no banco (via tunel SSH) - nao abre MHA, Chrome nem FLEX, entao roda
em qualquer maquina que tenha o codigo e o .env com acesso ao banco.

Uso:
    python descartar.py 180466
    python descartar.py 180466 180467
    docker exec worker-mha python descartar.py 180466     (no Linux/Docker)
"""
import sys

import db


def main(romaneios: list[str]) -> None:
    for romaneio in romaneios:
        afetados = db.descartar_romaneio(romaneio)
        if not afetados:
            print(f"Romaneio {romaneio}: nenhum em andamento com esse numero (ja concluido, descartado ou inexistente).")
        for linha in afetados:
            print(f"Romaneio {linha['romaneio']} (placa {linha['placa'] or '-'}) descartado - os workers vao ignora-lo.")
    print("Obs: se o Flex ja tinha gravado a nota desse romaneio, a impressao/portaria precisam ser feitas na mao.")


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("Uso: python descartar.py <romaneio> [<romaneio> ...]")
    main(sys.argv[1:])
