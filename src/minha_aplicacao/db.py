"""Camada de acesso ao banco de controle (fila_romaneios), via tunel SSH.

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
            connect_timeout=20,  # sem isso, um tunel "morto" pode travar o worker pra sempre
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
# Cabecalho (fila_romaneios) - uma linha por romaneio (um caminhao)
# ---------------------------------------------------------------------------

def _recente(alias=""):
    """Condicao SQL: so romaneios 'recentes' (criado_em dentro de
    config.IDADE_MAXIMA_ROMANEIO_HORAS). Romaneio parado ha mais tempo que
    isso e ignorado por todas as etapas - ver nota em config.py. O valor
    vem do config (numero), nao de entrada externa."""
    prefixo = f"{alias}." if alias else ""
    horas = float(config.IDADE_MAXIMA_ROMANEIO_HORAS)
    return f"{prefixo}criado_em >= now() - interval '{horas} hours'"


def buscar_romaneios_aguardando_liberacao():
    """Romaneios que ainda nao tiveram a 'Saida Liberada' confirmada no MHA."""
    return _executar(
        f"""
        SELECT id, romaneio, tentativas_liberacao
        FROM fila_romaneios
        WHERE status_liberacao = 'pendente' AND {_recente()}
          AND NOT EXISTS (
              SELECT 1 FROM leitura_erp p WHERE p.fila_id = fila_romaneios.id AND p.precisa_manual
          )
        ORDER BY criado_em
        """,
        retornar=True,
    )


def abandonar_pendentes_antigos():
    """Romaneio 'pendente' ha mais de config.PRAZO_PENDENTE_LIBERACAO_HORAS
    (nunca foi liberado no MHA) sai da fila: vira 'saiu_do_mha'. Nao usa o
    filtro _recente de proposito - tem que pegar tambem os bem antigos.
    Devolve os romaneios abandonados."""
    horas = float(config.PRAZO_PENDENTE_LIBERACAO_HORAS)
    return _executar(
        f"""
        UPDATE fila_romaneios
        SET status_liberacao = 'saiu_do_mha', atualizado_em = now()
        WHERE status_liberacao = 'pendente'
          AND criado_em < now() - interval '{horas} hours'
        RETURNING id, romaneio
        """,
        retornar=True,
    )


def marcar_liberado(fila_id, placa):
    _executar(
        """
        UPDATE fila_romaneios
        SET status_liberacao = 'liberado', placa = %s, atualizado_em = now()
        WHERE id = %s AND status_liberacao = 'pendente'
        """,
        (placa, fila_id),
    )


def marcar_ignorado_unidade_001(fila_id, placa):
    """Placa TOP da unidade 001: nao e o robo que fatura. O romaneio sai da
    fila (nenhuma etapa seguinte pega ele) e o n8n so mostra a situacao no
    e-mail de acompanhamento."""
    _executar(
        """
        UPDATE fila_romaneios
        SET status_liberacao = 'ignorado_unidade_001', placa = %s, atualizado_em = now()
        WHERE id = %s
        """,
        (placa, fila_id),
    )


def buscar_carregamentos_do_romaneio(fila_id):
    """Carregamentos distintos (leitura_erp) desse romaneio."""
    linhas = _executar(
        "SELECT DISTINCT carregamento FROM leitura_erp WHERE fila_id = %s AND carregamento IS NOT NULL",
        (fila_id,),
        retornar=True,
    )
    return [str(linha["carregamento"]) for linha in linhas]


def marcar_ignorado_carregamentos_lojas(fila_id, placa, motivo):
    """Romaneio com mais de 1 carregamento e numero de lojas diferente do de
    carregamentos: o robo nao faz nada. O romaneio sai da fila e o n8n manda
    um e-mail avisando (notificado_ignorado = false) com o `motivo`."""
    _executar(
        """
        UPDATE fila_romaneios
        SET status_liberacao = 'ignorado_carregamentos_lojas', placa = %s, motivo_ignorado = %s,
            notificado_ignorado = false, atualizado_em = now()
        WHERE id = %s
        """,
        (placa, motivo, fila_id),
    )


def marcar_saiu_do_mha(fila_id):
    """O caminhao ja saiu da lista do MHA (processo feito na mao): nenhuma
    etapa seguinte deve mais tentar este romaneio."""
    _executar(
        "UPDATE fila_romaneios SET status_liberacao = 'saiu_do_mha', atualizado_em = now() WHERE id = %s",
        (fila_id,),
    )


def descartar_romaneio(romaneio):
    """Descarte manual (python worker_mha.py --descartar <romaneio>): tira o
    romaneio da fila de TODAS as etapas, MHA e FLEX (ambos so pegam
    status_liberacao = 'pendente'/'liberado'). Reaproveita 'saiu_do_mha', que
    o painel e o n8n ja tratam como "ignorar" (sem alerta de travado).

    So mexe em romaneio ainda em andamento (nao concluido na portaria).
    Devolve as linhas afetadas (vazio = nenhum romaneio em andamento com esse numero)."""
    return _executar(
        """
        UPDATE fila_romaneios
        SET status_liberacao = 'saiu_do_mha', atualizado_em = now()
        WHERE romaneio::text = %s
          AND status_liberacao IN ('pendente', 'liberado')
          AND status_portaria <> 'feito'
        RETURNING id, romaneio, placa
        """,
        (str(romaneio).strip(),),
        retornar=True,
    )


def romaneio_em_andamento(fila_id) -> bool:
    """False se o romaneio foi descartado/abandonado/concluido enquanto o worker
    trabalhava nele (ver descartar_romaneio). Consultado entre um carregamento e
    outro, pra o worker largar o romaneio sem esperar o proximo ciclo."""
    linhas = _executar(
        "SELECT 1 FROM fila_romaneios WHERE id = %s AND status_liberacao = 'liberado' AND status_portaria <> 'feito'",
        (fila_id,),
        retornar=True,
    )
    return bool(linhas)


def incrementar_tentativa_liberacao(fila_id):
    _executar(
        """
        UPDATE fila_romaneios
        SET tentativas_liberacao = tentativas_liberacao + 1, atualizado_em = now()
        WHERE id = %s
        """,
        (fila_id,),
    )


def incrementar_tentativa_nota(fila_id):
    _executar(
        """
        UPDATE fila_romaneios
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
    "status_caixa",
}


def marcar_status(fila_id, coluna, valor="feito"):
    """Atualiza uma coluna de status do cabecalho (ex: status_romaneio_doc)."""
    if coluna not in _COLUNAS_STATUS_PERMITIDAS:
        raise ValueError(f"Coluna de status nao permitida: {coluna}")

    _executar(
        f"UPDATE fila_romaneios SET {coluna} = %s, atualizado_em = now() WHERE id = %s",
        (valor, fila_id),
    )


def definir_pasta_destino(fila_id, caminho):
    _executar(
        "UPDATE fila_romaneios SET pasta_destino = %s, atualizado_em = now() WHERE id = %s",
        (caminho, fila_id),
    )


def marcar_notificado_portaria(fila_id):
    _executar(
        "UPDATE fila_romaneios SET notificado_portaria = true, atualizado_em = now() WHERE id = %s",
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
        FROM fila_romaneios
        WHERE status_liberacao = 'liberado' AND {status_coluna} = 'pendente'
          AND {_recente()}
          AND NOT EXISTS (
              SELECT 1 FROM leitura_erp p WHERE p.fila_id = fila_romaneios.id AND p.precisa_manual
          )
        ORDER BY atualizado_em
        """,
        retornar=True,
    )


def buscar_romaneios_prontos_para_faturar():
    """Romaneios liberados que tem pelo menos 1 pedido ainda pendente de fatura."""
    return _executar(
        f"""
        SELECT DISTINCT f.id, f.romaneio, f.placa, f.pasta_destino, f.criado_em
        FROM fila_romaneios f
        INNER JOIN leitura_erp p ON p.fila_id = f.id
        WHERE f.status_liberacao = 'liberado' AND p.status_faturamento = 'pendente'
          AND NOT p.precisa_manual AND p.faturar
          AND {_recente('f')}
        ORDER BY f.criado_em
        """,
        retornar=True,
    )


def existe_trabalho_do_flex_pendente():
    """True se ainda ha romaneio recebido que vai precisar do FLEX: ainda
    aguardando liberacao no MHA, ou liberado com nota por faturar. Usado pelo
    worker_flex pra, depois do fim do horario de recebimento, so encerrar
    quando tudo que ja entrou tiver sido faturado."""
    linhas = _executar(
        f"""
        SELECT 1
        FROM fila_romaneios f
        WHERE {_recente('f')}
          AND f.status_liberacao IN ('pendente', 'liberado')
          AND NOT EXISTS (SELECT 1 FROM leitura_erp m WHERE m.fila_id = f.id AND m.precisa_manual)
          AND (
              f.status_liberacao = 'pendente'
              OR f.status_caixa = 'pendente'
              OR EXISTS (
                  SELECT 1 FROM leitura_erp p
                  WHERE p.fila_id = f.id AND p.faturar AND p.status_faturamento <> 'feito'
              )
          )
        LIMIT 1
        """,
        retornar=True,
    )
    return bool(linhas)


def buscar_romaneios_prontos_para_listagem():
    """Romaneios com TODOS os pedidos ja faturados, mas listagem ainda pendente.
    Pedidos de tele-vendas (faturar = false) nao contam: o robo nunca fatura eles."""
    return _executar(
        f"""
        SELECT f.id, f.romaneio, f.placa, f.pasta_destino
        FROM fila_romaneios f
        WHERE f.status_liberacao = 'liberado'
          AND {_recente('f')}
          AND f.status_listagem = 'pendente'
          AND NOT EXISTS (
              SELECT 1 FROM leitura_erp m WHERE m.fila_id = f.id AND m.precisa_manual
          )
          AND NOT EXISTS (
              SELECT 1 FROM leitura_erp p
              WHERE p.fila_id = f.id AND p.status_faturamento <> 'feito' AND p.faturar
          )
        """,
        retornar=True,
    )


def buscar_romaneios_prontos_para_caixa():
    """Romaneios com TODOS os pedidos ja faturados, vale pallet ja gerado pelo MHA e
    a CAIXA ainda pendente (a CAIXA roda no FLEX, depois do faturamento, enquanto o MHA
    espera a listagem sincronizar)."""
    return _executar(
        f"""
        SELECT f.id, f.romaneio, f.placa, f.pasta_destino, f.sem_vale_pallet, f.caixa_lojas
        FROM fila_romaneios f
        WHERE f.status_liberacao = 'liberado'
          AND {_recente('f')}
          AND f.status_caixa = 'pendente'
          AND f.status_vale_pallet = 'feito'
          AND f.pasta_destino IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM leitura_erp m WHERE m.fila_id = f.id AND m.precisa_manual
          )
          AND NOT EXISTS (
              SELECT 1 FROM leitura_erp p
              WHERE p.fila_id = f.id AND p.status_faturamento <> 'feito' AND p.faturar
          )
        ORDER BY f.criado_em
        """,
        retornar=True,
    )


def marcar_caixa_loja(fila_id, loja, estado):
    """Andamento da CAIXA de uma loja do romaneio: 'gravada' (documento gravado no
    FLEX, PDF ainda nao salvo) ou 'impressa' (terminou). Guardado no banco pra nunca
    gravar o mesmo documento 2x, nem se o worker reiniciar."""
    _executar(
        """
        UPDATE fila_romaneios
        SET caixa_lojas = jsonb_set(COALESCE(caixa_lojas, '{}'::jsonb), ARRAY[%s], to_jsonb(%s::text)),
            atualizado_em = now()
        WHERE id = %s
        """,
        (str(loja), estado, fila_id),
    )


def buscar_romaneios_prontos_para_arquivo_final():
    """Docs do MHA + faturamento completos, faltando so montar o PDF unico."""
    return _executar(
        f"""
        SELECT id, romaneio, placa, pasta_destino, sem_vale_pallet
        FROM fila_romaneios
        WHERE status_liberacao = 'liberado'
          AND {_recente()}
          AND status_romaneio_doc = 'feito'
          AND status_vale_pallet = 'feito'
          AND status_listagem = 'feito'
          AND status_caixa = 'feito'
          AND status_arquivo_final = 'pendente'
          AND NOT EXISTS (
              SELECT 1 FROM leitura_erp p WHERE p.fila_id = fila_romaneios.id AND p.precisa_manual
          )
        """,
        retornar=True,
    )


def marcar_sem_vale_pallet(fila_id):
    """O romaneio nao tem vale pallet (comum em alguns carregamentos): segue
    sem ele, e o e-mail de 'pronto pra imprimir' mostra a observacao."""
    _executar(
        "UPDATE fila_romaneios SET sem_vale_pallet = true WHERE id = %s",
        (fila_id,),
    )


def marcar_romaneio_precisa_manual(fila_id, motivo=None):
    """Marca TODOS os pedidos do romaneio como 'precisa manual' (o n8n avisa o
    faturamento) - usado quando faltou um documento e nao conseguimos gerar.

    `motivo` aparece no e-mail: diz em que etapa parou e o que falta fazer."""
    _executar(
        "UPDATE leitura_erp SET precisa_manual = true, motivo_manual = COALESCE(%s, motivo_manual) WHERE fila_id = %s",
        (motivo, fila_id),
    )


def marcar_caixa_manual(fila_id, motivo):
    """A CAIXA deu problema e precisa ser feita na mao, MAS o fluxo nao para: a etapa
    conta como 'feito' (o arquivo final e montado sem a CAIXA) e o n8n avisa por
    e-mail/WhatsApp so a parte da CAIXA. Nao mexe em leitura_erp.precisa_manual
    (esse sim trava o romaneio)."""
    _executar(
        """
        UPDATE fila_romaneios
        SET caixa_manual = true, caixa_motivo = %s, notificado_caixa = false,
            status_caixa = 'feito', atualizado_em = now()
        WHERE id = %s
        """,
        (motivo, fila_id),
    )


def buscar_romaneios_prontos_para_portaria():
    """Arquivo final pronto, faltando so a exclusao da linha 'Saida Liberada'."""
    return _executar(
        f"""
        SELECT id, romaneio, placa, pasta_destino
        FROM fila_romaneios
        WHERE status_arquivo_final = 'feito' AND status_portaria = 'pendente'
          AND {_recente()}
          AND NOT EXISTS (
              SELECT 1 FROM leitura_erp p WHERE p.fila_id = fila_romaneios.id AND p.precisa_manual
          )
        """,
        retornar=True,
    )


def buscar_romaneios_prontos_para_notificar():
    return _executar(
        """
        SELECT id, romaneio, placa, pasta_destino
        FROM fila_romaneios
        WHERE status_portaria = 'feito' AND notificado_portaria = false
        """,
        retornar=True,
    )


# ---------------------------------------------------------------------------
# Itens (leitura_erp) - um pedido/carrinho por linha
# ---------------------------------------------------------------------------

def buscar_pasta_destino_do_carregamento(carregamento):
    """Pasta (<placa>_<romaneio>) onde o MHA salvou romaneio e vale pallet do
    romaneio que contem esse carregamento. None se nao achar."""
    linhas = _executar(
        """
        SELECT DISTINCT f.pasta_destino
        FROM fila_romaneios f
        INNER JOIN leitura_erp p ON p.fila_id = f.id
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
        "SELECT DISTINCT loja FROM leitura_erp WHERE fila_id = %s ORDER BY loja",
        (fila_id,),
        retornar=True,
    )
    return [linha["loja"] for linha in linhas]


def buscar_pedidos_pendentes_de_faturamento(fila_id):
    return _executar(
        """
        SELECT id, carregamento, pedido, unidade, especie, loja, status_gravado
        FROM leitura_erp
        WHERE fila_id = %s AND status_faturamento = 'pendente' AND NOT precisa_manual AND faturar
        ORDER BY carregamento, pedido
        """,
        (fila_id,),
        retornar=True,
    )


def contar_pedidos_do_carregamento(carregamento) -> int:
    """Todos os pedidos do carregamento no banco (inclusive tele-vendas)."""
    linhas = _executar(
        "SELECT count(*) AS total FROM leitura_erp WHERE carregamento = %s",
        (str(carregamento),),
        retornar=True,
    )
    return int(linhas[0]["total"])


def minutos_desde_ultima_linha_do_carregamento(carregamento):
    """Ha quantos minutos chegou o pedido MAIS RECENTE desse carregamento no banco
    (None se nao der pra saber). O n8n insere os pedidos aos poucos: enquanto ainda
    chega pedido novo, o carregamento pode estar incompleto. A idade e calculada no
    proprio banco (relogio unico); criado_em e guardado em UTC."""
    linhas = _executar(
        """
        SELECT CASE
                 WHEN pg_typeof(max(criado_em)) = 'timestamp without time zone'::regtype
                   THEN extract(epoch FROM ((now() AT TIME ZONE 'UTC') - max(criado_em)))
                 ELSE extract(epoch FROM (now() - max(criado_em)))
               END / 60.0 AS minutos
        FROM leitura_erp WHERE carregamento = %s
        """,
        (str(carregamento),),
        retornar=True,
    )
    minutos = linhas[0]["minutos"] if linhas else None
    return None if minutos is None else max(0.0, float(minutos))


def contar_carregamentos_gravados(fila_id) -> int:
    """Carregamentos desse romaneio que o robo JA gravou no FLEX (nota gerada)."""
    linhas = _executar(
        "SELECT count(DISTINCT carregamento) AS total FROM leitura_erp WHERE fila_id = %s AND status_gravado = 'feito'",
        (fila_id,),
        retornar=True,
    )
    return int(linhas[0]["total"])


def marcar_pedidos_gravados(ids):
    """Marca como gravados (nota gerada no Flex) SO os pedidos `ids` - os que o
    robo conhecia quando mandou o Gravar. Pedido que entrou no banco depois
    NAO foi faturado e nao pode ser marcado."""
    _executar(
        "UPDATE leitura_erp SET status_gravado = 'feito', atualizado_em = now() WHERE id = ANY(%s)",
        (list(ids),),
    )


def marcar_pedidos_faturados(ids):
    """Marca como faturados SO os pedidos `ids` (ver marcar_pedidos_gravados)."""
    _executar(
        "UPDATE leitura_erp SET status_faturamento = 'feito', atualizado_em = now() WHERE id = ANY(%s)",
        (list(ids),),
    )


def marcar_pedidos_precisa_manual(ids, motivo):
    """Pedidos que o robo NAO faturou (ex: chegaram no banco depois do Gravar):
    ficam pendentes + precisa_manual, e o n8n avisa por e-mail com o `motivo`."""
    _executar(
        """
        UPDATE leitura_erp
        SET precisa_manual = true, motivo_manual = %s, notificado_manual = false, atualizado_em = now()
        WHERE id = ANY(%s)
        """,
        (motivo, list(ids)),
    )


def buscar_carrinhos_tele_vendas(fila_id):
    """Carrinhos (coluna `pedido`) das notas de tele-vendas desse romaneio: o
    robo nao fatura (faturar = false), entao na listagem do MHA a coluna "Nota
    Fiscal ERP" deles fica vazia - e isso e normal."""
    linhas = _executar(
        "SELECT pedido FROM leitura_erp WHERE fila_id = %s AND NOT faturar",
        (fila_id,),
        retornar=True,
    )
    return [linha["pedido"] for linha in linhas]


def marcar_inicio_faturamento(fila_id):
    """Grava a hora em que o FLEX COMECOU a trabalhar nesse romaneio (so na
    primeira vez - tentativas seguintes nao zeram o relogio). E daqui que o
    n8n conta os 30 min do alerta de atraso, pra a espera na fila (o FLEX
    fatura um romaneio por vez) nao contar contra o prazo."""
    _executar(
        """
        UPDATE fila_romaneios
        SET faturamento_iniciado_em = now(), atualizado_em = now()
        WHERE id = %s AND faturamento_iniciado_em IS NULL
        """,
        (fila_id,),
    )


def registrar_falha_faturamento(carregamento) -> int:
    """Conta mais uma tentativa que falhou nesse carregamento e devolve o
    total de falhas ate agora."""
    linhas = _executar(
        """
        UPDATE leitura_erp
        SET tentativas_faturamento = tentativas_faturamento + 1, atualizado_em = now()
        WHERE carregamento = %s
        RETURNING tentativas_faturamento
        """,
        (str(carregamento),),
        retornar=True,
    )
    return max(linha["tentativas_faturamento"] for linha in linhas)


def marcar_carregamento_precisa_manual(carregamento, motivo=None):
    """Desiste desse carregamento: o worker para de tentar e segue pro proximo
    da fila. O status_faturamento continua 'pendente' de proposito - assim a
    listagem/arquivo final/portaria desse romaneio tambem NAO andam sozinhas
    (o faturamento termina tudo na mao). O n8n avisa por e-mail quem esta com
    precisa_manual = true e notificado_manual = false.

    `motivo` (aparece no e-mail e fica em leitura_erp.motivo_manual) diz por que o
    robo desistiu."""
    _executar(
        "UPDATE leitura_erp SET precisa_manual = true, motivo_manual = COALESCE(%s, motivo_manual), "
        "atualizado_em = now() WHERE carregamento = %s",
        (motivo, str(carregamento)),
    )


def marcar_pedido_faturado(pedido_id, nf_numero):
    _executar(
        """
        UPDATE leitura_erp
        SET status_faturamento = 'feito', nf_numero = %s, atualizado_em = now()
        WHERE id = %s
        """,
        (nf_numero, pedido_id),
    )


def carregamento_esta_gravado(carregamento) -> bool:
    """True se o Gravar (gera a nota fiscal de verdade no Flex) desse
    carregamento ja foi confirmado antes - mesmo que a impressao/salvamento
    das notas em PDF ainda nao tenha terminado.

    Usado pra NUNCA repetir o Gravar numa recuperacao de erro na impressao
    (ver orquestrador.etapa_faturar e automacao_flex.gravar_carregamento) -
    sem isso, reabrir o Flex e tentar de novo depois de 2 falhas na
    impressao geraria a mesma nota fiscal 2x.
    """
    linhas = _executar(
        "SELECT 1 FROM leitura_erp WHERE carregamento = %s AND status_gravado = 'feito' LIMIT 1",
        (str(carregamento),),
        retornar=True,
    )
    return bool(linhas)


def marcar_carregamento_gravado(carregamento):
    _executar(
        "UPDATE leitura_erp SET status_gravado = 'feito', atualizado_em = now() WHERE carregamento = %s",
        (str(carregamento),),
    )


def marcar_pedidos_do_carregamento_faturados(carregamento):
    """Marca TODOS os pedidos desse carregamento como faturados de uma vez.

    O Flex fatura o carregamento inteiro numa unica gravacao (nao pedido a
    pedido), entao nao temos o numero da NF de cada pedido individualmente -
    por isso `nf_numero` fica NULL aqui. Ver conversa sobre "caminho simples".
    """
    _executar(
        """
        UPDATE leitura_erp
        SET status_faturamento = 'feito', atualizado_em = now()
        WHERE carregamento = %s AND faturar
        """,
        (str(carregamento),),
    )


# ---------------------------------------------------------------------------
# Painel (dashboard.py) - consultas SOMENTE LEITURA, nenhum worker usa estas.
# ---------------------------------------------------------------------------

def buscar_romaneios_para_painel(data_inicio=None, data_fim=None):
    """Uma linha por romaneio, com todos os status + progresso de faturamento
    (pedidos ja faturados / total de pedidos), pro painel Streamlit.

    `data_inicio`/`data_fim` (datetime) filtram por `criado_em` quando
    informados - None em qualquer um dos dois significa "sem limite"
    naquele lado.
    """
    condicoes = []
    params = []
    if data_inicio is not None:
        condicoes.append("f.criado_em >= %s")
        params.append(data_inicio)
    if data_fim is not None:
        condicoes.append("f.criado_em < %s")
        params.append(data_fim)
    where = f"WHERE {' AND '.join(condicoes)}" if condicoes else ""

    return _executar(
        f"""
        SELECT
            f.id, f.romaneio, f.placa, f.criado_em, f.atualizado_em,
            f.status_liberacao, f.status_romaneio_doc, f.status_vale_pallet,
            f.status_listagem, f.status_arquivo_final, f.status_portaria,
            f.tentativas_liberacao,
            COUNT(p.id) FILTER (WHERE p.faturar) AS total_pedidos,
            COUNT(p.id) FILTER (WHERE p.faturar AND p.status_faturamento = 'feito') AS pedidos_faturados
        FROM fila_romaneios f
        LEFT JOIN leitura_erp p ON p.fila_id = f.id
        {where}
        GROUP BY f.id
        ORDER BY f.criado_em DESC
        """,
        params,
        retornar=True,
    )


def buscar_carregamentos_faturados_por_dia(data_inicio=None, data_fim=None):
    """Quantidade de carregamentos DISTINTOS faturados, agrupada por dia do
    faturamento (`atualizado_em` de leitura_erp) - base do grafico por
    dia/mes do painel. Mesma regra de `data_inicio`/`data_fim` que acima."""
    condicoes = ["status_faturamento = 'feito'", "faturar"]
    params = []
    if data_inicio is not None:
        condicoes.append("atualizado_em >= %s")
        params.append(data_inicio)
    if data_fim is not None:
        condicoes.append("atualizado_em < %s")
        params.append(data_fim)
    where = f"WHERE {' AND '.join(condicoes)}"

    return _executar(
        f"""
        SELECT date_trunc('day', atualizado_em)::date AS dia,
               COUNT(DISTINCT carregamento) AS qtd
        FROM leitura_erp
        {where}
        GROUP BY dia
        ORDER BY dia
        """,
        params,
        retornar=True,
    )
