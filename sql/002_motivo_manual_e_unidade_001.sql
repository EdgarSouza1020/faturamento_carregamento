-- Rodar UMA VEZ no banco de controle (DBeaver).
ALTER TABLE leitura_erp
    ADD COLUMN IF NOT EXISTS motivo_manual text;

-- O worker grava status_liberacao = 'ignorado_unidade_001' em placas TOP da
-- unidade 001 (a coluna nao tem CHECK/ENUM, entao nao precisa de ajuste).
--
-- Notas de tele-vendas (7068): ver 003_tele_vendas.sql.
