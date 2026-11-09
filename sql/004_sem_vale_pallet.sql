-- Rodar UMA VEZ no DBeaver (Alt+X), ANTES de subir o codigo novo.
-- Marca os romaneios que nao possuem vale pallet (normal em alguns
-- carregamentos): o arquivo final e montado sem ele e o e-mail de
-- "pronto para imprimir" mostra a observacao "Nao possui Vale pallet".
ALTER TABLE fila_romaneios
    ADD COLUMN IF NOT EXISTS sem_vale_pallet boolean NOT NULL DEFAULT false;
