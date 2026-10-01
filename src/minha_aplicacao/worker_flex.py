"""Worker do FLEX: fatura os carregamentos pendentes. Roda na VM Windows
dedicada ao FLEX.

Fica em loop, de olho na tabela `fila_romaneios`, e fatura sozinho
qualquer carregamento pronto (romaneio liberado no MHA, com pedido ainda
pendente de nota). Nao faz nada do MHA - isso e outro processo,
`worker_mha.py`, rodando no Linux/Docker; os dois so se falam atraves do
banco (nenhum chama o outro diretamente).

Por padrao ainda pede confirmacao (Enter) antes de cada Gravar - ver
CONFIRMAR_ANTES_DE_GRAVAR no .env. Antes de rodar isso sem ninguem
acompanhando (ex: via Agendador de Tarefas), mude pra "false".

Uso:
    python worker_flex.py
"""
import time

import automacao_flex
from orquestrador import executar_ciclo_flex

INTERVALO_SEGUNDOS = 30


def main() -> None:
    print("Abrindo o Flex e fazendo login...")
    app = automacao_flex.abrir_flex()
    automacao_flex.fazer_login(app)  # ja trata o aviso de e-mail/atualizacao

    print(f"Worker FLEX rodando - verificando o banco a cada {INTERVALO_SEGUNDOS}s. Ctrl+C para parar.")
    try:
        while True:
            try:
                app = executar_ciclo_flex(app)
            except Exception as erro:  # nao deixa o worker morrer por 1 erro
                print(f"[worker_flex] Erro no ciclo: {erro!r}")
            time.sleep(INTERVALO_SEGUNDOS)
    except KeyboardInterrupt:
        print("Parando...")
    finally:
        automacao_flex.fechar_flex(app)


if __name__ == "__main__":
    main()
