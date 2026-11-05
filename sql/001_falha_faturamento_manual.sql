-- Rodar UMA VEZ no banco de controle (DBeaver), ANTES de subir o codigo novo
-- do worker_flex - ele passa a usar estas colunas.
ALTER TABLE leitura_erp
    ADD COLUMN IF NOT EXISTS tentativas_faturamento integer NOT NULL DEFAULT 0,
    ADD COLUMN IF NOT EXISTS precisa_manual boolean NOT NULL DEFAULT false,
    ADD COLUMN IF NOT EXISTS notificado_manual boolean NOT NULL DEFAULT false;

ALTER TABLE fila_romaneios
    ADD COLUMN IF NOT EXISTS faturamento_iniciado_em timestamptz,
    ADD COLUMN IF NOT EXISTS notificado_atraso boolean NOT NULL DEFAULT false;

-- Aviso "novo carregamento iniciado" (e-mail de acompanhamento a cada inicio).
-- DEFAULT true nas linhas que ja existem, pra nao disparar e-mail dos antigos;
-- depois troca o default pra false (linhas novas nascem pendentes de aviso).
ALTER TABLE fila_romaneios
    ADD COLUMN IF NOT EXISTS notificado_inicio boolean NOT NULL DEFAULT true;
ALTER TABLE fila_romaneios
    ALTER COLUMN notificado_inicio SET DEFAULT false;


-- =========================================================================
-- CONSULTAS DO n8n (nao rodar aqui - copiar pros nos Postgres do n8n)
-- =========================================================================

-- ---- 1) Alerta imediato: carregamento que o faturamento precisa fazer na mao
-- 1 linha por carregamento ainda nao avisado. nota_ja_gerada = true significa
-- que o Gravar deu certo (a NF ja existe) e so faltou imprimir/salvar os PDFs.
--
-- SELECT f.placa, f.romaneio, p.carregamento,
--        bool_or(p.status_gravado = 'feito') AS nota_ja_gerada
-- FROM leitura_erp p
-- JOIN fila_romaneios f ON f.id = p.fila_id
-- WHERE p.precisa_manual AND NOT p.notificado_manual
-- GROUP BY f.placa, f.romaneio, p.carregamento;
--
-- Depois de mandar o e-mail:
-- UPDATE leitura_erp SET notificado_manual = true
-- WHERE carregamento = '{{ $json.carregamento }}';


-- ---- 2) Alerta de atraso: passou de 30 min desde que o FLEX COMECOU o romaneio
-- (faturamento_iniciado_em), sem concluir a portaria. Romaneio que ainda esta
-- na fila do FLEX tem faturamento_iniciado_em NULL e nao entra aqui. Os que
-- ja tem carregamento marcado como manual ja foram avisados no item 1.
--
-- SELECT f.id, f.placa, f.romaneio, f.faturamento_iniciado_em,
--        f.status_romaneio_doc, f.status_vale_pallet, f.status_listagem,
--        f.status_arquivo_final, f.status_portaria
-- FROM fila_romaneios f
-- WHERE f.status_portaria <> 'feito'
--   AND f.faturamento_iniciado_em < now() - interval '30 minutes'
--   AND NOT f.notificado_atraso
--   AND NOT EXISTS (
--       SELECT 1 FROM leitura_erp p WHERE p.fila_id = f.id AND p.precisa_manual
--   );
--
-- Depois de mandar o e-mail:
-- UPDATE fila_romaneios SET notificado_atraso = true WHERE id = {{ $json.id }};


-- ---- 3) Tabela de acompanhamento (e-mail periodico pro faturamento)
-- 1 linha por romaneio criado hoje, com a situacao em palavras. Mande como
-- tabela HTML (no n8n, um no Code percorre as linhas e monta o <table>).
--
-- SELECT f.placa, f.romaneio,
--        string_agg(DISTINCT p.carregamento::text, ', ') AS carregamentos,
--        CASE
--          WHEN f.status_liberacao = 'saiu_do_mha'      THEN 'Saiu do MHA (fazer manual)'
--          WHEN f.status_portaria = 'feito'             THEN 'Concluido'
--          WHEN bool_or(p.precisa_manual)               THEN 'FATURAR MANUALMENTE'
--          WHEN f.status_liberacao = 'pendente'         THEN 'Aguardando liberacao no MHA'
--          WHEN f.faturamento_iniciado_em IS NULL       THEN 'Na fila do FLEX'
--          WHEN f.faturamento_iniciado_em < now() - interval '30 minutes' THEN 'ATRASADO'
--          ELSE 'Em andamento'
--        END AS situacao,
--        to_char(f.faturamento_iniciado_em AT TIME ZONE 'America/Sao_Paulo', 'HH24:MI') AS inicio_flex,
--        to_char((f.atualizado_em AT TIME ZONE 'UTC') AT TIME ZONE 'America/Sao_Paulo', 'HH24:MI') AS ultima_atualizacao
-- FROM fila_romaneios f
-- LEFT JOIN leitura_erp p ON p.fila_id = f.id
-- WHERE f.criado_em >= date_trunc('day', now())
-- GROUP BY f.id
-- ORDER BY f.criado_em;
