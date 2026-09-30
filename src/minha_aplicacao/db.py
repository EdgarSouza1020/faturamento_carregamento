"""Camada de acesso ao banco de controle (fila_faturamento), via tunel SSH.

O Postgres do projeto (postgres-automacoes) so aceita conexao vinda do
proprio servidor Linux (por seguranca) - por isso, igual o DBeaver faz,
este modulo "entra" pelo SSH e conversa com o banco por dentro do tunel.
"""
from contextlib import contextmanager

import psycopg2
import psycopg2.extras
from sshtunnel import SSHTunnelForwarder

import config


@contextmanager
def _conexao():
    with SSHTunnelForwarder(
        (config.SSH_HOST, config.SSH_PORT),
        ssh_username=config.SSH_USER,
        ssh_password=config.SSH_PASSWORD,
        remote_bind_address=("127.0.0.1", config.DB_PORT_REMOTO),
    ) as tunel:
        conexao = psycopg2.connect(
            host="127.0.0.1",
            port=tunel.local_bind_port,
            dbname=config.DB_NAME,
            user=config.DB_USER,
            password=config.DB_PASSWORD,
        )
        try:
            yield conexao
        finally:
            conexao.close()


def _executar(query, params=None, retornar=False):
    with _conexao() as conexao:
        with conexao.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cursor:
            cursor.execute(query, params or ())
            resultado = cursor.fetchall() if retornar else None
            conexao.commit()
            return resultado


# ---------------------------------------------------------------------------
# Cabecalho (fila_faturamento) - uma linha por romaneio (um caminhao)
# ---------------------------------------------------------------------------

def buscar_romaneios_aguardando_liberacao():
    """Romaneios que ainda nao tiveram a 'Saida Liberada' confirmada no MHA."""
    return _executar(
        """
        SELECT id, romaneio, tentativas_liberacao
        FROM fila_faturamento
        WHERE status_liberacao = 'pendente'
        ORDER BY criado_em
        """,
        retornar=True,
    )


def marcar_liberado(fila_id, placa):
    _executar(
        """
        UPDATE fila_faturamento
        SET status_liberacao = 'liberado', placa = %s, atualizado_em = now()
        WHERE id = %s
        """,
        (placa, fila_id),
    )


def marcar_saiu_do_mha(fila_id):
    """O caminhao ja saiu da lista do MHA (processo feito na mao): nenhuma
    etapa seguinte deve mais tentar este romaneio."""
    _executar(
        "UPDATE fila_faturamento SET status_liberacao = 'saiu_do_mha', atualizado_em = now() WHERE id = %s",
        (fila_id,),
    )


def incrementar_tentativa_liberacao(fila_id):
    _executar(
        """
        UPDATE fila_faturamento
        SET tentativas_liberacao = tentativas_liberacao + 1, atualizado_em = now()
        WHERE id = %s
        """,
        (fila_id,),
    )


def incrementar_tentativa_nota(fila_id):
    _executar(
        """
        UPDATE fila_faturamento
        SET tentativas_nota = tentativas_nota + 1, atualizado_em = now()
        WHERE id = %s
        """,
        (fila_id,),
    )


_COLUNAS_STATUS_PERMITIDAS = {
    "status_romaneio_doc",
    "status_vale_pallet",
    "status_listagem",
    "status_portaria",
    "status_arquivo_final",
}


def marcar_status(fila_id, coluna, valor="feito"):
    """Atualiza uma coluna de status do cabecalho (ex: status_romaneio_doc)."""
    if coluna not in _COLUNAS_STATUS_PERMITIDAS:
        raise ValueError(f"Coluna de status nao permitida: {coluna}")

    _executar(
        f"UPDATE fila_faturamento SET {coluna} = %s, atualizado_em = now() WHERE id = %s",
        (valor, fila_id),
    )


def definir_pasta_destino(fila_id, caminho):
    _executar(
        "UPDATE fila_faturamento SET pasta_destino = %s, atualizado_em = now() WHERE id = %s",
        (caminho, fila_id),
    )


def marcar_notificado_portaria(fila_id):
    _executar(
        "UPDATE fila_faturamento SET notificado_portaria = true, atualizado_em = now() WHERE id = %s",
        (fila_id,),
    )


def buscar_romaneios_liberados_pendentes(status_coluna):
    """Romaneios ja liberados, com a coluna de status informada ainda pendente."""
    colunas_permitidas = {"status_romaneio_doc", "status_vale_pallet", "status_listagem"}
    if status_coluna not in colunas_permitidas:
        raise ValueError(f"Coluna nao permitida: {status_coluna}")

    return _executar(
        f"""
        SELECT id, romaneio, placa, pasta_destino
        FROM fila_faturamento
        WHERE status_liberacao = 'liberado' AND {status_coluna} = 'pendente'
        ORDER BY atualizado_em
        """,
        retornar=True,
    )


def buscar_romaneios_prontos_para_faturar():
    """Romaneios liberados que tem pelo menos 1 pedido ainda pendente de fatura."""
    return _executar(
        """
        SELECT DISTINCT f.id, f.romaneio, f.placa, f.pasta_destino
        FROM fila_faturamento f
        INNER JOIN fila_faturamento_pedidos p ON p.fila_id = f.id
        WHERE f.status_liberacao = 'liberado' AND p.status_faturamento = 'pendente'
        """,
        retornar=True,
    )


def buscar_romaneios_prontos_para_listagem():
    """Romaneios com TODOS os pedidos ja faturados, mas listagem ainda pendente."""
    return _executar(
        """
        SELECT f.id, f.romaneio, f.placa, f.pasta_destino
        FROM fila_faturamento f
        WHERE f.status_liberacao = 'liberado'
          AND f.status_listagem = 'pendente'
          AND NOT EXISTS (
              SELECT 1 FROM fila_faturamento_pedidos p
              WHERE p.fila_id = f.id AND p.status_faturamento <> 'feito'
          )
        """,
        retornar=True,
    )


def buscar_romaneios_prontos_para_arquivo_final():
    """Docs do MHA + faturamento completos, faltando so montar o PDF unico."""
    return _executar(
        """
        SELECT id, romaneio, placa, pasta_destino
        FROM fila_faturamento
        WHERE status_liberacao = 'liberado'
          AND status_romaneio_doc = 'feito'
          AND status_vale_pallet = 'feito'
          AND status_listagem = 'feito'
          AND status_arquivo_final = 'pendente'
        """,
        retornar=True,
    )


def buscar_romaneios_prontos_para_portaria():
    """Arquivo final pronto, faltando so a exclusao da linha 'Saida Liberada'."""
    return _executar(
        """
        SELECT id, romaneio, placa, pasta_destino
        FROM fila_faturamento
        WHERE status_arquivo_final = 'feito' AND status_portaria = 'pendente'
        """,
        retornar=True,
    )


def buscar_romaneios_prontos_para_notificar():
    return _executar(
        """
        SELECT id, romaneio, placa, pasta_destino
        FROM fila_faturamento
        WHERE status_portaria = 'feito' AND notificado_portaria = false
        """,
        retornar=True,
    )


# ---------------------------------------------------------------------------
# Itens (fila_faturamento_pedidos) - um pedido/carrinho por linha
# ---------------------------------------------------------------------------

def buscar_pasta_destino_do_carregamento(carregamento):
    """Pasta (<placa>_<romaneio>) onde o MHA salvou romaneio e vale pallet do
    romaneio que contem esse carregamento. None se nao achar."""
    linhas = _executar(
        """
        SELECT DISTINCT f.pasta_destino
        FROM fila_faturamento f
        INNER JOIN fila_faturamento_pedidos p ON p.fila_id = f.id
        WHERE p.carregamento = %s AND f.pasta_destino IS NOT NULL
        """,
        (str(carregamento),),
        retornar=True,
    )
    return linhas[0]["pasta_destino"] if len(linhas) == 1 else None


def buscar_lojas_do_romaneio(fila_id):
    """Lojas distintas com pedidos nesse romaneio (a listagem do MHA e
    emitida uma vez por loja, nao uma vez so pro romaneio inteiro)."""
    linhas = _executar(
        "SELECT DISTINCT loja FROM fila_faturamento_pedidos WHERE fila_id = %s ORDER BY loja",
        (fila_id,),
        retornar=True,
    )
    return [linha["loja"] for linha in linhas]


def buscar_pedidos_pendentes_de_faturamento(fila_id):
    return _executar(
        """
        SELECT id, carregamento, pedido, unidade, especie, loja
        FROM fila_faturamento_pedidos
        WHERE fila_id = %s AND status_faturamento = 'pendente'
        ORDER BY carregamento, pedido
        """,
        (fila_id,),
        retornar=True,
    )


def marcar_pedido_faturado(pedido_id, nf_numero):
    _executar(
        """
        UPDATE fila_faturamento_pedidos
        SET status_faturamento = 'feito', nf_numero = %s, atualizado_em = now()
        WHERE id = %s
        """,
        (nf_numero, pedido_id),
    )


def marcar_pedidos_do_carregamento_faturados(carregamento):
    """Marca TODOS os pedidos desse carregamento como faturados de uma vez.

    O Flex fatura o carregamento inteiro numa unica gravacao (nao pedido a
    pedido), entao nao temos o numero da NF de cada pedido individualmente -
    por isso `nf_numero` fica NULL aqui. Ver conversa sobre "caminho simples".
    """
    _executar(
        """
        UPDATE fila_faturamento_pedidos
        SET status_faturamento = 'feito', atualizado_em = now()
        WHERE carregamento = %s
        """,
        (str(carregamento),),
    )
