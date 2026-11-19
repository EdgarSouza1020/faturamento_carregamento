#!/bin/bash
# Reconstroi e reinicia o container do worker_mha.py no servidor Linux, com
# o codigo mais recente do repositorio. "docker start" sozinho NAO pega
# codigo novo - precisa reconstruir a imagem (docker build) e recriar o
# container (docker rm + docker run) toda vez que algo em src/minha_aplicacao/
# ou nos arquivos deste worker mudar.
#
# Uso (na raiz do projeto, no servidor):
#   bash redeploy_worker_mha.sh
set -e

echo "==> git pull"
git pull

echo "==> docker build"
docker build -f Dockerfile.worker-mha -t worker-mha .

echo "==> removendo container antigo (se existir)"
docker rm -f worker-mha 2>/dev/null || true

echo "==> subindo container novo"
docker run -d --name worker-mha --restart unless-stopped \
    --log-opt max-size=10m --log-opt max-file=3 \
    --env-file .env \
    -e TZ=America/Sao_Paulo \
    -v /DKR/volumes/scripts/faturamento/central_de_negocios_faturamento_montado:/DKR/volumes/scripts/faturamento/central_de_negocios_faturamento_montado \
    worker-mha

echo "==> pronto. Acompanhe os logs com: docker logs -f worker-mha"
