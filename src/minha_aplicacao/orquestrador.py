"""Orquestrador: liga banco (fila_faturamento) + MHA (Selenium) + FLEX (pywinauto).

Roda em loop continuo. A cada volta, verifica no banco o que esta pendente
e avanca cada romaneio para a proxima etapa quando possivel:

    1. liberacao       -> MHA: confere "Saida Liberada" e pega a placa
    2. docs MHA        -> MHA: gera romaneio.pdf e vale_pallet.pdf
    3. faturamento     -> FLEX: fatura cada pedido pendente (gera a NF)
    4. listagem        -> MHA: gera listagem.pdf (so depois de tudo faturado)
    5. arquivo final   -> junta NF(s) + romaneio + vale pallet + listagem num
                           unico PDF pronto pra portaria imprimir
    6. portaria        -> MHA: exclui a linha "Saida Liberada" (fecha o ciclo)
"""
import time
from pathlib import Path

import automacao_flex
import automacao_mha
import config
import db
from pdf_utils import montar_pdf_final

INTERVALO_LOOP_SEGUNDOS = 30
MAX_TENTATIVAS_LIBERACAO = 20  # ~10 min de tentativas, com loop de 30s


def _tratar_falha_mha(info, erro):
    """Uma falha em um romaneio nao pode derrubar os outros."""
    romaneio = info["romaneio"]
    if isinstance(erro, automacao_mha.RomaneioForaDaLista):
        db.marcar_saiu_do_mha(info["id"])
        print(
            f"[mha] ALERTA: romaneio {romaneio} nao esta mais na lista do MHA "
            "(caminhao ja saiu) - marcado como 'saiu_do_mha' e ignorado daqui pra frente"
        )
    else:
        print(f"[mha] ERRO no romaneio {romaneio}: {erro!r} - tenta de novo no proximo ciclo")


def etapa_verificar_liberacao(driver):
    for info in db.buscar_romaneios_aguardando_liberacao():
        fila_id, romaneio = info["id"], info["romaneio"]
        try:
            placa = automacao_mha.verificar_liberacao_e_pegar_placa(driver, romaneio)

            if placa:
                db.marcar_liberado(fila_id, placa)
                pasta = Path(config.PASTA_COMPARTILHADA) / f"{placa}_{romaneio}"
                pasta.mkdir(parents=True, exist_ok=True)
                db.definir_pasta_destino(fila_id, str(pasta))
                print(f"[liberacao] Romaneio {romaneio} liberado, placa {placa}")
            elif info["tentativas_liberacao"] >= MAX_TENTATIVAS_LIBERACAO:
                print(f"[liberacao] ALERTA: romaneio {romaneio} preso ha muito tempo aguardando liberacao")
            else:
                db.incrementar_tentativa_liberacao(fila_id)
        except Exception as erro:
            _tratar_falha_mha(info, erro)


def etapa_gerar_documentos_mha(driver):
    for info in db.buscar_romaneios_liberados_pendentes("status_romaneio_doc"):
        try:
            pasta = Path(info["pasta_destino"])
            automacao_mha.gerar_pdf_romaneio(driver, info["romaneio"], pasta)
            db.marcar_status(info["id"], "status_romaneio_doc")
            print(f"[mha] Romaneio doc gerado para {info['romaneio']}")
        except Exception as erro:
            _tratar_falha_mha(info, erro)

    for info in db.buscar_romaneios_liberados_pendentes("status_vale_pallet"):
        try:
            pasta = Path(info["pasta_destino"])
            automacao_mha.gerar_pdf_vale_pallet(driver, info["romaneio"], pasta)
            db.marcar_status(info["id"], "status_vale_pallet")
            print(f"[mha] Vale pallet gerado para {info['romaneio']}")
        except Exception as erro:
            _tratar_falha_mha(info, erro)


def etapa_faturar(app):
    for info in db.buscar_romaneios_prontos_para_faturar():
        pedidos = db.buscar_pedidos_pendentes_de_faturamento(info["id"])

        # A tela do FLEX abre 1x por carregamento e fatura todos os pedidos
        # daquele carregamento juntos - por isso agrupamos antes de chamar.
        por_carregamento: dict[str, list[dict]] = {}
        for pedido in pedidos:
            por_carregamento.setdefault(pedido["carregamento"], []).append(pedido)

        for carregamento, pedidos_do_carregamento in por_carregamento.items():
            notas = automacao_flex.faturar_carregamento(app, carregamento, pedidos_do_carregamento)
            for pedido in pedidos_do_carregamento:
                nf_numero = notas.get(pedido["pedido"])
                if nf_numero:
                    db.marcar_pedido_faturado(pedido["id"], nf_numero)
                    print(f"[flex] Pedido {pedido['pedido']} faturado, NF {nf_numero}")


def etapa_listagem(driver):
    for info in db.buscar_romaneios_prontos_para_listagem():
        try:
            pasta = Path(info["pasta_destino"])
            # A listagem e emitida 1x por loja (nao 1x pro romaneio
            # inteiro) - gera uma pra cada loja distinta que tem pedido
            # nesse romaneio, e so marca "feito" depois de gerar todas.
            for loja in db.buscar_lojas_do_romaneio(info["id"]):
                automacao_mha.gerar_pdf_listagem(driver, info["romaneio"], loja, pasta)
            db.marcar_status(info["id"], "status_listagem")
            print(f"[mha] Listagem gerada para {info['romaneio']}")
        except Exception as erro:
            _tratar_falha_mha(info, erro)


def etapa_montar_arquivo_final():
    for info in db.buscar_romaneios_prontos_para_arquivo_final():
        pasta = Path(info["pasta_destino"])

        # As NFs em PDF devem ser salvas pelo automacao_flex.py dentro dessa
        # mesma pasta (um arquivo por nota, prefixo "nf_"). Ainda em aberto:
        # como a NF sai em PDF (ver conversa sobre isso).
        notas_pdf = sorted(pasta.glob("nf_*.pdf"))
        if not notas_pdf:
            continue  # notas ainda nao apareceram na pasta - tenta de novo no proximo ciclo

        # Uma listagem por loja (ver etapa_listagem) - junta todas as que
        # ja foram geradas pra esse romaneio.
        listagens_pdf = sorted(pasta.glob("listagem_*.pdf"))

        arquivos_e_copias = [(nf, 1) for nf in notas_pdf]
        arquivos_e_copias += [
            (pasta / "romaneio.pdf", 3),
            (pasta / "vale_pallet.pdf", 1),
        ]
        arquivos_e_copias += [(listagem, 2) for listagem in listagens_pdf]

        try:
            montar_pdf_final(pasta, arquivos_e_copias)
        except FileNotFoundError as erro:
            print(f"[pdf] Ainda falta arquivo para {info['romaneio']}: {erro}")
            continue

        db.marcar_status(info["id"], "status_arquivo_final")
        print(f"[pdf] Arquivo final montado para {info['romaneio']}")


def etapa_portaria(driver):
    for info in db.buscar_romaneios_prontos_para_portaria():
        automacao_mha.confirmar_saida_portaria(driver, info["placa"])
        db.marcar_status(info["id"], "status_portaria")
        print(f"[mha] Portaria confirmada para {info['romaneio']}")


def executar_um_ciclo(driver, app):
    etapa_verificar_liberacao(driver)
    etapa_gerar_documentos_mha(driver)
    etapa_faturar(app)
    etapa_listagem(driver)
    etapa_montar_arquivo_final()
    etapa_portaria(driver)


def main():
    driver = automacao_mha.criar_driver()
    automacao_mha.fazer_login(driver)

    app = automacao_flex.abrir_flex()
    automacao_flex.fazer_login(app)  # ja trata o aviso de e-mail/atualizacao

    try:
        while True:
            try:
                executar_um_ciclo(driver, app)
            except Exception as erro:  # nao deixa o loop inteiro morrer por 1 erro
                print(f"[orquestrador] Erro no ciclo: {erro}")
            time.sleep(INTERVALO_LOOP_SEGUNDOS)
    finally:
        driver.quit()


if __name__ == "__main__":
    main()
