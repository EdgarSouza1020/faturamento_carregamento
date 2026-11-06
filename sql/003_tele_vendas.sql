-- Rodar UMA VEZ no banco de controle (DBeaver), ANTES de subir o codigo novo do
-- worker_mha / worker_flex / dashboard - eles passam a usar estas colunas.
--
-- Notas de tele-vendas (pvec_dcto_codigo = '7068'): o robo NAO fatura, mas todo o
-- resto do processo (MHA, listagem, portaria) roda normal. O n8n grava essas
-- linhas com faturar = false; o e-mail de "Pronto para imprimir" avisa quais
-- notas precisam ser impressas manualmente.
ALTER TABLE leitura_erp
    ADD COLUMN IF NOT EXISTS faturar boolean NOT NULL DEFAULT true,
    ADD COLUMN IF NOT EXISTS numero_pedido text;  -- pvec_numero (numpedidod do ERP)

-- Observacao: o "carrinho" do ERP ja e a coluna leitura_erp.pedido.
