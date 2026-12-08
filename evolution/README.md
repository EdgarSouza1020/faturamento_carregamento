# Evolution API - avisos no WhatsApp (passo a passo para iniciantes)

## O que é isso e o que vamos fazer

O robô de faturamento já avisa por e-mail quando algo precisa ser finalizado
manualmente. Só que ninguém olha o e-mail na hora. A ideia é mandar também uma
mensagem num **grupo de WhatsApp**.

Para o robô conseguir mandar mensagem de WhatsApp, usamos a **Evolution API**: um
programa que roda no servidor, fica "logado" no WhatsApp de um chip e permite que o
n8n mande mensagens pedindo a ele por uma chamada de internet simples.

Importante saber:
- É uma solução **não oficial** do WhatsApp. Existe um risco pequeno de o número ser
  banido. Se isso acontecer, só troca o chip, nada se perde. O e-mail continua
  funcionando como reserva.
- Para a Evolution ficar de pé, precisamos de 3 programas pequenos rodando em Docker:
  a própria Evolution, um banco de dados (Postgres) e um cache (Redis). O arquivo
  `docker-compose.yml` desta pasta já sobe os três juntos, você não precisa montar nada.

## As etapas (visão geral)

1. Colocar esta pasta no servidor
2. Criar as senhas (chaves)
3. Ligar a Evolution
4. Conectar o chip (escanear um QR code, igual ao WhatsApp Web)
5. Descobrir o "endereço" do grupo
6. Mandar uma mensagem de teste
7. Ligar o n8n nela

Quando uma etapa der certo, siga para a próxima. Se travar, veja "Problemas comuns"
no final.

---

## Antes de começar: o que você precisa

- Acesso ao **servidor Linux** pelo terminal (SSH), o mesmo onde você roda o
  `bash redeploy_worker_mha.sh`.
- Um **celular com o chip** novo, com o WhatsApp (ou WhatsApp Business) instalado e
  ativado com esse número.
- O número do chip **adicionado ao grupo** do faturamento.

Confira se o Docker está instalado. No servidor, rode:

```bash
docker --version
docker compose version
```

Cada comando deve mostrar uma versão. Se o segundo disser "command not found", tente
`docker-compose --version`. Se for esse o caso, em todos os comandos abaixo troque
`docker compose` por `docker-compose`.

> Se aparecer "permission denied" em qualquer comando `docker`, coloque `sudo` na
> frente (por exemplo `sudo docker compose up -d`).

---

## Etapa 1: colocar esta pasta no servidor

Esta pasta (`evolution/`) já está no projeto. Para ela chegar ao servidor, você faz o
mesmo que faz para atualizar o worker: depois de fazer commit e push no seu
computador, no servidor entre na pasta do projeto e rode:

```bash
git pull
cd evolution
ls
```

O `ls` deve listar `docker-compose.yml`, `.env.example` e `README.md`. Se listar,
está certo. **A partir daqui, todos os comandos são executados dentro da pasta
`evolution`.**

---

## Etapa 2: criar as chaves (senhas)

A Evolution precisa de duas senhas: uma para proteger a API (quem tiver essa chave
consegue mandar mensagem pelo seu número) e outra para o banco dela.

**2.1** Crie o arquivo `.env` a partir do modelo:

```bash
cp .env.example .env
```

**2.2** Gere duas senhas aleatórias. Rode este comando **duas vezes**; cada vez ele
mostra uma sequência diferente de letras e números. Copie as duas:

```bash
openssl rand -hex 24
```

**2.3** Abra o arquivo para editar:

```bash
nano .env
```

Vão aparecer duas linhas:

```
EVOLUTION_API_KEY=troque-por-uma-chave-longa-e-aleatoria
EVOLUTION_DB_PASSWORD=troque-por-uma-senha-longa-e-aleatoria
```

Apague o texto depois do `=` e cole uma sequência em cada linha (uma diferente por
linha, sem espaços). Para salvar e sair do `nano`:
1. `Ctrl + O` e depois `Enter` (salva);
2. `Ctrl + X` (sai).

**2.4** Guarde a `EVOLUTION_API_KEY` em um lugar seguro (gerenciador de senhas).
Você vai usá-la nas etapas seguintes. Esse arquivo `.env` **não vai para o git**,
então a chave só existe no servidor.

---

## Etapa 3: ligar a Evolution

```bash
docker compose up -d
```

O que acontece: o Docker baixa as imagens (a primeira vez demora alguns minutos) e
liga os 3 programas em segundo plano. O `-d` significa "em segundo plano", você pode
fechar o terminal depois.

Confira se subiu:

```bash
docker compose ps
```

Você deve ver 3 linhas (`evolution-api`, `evolution-postgres`, `evolution-redis`)
com o estado **running** ou **Up**. Para ver o que a Evolution está escrevendo:

```bash
docker compose logs --tail 30 evolution-api
```

Se aparecer algo como "server started" ou "listening", está funcionando. Veja também
"Problemas comuns" se ela ficar reiniciando.

---

## Etapa 4: conectar o chip (QR code)

É o mesmo princípio do WhatsApp Web: o servidor mostra um QR code e você o lê com o
celular do chip.

### Jeito mais fácil: pela tela do navegador

A Evolution tem uma página de administração, mas ela só abre **de dentro do servidor**
(de propósito, por segurança). Para abri-la no seu computador, vamos fazer um "túnel":

**4.1** No **seu computador** (não no servidor), abra o PowerShell e rode (troque
`USUARIO` e `IP_DO_SERVIDOR` pelos dados que você usa para entrar no servidor):

```powershell
ssh -L 8085:127.0.0.1:8085 USUARIO@IP_DO_SERVIDOR
```

Entre com a senha, como de costume. **Deixe essa janela aberta** enquanto estiver
usando a página.

**4.2** No navegador do seu computador abra: `http://localhost:8085/manager`

**4.3** Se pedir uma chave de acesso, use a `EVOLUTION_API_KEY` da etapa 2.

**4.4** Clique para **criar uma instância** (é o "número de WhatsApp" que ela vai
controlar):
- Nome: `faturamento` (exatamente assim, minúsculas, sem espaço);
- Integração: **WHATSAPP-BAILEYS**.

**4.5** Vai aparecer um **QR code**. No celular do chip: abra o WhatsApp, toque em
**Aparelhos conectados** (no Android: menu ⋮ → Aparelhos conectados; no iPhone:
Configurações → Aparelhos conectados) → **Conectar um aparelho** e aponte para o QR.
O QR expira em cerca de 1 minuto. Se expirar, peça um novo na própria tela.

**4.6** Confirme que conectou. No **servidor**, dentro da pasta `evolution`, rode:

```bash
KEY=$(grep EVOLUTION_API_KEY .env | cut -d= -f2)
curl -s http://127.0.0.1:8085/instance/connectionState/faturamento -H "apikey: $KEY"
```

(A primeira linha só guarda sua chave numa variável chamada `KEY`, para você não ter
que digitá-la toda vez. Ela some quando você fecha o terminal; se fechar, rode essa
linha de novo.)

A resposta deve conter `"state":"open"`. **`open` quer dizer conectado.**

### Alternativa, sem navegador (só terminal)

Se o túnel não funcionar, peça a instância pelo terminal do servidor:

```bash
KEY=$(grep EVOLUTION_API_KEY .env | cut -d= -f2)
curl -s -X POST http://127.0.0.1:8085/instance/create \
  -H "apikey: $KEY" -H "Content-Type: application/json" \
  -d '{"instanceName":"faturamento","integration":"WHATSAPP-BAILEYS","qrcode":true}'
```

A resposta tem um texto longo no campo `base64` (a imagem do QR). É mais prático usar
o navegador, mas se precisar dessa saída me mande e eu ajudo.

---

## Etapa 5: descobrir o "endereço" do grupo

Cada grupo tem um identificador próprio, que termina em `@g.us`. O robô usa esse
identificador para saber para qual grupo mandar.

**Antes:** o número do chip tem que estar no grupo. Use o número normalmente por
alguns dias (converse no grupo) antes de automatizar: números novos que já começam
mandando mensagens de robô são os mais suscetíveis a bloqueio.

No servidor:

```bash
curl -s "http://127.0.0.1:8085/group/fetchAllGroups/faturamento?getParticipants=false" -H "apikey: $KEY"
```

A resposta é uma lista. Procure o grupo pelo nome (campo `subject`) e copie o campo
`id` dele, algo como `120363123456789012@g.us`. Anote.

---

## Etapa 6: mandar uma mensagem de teste

Troque `ID_DO_GRUPO@g.us` pelo identificador que você anotou:

```bash
curl -s -X POST http://127.0.0.1:8085/message/sendText/faturamento \
  -H "apikey: $KEY" -H "Content-Type: application/json" \
  -d '{"number":"ID_DO_GRUPO@g.us","text":"Teste do robô de faturamento"}'
```

A mensagem deve aparecer no grupo em poucos segundos, enviada pelo número do chip.
Se chegou, a parte difícil acabou.

---

## Etapa 7: ligar o n8n

O n8n e a Evolution precisam "se enxergar". Primeiro descubra como o n8n roda:

```bash
docker ps
```

- **Se o n8n aparece na lista** (é um container): rode o comando abaixo, trocando
  `NOME_DO_CONTAINER_DO_N8N` pelo nome que aparece na última coluna da linha do n8n.
  Isso conecta o n8n à rede da Evolution sem reiniciar nada:

  ```bash
  docker network connect evolution_net NOME_DO_CONTAINER_DO_N8N
  ```

  No n8n, o endereço será `http://evolution-api:8080/message/sendText/faturamento`.

- **Se o n8n NÃO aparece** (roda direto no servidor): o endereço será
  `http://127.0.0.1:8085/message/sendText/faturamento`.

Nos dois casos, a chave (`apikey`) vai num cabeçalho da chamada e deve ser guardada
como **credencial do n8n** (tipo "Header Auth"), nunca escrita dentro do fluxo.
Me diga qual dos dois é o seu caso e eu monto o fluxo.

---

## Problemas comuns

| Sintoma | O que fazer |
|---|---|
| `permission denied` ao usar docker | Coloque `sudo` na frente do comando. |
| `docker compose: command not found` | Tente `docker-compose` (com hífen). |
| `docker compose up -d` não baixa a imagem | A imagem oficial hoje é `evoapicloud/evolution-api` (a antiga `atendai/evolution-api` foi removida do Docker Hub). Confira no Docker Hub a versão estável mais recente e ajuste a linha `image:` do `docker-compose.yml`. |
| Container `evolution-api` fica reiniciando | `docker compose logs --tail 50 evolution-api` mostra o motivo. Verifique se o `.env` tem as duas linhas preenchidas, sem espaços. |
| Resposta `401` ou `Unauthorized` | A chave no `apikey` está errada. Rode de novo `KEY=$(grep EVOLUTION_API_KEY .env \| cut -d= -f2)` dentro da pasta `evolution`. |
| Porta 8085 já em uso | Troque `8085` por outra (ex. `8086`) na linha `ports:` do compose e nos comandos. |
| O QR code expirou | Peça outro QR na tela da instância. Ele dura cerca de 1 minuto. |
| Mensagem de teste não chega | Confira se `connectionState` está `open` e se o número do chip está mesmo no grupo. |

---

## Manutenção (depois que estiver funcionando)

- **A sessão cai de vez em quando** (celular sem internet por muito tempo, WhatsApp
  atualizado etc.). Quando acontecer, repita o QR da etapa 4. Por isso vamos criar um
  aviso por e-mail quando a conexão cair.
- **Chip pré-pago:** mantenha a recarga em dia. Se o número for cancelado por
  inatividade, o WhatsApp deixa de funcionar.
- **Segurança:** não abra a porta 8085 na internet nem compartilhe a `EVOLUTION_API_KEY`.
- **Parar tudo:** `docker compose down` (dentro da pasta `evolution`). Os dados ficam
  guardados, então ao subir de novo ele continua conectado.
