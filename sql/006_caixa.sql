-- Rodar UMA VEZ no DBeaver (Alt+X), ANTES de subir o codigo novo (MHA e FLEX).
-- Etapa CAIXA: conferencia do vale pallet no FLEX (documento 6372), feita
-- depois do faturamento de cada romaneio. O arquivo final (IMPRIMIR.pdf) so e
-- montado quando status_caixa = 'feito'.

-- Romaneios que ja existem: DEFAULT 'feito' (nao entram na CAIXA);
-- depois o default passa a 'pendente' pros romaneios novos.
ALTER TABLE fila_romaneios
    ADD COLUMN IF NOT EXISTS status_caixa text NOT NULL DEFAULT 'feito';
ALTER TABLE fila_romaneios
    ALTER COLUMN status_caixa SET DEFAULT 'pendente';

-- Andamento por loja (um documento de CAIXA por loja): {"019": "gravada"} quando
-- o documento ja foi gravado no FLEX mas o PDF ainda nao foi salvo, e
-- {"019": "impressa"} quando tudo daquela loja terminou. Serve pra NUNCA gravar
-- o mesmo documento 2x numa nova tentativa.
ALTER TABLE fila_romaneios
    ADD COLUMN IF NOT EXISTS caixa_lojas jsonb NOT NULL DEFAULT '{}'::jsonb;
