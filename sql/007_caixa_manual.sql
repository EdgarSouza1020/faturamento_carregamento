-- Rodar UMA VEZ no DBeaver (Alt+X), ANTES de subir o codigo novo (MHA e FLEX).
-- Problema na CAIXA NAO trava mais o fluxo: o romaneio segue (status_caixa = 'feito'),
-- o IMPRIMIR.pdf e montado sem a CAIXA e o n8n avisa (e-mail + WhatsApp) que so a
-- CAIXA precisa ser feita manualmente.
ALTER TABLE fila_romaneios
    ADD COLUMN IF NOT EXISTS caixa_manual boolean NOT NULL DEFAULT false;
ALTER TABLE fila_romaneios
    ADD COLUMN IF NOT EXISTS caixa_motivo text;
ALTER TABLE fila_romaneios
    ADD COLUMN IF NOT EXISTS notificado_caixa boolean NOT NULL DEFAULT false;
