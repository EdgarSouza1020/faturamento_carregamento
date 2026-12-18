# Automação de Faturamento — Carregamentos

Automatiza o processo de um carregamento, desde a liberação no depósito (MHA) até a nota fiscal faturada (FLEX) e os documentos prontos para a portaria imprimir.

Antes de tudo: isso automatiza **cliques e teclas** em dois sistemas que não têm API (MHA é um site ASP.NET antigo; FLEX é um ERP desktop). Por isso boa parte do código parece "redundante" ou cheio de esperas — é assim mesmo que automação de tela funciona.

## Visão geral

Hoje, faturar um carregamento é um processo manual, repetido várias vezes por dia, passando por dois sistemas diferentes (MHA e FLEX) e terminando com a portaria imprimindo um monte de papel. Este projeto automatiza isso:

1. Um carregamento termina no ERP.
2. O **n8n** detecta isso (consulta SQL agendada) e registra no banco de controle.
3. Um **worker** fica de olho nesse banco e, sozinho, vai: conferir a liberação no MHA, gerar o romaneio e o vale pallet, faturar a nota no FLEX, gerar a listagem, montar um PDF único e por fim liberar a saída na portaria.
4. Ninguém precisa clicar em nada — só acompanhar.

## Arquitetura

```
   ERP (Postgres)                MHA (site)              FLEX (desktop)
        |                            ^                         ^
        | SQL agendado               | Selenium                | pywinauto
        v                            |                         |
      n8n  ---INSERT--->   banco de controle (Postgres)  <---UPDATE---
                             fila_romaneios + leitura_erp
                                   ^                  ^
                                   |                  |
                           worker_mha.py        worker_flex.py
                        (Linux/Docker, sempre)  (VM Windows dedicada)
```

Nenhuma dessas peças chama a outra diretamente. O **banco de controle é a única coisa que conecta tudo** — cada worker só fica perguntando "tem algo pronto pra mim?" a cada 30 segundos, e age quando a resposta é sim. Ver [`orquestrador.py`](src/minha_aplicacao/orquestrador.py) pra entender como isso é implementado.

Importante: **n8n não dispara nenhum script por HTTP.** O papel dele é só inserir a linha no banco quando detecta um carregamento pronto no ERP. Quem processa são os workers, rodando em loop contínuo, infinitamente, sozinhos.

### Por que duas máquinas diferentes

- **MHA** usa Selenium (fala com o Chrome por protocolo, não por tecla simulada) — roda bem headless, sem tela, no Linux/Docker, sem brigar com mais nada.
- **FLEX** usa pywinauto (`send_keys` — manda tecla pra janela em foco no Windows) — por isso **precisa de uma VM Windows dedicada só pra isso**: se outra automação (ou pessoa) usar o teclado ao mesmo tempo nessa sessão, as duas se atropelam. Ver a seção "Pendências" mais abaixo.

## Banco de dados: como a "fila" funciona

Não é uma fila de mensagens (tipo RabbitMQ) — é mais simples que isso: duas tabelas com **colunas de status**, e cada consulta só devolve uma linha quando a etapa anterior dela já está `'feito'`.

### `fila_romaneios` (cabeçalho — 1 linha por romaneio/caminhão)

| Coluna | O que é |
|---|---|
| `romaneio` | Número do romaneio (vem do n8n) |
| `placa` | Placa do caminhão — **só é descoberta no MHA**, fica `NULL` até lá |
| `pasta_destino` | Pasta de **trabalho** (`PASTA_TRABALHO/<data>/<placa>_<romaneio>`) onde os PDFs soltos desse romaneio são gerados — ver `PASTA_TRABALHO` abaixo |
| `status_liberacao` | `pendente` → `liberado` (ou `saiu_do_mha`, se o caminhão sumiu da lista antes de liberar) |
| `status_romaneio_doc` | romaneio.pdf gerado |
| `status_vale_pallet` | vale_pallet.pdf gerado |
| `status_listagem` | listagem(ns).pdf gerada(s) — só fica pronta depois que **todos** os pedidos desse romaneio estiverem faturados |
| `status_arquivo_final` | IMPRIMIR.pdf montado (junta tudo) |
| `status_portaria` | saída confirmada na portaria (ação real, sem volta fácil) |
| `tentativas_liberacao` | contador — gera um alerta se passar de 20 tentativas (~10min) sem liberar |

### `leitura_erp` (itens — 1 linha por pedido/carrinho)

Vem direto do n8n, que lê isso do ERP (consulta em `pedvendac`) — **não é alimentado pelo FLEX**. O FLEX só lê essas linhas pra saber o que faturar, e depois atualiza o status.

| Coluna | O que é |
|---|---|
| `fila_id` | liga com a linha correspondente em `fila_romaneios` |
| `carregamento` | um romaneio pode ter mais de um carregamento (lojas diferentes = carregamentos diferentes) |
| `pedido`, `unidade`, `especie` | dados do pedido, vindos do ERP |
| `loja` | define qual documento do FLEX usar (8030 ou 8050 — ver `config.documento_por_loja`) |
| `status_faturamento` | `pendente` → `feito` (marcado em lote por carregamento, não pedido a pedido — ver "Pendências") |

### Exemplo real de "trava" entre etapas

A consulta que libera a listagem (`db.buscar_romaneios_prontos_para_listagem`) só retorna a linha se **não sobrar nenhum pedido pendente** daquele romaneio:

```sql
WHERE f.status_liberacao = 'liberado'
  AND f.status_listagem = 'pendente'
  AND NOT EXISTS (
      SELECT 1 FROM leitura_erp p
      WHERE p.fila_id = f.id AND p.status_faturamento <> 'feito'
  )
```

Enquanto isso não for verdade, o `worker_mha.py` pergunta isso a cada 30s e recebe "nada pronto" — sem erro, sem travar, só espera.

## O fluxo, passo a passo

| # | Etapa | Quem faz | Onde no código |
|---|---|---|---|
| 1 | Detectar carregamento pronto no ERP | n8n | (fora deste repositório) |
| 2 | Conferir "Saída Liberada" no MHA e pegar a placa | `worker_mha.py` | `orquestrador.etapa_verificar_liberacao` |
| 3 | Gerar romaneio.pdf e vale_pallet.pdf | `worker_mha.py` | `orquestrador.etapa_gerar_documentos_mha` |
| 4 | Faturar cada carregamento (abre o FLEX, preenche, grava, imprime e salva as notas em PDF) | `worker_flex.py` | `orquestrador.etapa_faturar` |
| 4b | **CAIXA**: conferir o vale pallet no FLEX (documento 6372) — lança cada item com valor na coluna *Quantidade* e salva 1 PDF por loja. Roda logo depois do faturamento do romaneio e **antes do próximo faturamento**: o FLEX só parte pro próximo romaneio quando a CAIXA anterior terminou ou virou "CAIXA manual" (falha não trava: o `IMPRIMIR.pdf` sai sem ela e o n8n avisa por e-mail/WhatsApp) | `worker_flex.py` | `orquestrador.etapa_caixa` + `caixa.py` |
| 5 | Gerar a listagem (uma por loja do romaneio) | `worker_mha.py` | `orquestrador.etapa_listagem` |
| 6 | Montar o PDF único (`IMPRIMIR.pdf`: romaneio ×3 por loja, vale pallet ×1, CAIXA ×1 por loja, listagem ×2 cada, nota ×1 cada) — só quando a CAIXA terminou | `worker_mha.py` | `orquestrador.etapa_montar_arquivo_final` |
| 7 | Confirmar saída na portaria (fecha o ciclo no MHA) | `worker_mha.py` | `orquestrador.etapa_portaria` |

## Estrutura de arquivos

```
src/minha_aplicacao/
├── worker_mha.py          # RODA: ciclo completo do MHA (Linux/Docker)
├── worker_flex.py         # RODA: ciclo do FLEX (VM Windows dedicada)
├── orquestrador.py        # As etapas (biblioteca usada pelos 2 workers acima)
├── automacao_mha.py       # Selenium: login, romaneio, vale pallet, listagem, portaria
├── automacao_flex.py      # pywinauto: login, faturar, gravar, imprimir/salvar notas
├── db.py                  # Toda a leitura/escrita no banco de controle
├── config.py               # Variáveis de ambiente (.env) e constantes
├── pdf_utils.py            # Junta os PDFs num arquivo só (IMPRIMIR.pdf)
│
├── validar_mha.py          # Ferramenta manual: testa as etapas do MHA uma por uma
├── testar_flex.py          # Ferramenta manual: testa o fluxo completo do FLEX
├── testar_impressao.py     # Ferramenta manual: testa só a parte de imprimir/salvar notas
├── testar_montagem.py      # Ferramenta manual: testa só a montagem do PDF final
├── descobrir_grade.py      # Ferramenta de apoio: inspeciona a grade de pedidos no FLEX
├── descobrir_tela_documento.py  # Ferramenta de apoio: inspeciona campos de uma tela do FLEX
└── dashboard.py            # RODA: painel Streamlit (somente leitura, container próprio)
```

## Configuração (`.env`)

Fica na raiz do projeto. Principais variáveis:

| Variável | Pra que serve |
|---|---|
| `COMPANHIA_MHA`, `PLANTA_MHA`, `USUARIO_MHA`, `SENHA_MHA` | Login do robô no MHA |
| `LOGIN_FLEX`, `SENHA_FLEX` | Login do robô no FLEX |
| `SSH_HOST`, `SSH_USER`, `SSH_PASSWORD`, `DB_*` | Túnel SSH + acesso ao Postgres de controle |
| `PASTA_COMPARTILHADA` | Pasta **pública** — onde quem for imprimir olha. Só recebe o `IMPRIMIR.pdf` final de cada romaneio, organizado em `<data>/<placa>_<romaneio>/`. Precisa ser uma pasta de rede visível tanto pelo worker do MHA quanto pelo do FLEX |
| `PASTA_TRABALHO` | Calculada automaticamente (`<pasta-mãe da PASTA_COMPARTILHADA>/edgar/pasta_auxiliar`, não é variável de `.env`; ex: `X:\Central de Negocios\Faturamento\edgar\pasta_auxiliar`) — onde os arquivos **soltos** de cada romaneio (romaneio.pdf, vale_pallet.pdf, listagem_\*.pdf, nf_\*.pdf) ficam enquanto ele é processado. Fica fora da pasta de quem imprime. O caminho inteiro é criado com `mkdir(parents=True)` se não existir |
| `HEADLESS` | `true`/`false` — Chrome visível ou não (MHA) |
| `FATOR_ESPERA` | Multiplica todos os tempos de espera do FLEX — ajustar por máquina |
| `CAIXA_ATIVA` | `false` (padrão): o `worker_flex` só marca a CAIXA como feita e segue. `true` liga a etapa. **Só na máquina do FLEX.** Ligar depois de validar com `python testar_caixa.py` |
| `CAIXA_ESPERA_PRODUTO_FRIO_SEGUNDOS` / `_MAX_SEGUNDOS` | Espera pelo 1º produto da tela 6372 depois de cada login do FLEX (demora ~2 min): padrão 150 s e, se o FLEX seguir sem responder, até 240 s |
| `CAIXA_TECLAS_SAIR` | Teclas pra fechar a tela 6372 depois de salvar o PDF (padrão `%s,%s` = Alt+S duas vezes). **Conferir no teste** |
| `ESTABILIDADE_CARREGAMENTO_MINUTOS` | Só fatura um carregamento depois desse tempo sem chegar pedido novo no banco (padrão 3) — evita faturar só parte dele |
| `CONFIRMAR_ANTES_DE_GRAVAR` | `true` (padrão) pausa e pede Enter antes de Gravar no FLEX. Mudar pra `false` só quando estiver confiante o suficiente pra rodar sem ninguém olhando |

## Como rodar

**Produção (cada worker na sua máquina, rodando pra sempre):**
```
python worker_mha.py    # no Linux/Docker
python worker_flex.py   # na VM Windows dedicada
```

**Teste local (tudo numa máquina só, acompanhando de perto):** como as duas pontas não dependem uma da outra em tempo real (só do banco), dá pra alternar num terminal só:
1. `python worker_mha.py` até liberar + gerar romaneio/vale pallet → `Ctrl+C`
2. `python worker_flex.py` até faturar → `Ctrl+C`
3. `python worker_mha.py` de novo, até listagem + arquivo final + portaria

**Testar uma etapa isolada:** usar as ferramentas `validar_mha.py`, `testar_flex.py`, `testar_impressao.py`, `testar_montagem.py` (ver descrição de cada uma acima).

## Painel de acompanhamento (`dashboard.py`)

Um 3º container, separado dos dois workers, rodando no mesmo servidor Linux. É **só leitura** — consulta `fila_romaneios`/`leitura_erp` pelo mesmo túnel SSH que os workers usam (`db.py`), mas nunca escreve nada. Sai do ar sem afetar o fluxo de faturamento.

Mostra: quantos carregamentos foram faturados no período (com gráfico por dia/mês), quantos romaneios estão concluídos/em andamento, em que etapa cada romaneio está agora (tradução das colunas de status pra uma frase humana) e um alerta de "travado" pra romaneio sem nenhum avanço há mais de 2h. Atualiza sozinho a cada 30/60/120s (configurável na barra lateral).

```
docker build -f Dockerfile.dashboard -t dashboard-faturamento .
docker rm -f dashboard-faturamento 2>/dev/null
docker run -d --name dashboard-faturamento --restart unless-stopped \
    --env-file .env -p 8501:8501 dashboard-faturamento
```

Acessa em `http://<ip-do-servidor>:8501`. Mesmo redeploy dos workers vale aqui: depois de um `git pull`, precisa `docker build` de novo (não basta `docker start` — ver seção de workers).

## Pendências conhecidas

- **Pasta compartilhada:** já montada no servidor Linux via CIFS/SMB (`/DKR/volumes/scripts/faturamento/central_de_negocios_faturamento_montado/.../01_carregamento_mha`, registrada em `/etc/fstab` com `/etc/samba/credentials-faturamento`). Falta só a mesma pasta de rede ficar acessível também da futura VM do FLEX, pra `PASTA_COMPARTILHADA` apontar pro mesmo lugar dos dois lados.
- **VM dedicada do FLEX:** ainda não existe (infra confirmou que consegue criar). Até lá, o `worker_flex.py` só pode rodar manualmente, numa máquina com FLEX instalado.
- **`CONFIRMAR_ANTES_DE_GRAVAR`:** antes de rodar o `worker_flex.py` sem supervisão numa VM, mudar pra `false` no `.env` daquela máquina.
- **Rastreabilidade de NF por pedido:** o FLEX fatura um carregamento inteiro de uma vez (1 Gravar, N notas impressas em sequência). Hoje todos os pedidos de um carregamento são marcados como faturados juntos, sem gravar qual nota corresponde a qual pedido (`nf_numero` fica `NULL`). Se precisar dessa rastreabilidade no futuro, envolve ler o número da nota na tela do FLEX — ainda não investigado.
- **Nomes de tabela no n8n:** as tabelas foram renomeadas (`fila_faturamento` → `fila_romaneios`, `fila_faturamento_pedidos` → `leitura_erp`). O node Postgres do n8n que insere os dados precisa ser atualizado pra usar os nomes novos.
- **Notificação da portaria:** depois do `IMPRIMIR.pdf` pronto, falta o aviso (Teams/WhatsApp, via n8n) pra portaria saber que pode imprimir.
- **Painel sem login:** o `dashboard.py` não tem autenticação — qualquer pessoa na rede interna que souber o IP:porta consegue ver. Hoje isso é aceitável (dado interno, rede fechada), mas se o painel for exposto pra fora da rede da empresa, precisa de senha antes (Streamlit tem suporte nativo a partir de uma config simples, ou colocar atrás de um proxy com auth).

## Apêndice: lojas × documento do FLEX

Referência usada em `config.UNIDADES_DOC_8030` / `config.UNIDADES_DOC_8050` (`config.documento_por_loja`).

**Documento 8050:**

| Unidade | Loja |
|---|---|
| 007 | Bela Vista |
| 008 | Gtopinho |
| 009 | General Osorio |
| 010 | Gravatá |
| 011 | São Domingos |
| 012 | Piçarras |
| 013 | Penha |
| 014 | São Francisco Do Sul |
| 015 | Camboriú |
| 016 | Barra Velha |
| 017 | Rodeio |
| 018 | Camboriu Rio Pequeno |
| 019 | Fortaleza |
| 020 | Escola Agricola |
| 021 | Belchior Central |

**Documento 8030:**

| Unidade | Loja |
|---|---|
| 101 | Itoupava Central |
| 102 | Marg.Esq.Bnu |
| 103 | Tribess |
| 104 | Velha Central |
| 201 | Ibirama |
| 202 | Presidente Getúlio |
| 301 | Lontras |
| 401 | Rio Dos Cedros |
| 402 | Tapajos |
| 403 | Pomerode |
| 405 | Br 470 |
| 406 | Coloninha |
| 407 | Gaspar Centro |
| 410 | Santa Terezinha |
| 411 | Marg.Esq.Gaspar |
