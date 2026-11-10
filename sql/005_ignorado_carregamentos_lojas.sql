-- Rodar UMA VEZ no DBeaver (Alt+X), ANTES de subir o codigo novo.
-- Romaneio com mais de 1 carregamento precisa ter o mesmo numero de lojas.
-- Quando nao tem, o robo nao faz nada (status_liberacao =
-- 'ignorado_carregamentos_lojas') e o n8n avisa por e-mail, 1 vez.
ALTER TABLE fila_romaneios
    ADD COLUMN IF NOT EXISTS motivo_ignorado text;

-- DEFAULT true nas linhas que ja existem (nao dispara e-mail de antigos);
-- depois o default passa a false.
ALTER TABLE fila_romaneios
    ADD COLUMN IF NOT EXISTS notificado_ignorado boolean NOT NULL DEFAULT true;
ALTER TABLE fila_romaneios
    ALTER COLUMN notificado_ignorado SET DEFAULT false;
