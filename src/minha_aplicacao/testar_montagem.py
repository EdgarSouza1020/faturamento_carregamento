"""Ferramenta de teste manual - junta os PDFs de um romaneio (ja gerados
pelas outras etapas) num unico IMPRIMIR.pdf, pra conferir a montagem final
sem esperar o orquestrador completo (que ainda nao esta pronto - ver
etapa_faturar em orquestrador.py).

Usa a mesma convencao de nomes que as outras ferramentas ja geram dentro de
data/saida/<placa>_<romaneio>/:
    romaneio.pdf, vale_pallet.pdf, listagem.pdf, nf_<carregamento>_NN.pdf

Uso:
    python testar_montagem.py <placa> <romaneio>

Ex: python testar_montagem.py OKE0123 179945
"""
import sys
from pathlib import Path

from pdf_utils import montar_pdf_final

PASTA_SAIDA = Path(__file__).resolve().parents[2] / "data" / "saida"


def main() -> None:
    if len(sys.argv) < 3:
        print("Uso: python testar_montagem.py <placa> <romaneio>")
        return
    placa, romaneio = sys.argv[1], sys.argv[2]
    pasta = PASTA_SAIDA / f"{placa}_{romaneio}"
    if not pasta.exists():
        print(f"Pasta nao encontrada: {pasta}")
        return

    notas_pdf = sorted(pasta.glob("nf_*.pdf"))
    if not notas_pdf:
        print(f"[AVISO] Nenhum PDF de nota (nf_*.pdf) encontrado em {pasta} - a montagem vai sem nota.")

    arquivos_e_copias = [(nf, 1) for nf in notas_pdf]
    arquivos_e_copias += [
        (pasta / "romaneio.pdf", 3),
        (pasta / "vale_pallet.pdf", 1),
        (pasta / "listagem.pdf", 2),
    ]

    try:
        caminho = montar_pdf_final(pasta, arquivos_e_copias)
    except FileNotFoundError as erro:
        print(f"Falta gerar algum PDF ainda: {erro}")
        return

    print(f"Pronto! Arquivo final: {caminho}")


if __name__ == "__main__":
    main()
