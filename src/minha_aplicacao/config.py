""" Bibiotecas """
import os
from dotenv import load_dotenv
import sys
from pathlib import Path

load_dotenv()

# =========================================================================
# Dados de Acesso MHA
# =========================================================================

COMPANHIA_MHA = os.environ.get("COMPANHIA_MHA")
PLANTA_MHA = os.environ.get("PLANTA_MHA")
USUARIO_MHA = os.environ.get("USUARIO_MHA")
SENHA_MHA = os.environ.get("SENHA_MHA")

HEADLESS = os.environ.get("HEADLESS", "false").strip().lower() in ("1", "true", "yes")


# =========================================================================
# Dados de Acesso FLEX
# =========================================================================
CAMINHO_EXECUTAVEL_FLEX = r"C:\ERP\ERP.exe"
LOGIN_FLEX = os.environ.get("LOGIN_FLEX")
SENHA_FLEX = os.environ.get("SENHA_FLEX")


# Pasta onde o programa realmente esta: a do .exe quando rodando empacotado
# (PyInstaller --onefile extrai pra uma pasta temporaria diferente a cada
# execucao - por isso NAO podemos usar __file__ aqui), ou a do proprio
# config.py quando rodando via "python main_abertura.py".
if getattr(sys, "frozen", False):
    DIRETORIO_BASE = Path(sys.executable).parent
else:
    DIRETORIO_BASE = Path(__file__).parent

load_dotenv(DIRETORIO_BASE / ".env")



# Multiplicador aplicado em cima de todos os tempos de espera do
# automacao_flex.py. Os tempos foram calibrados na maquina local (mais
# lenta); em maquinas mais rapidas (ex: servidor VNC), um valor menor
# (ex: 0.4) deixa a automacao mais rapida sem precisar reescrever nenhum
# tempo fixo no codigo - ajusta so no .env de cada maquina.
FATOR_ESPERA = float(os.environ.get("FATOR_ESPERA", "1.0"))

# Enquanto True, pausa e pede Enter no terminal antes do Gravar (gera a NF
# de verdade) - util enquanto estamos testando com carregamentos reais.
# Numa VM rodando sozinha, sem ninguem pra apertar Enter, isso trava pra
# sempre - quando estiver confiante o suficiente, muda pra "false" no .env
# da VM (nao precisa mexer em codigo).
CONFIRMAR_ANTES_DE_GRAVAR = os.environ.get("CONFIRMAR_ANTES_DE_GRAVAR", "true").strip().lower() in (
    "1", "true", "yes",
)

# Mesma ideia, pro "Salvar" da saida da portaria no MHA (fecha o ciclo do
# romaneio - acao real, sem volta facil).
CONFIRMAR_SAIDA_PORTARIA = os.environ.get("CONFIRMAR_SAIDA_PORTARIA", "true").strip().lower() in (
    "1", "true", "yes",
)

# Quantas vezes o worker tenta faturar o MESMO carregamento antes de desistir
# e marcar como "precisa de ajuda manual" (o pessoal do faturamento e avisado
# por e-mail, via n8n, e o worker segue pro proximo da fila).
MAX_TENTATIVAS_FATURAMENTO = int(os.environ.get("MAX_TENTATIVAS_FATURAMENTO", "2"))

# Tentativas SO da impressao (CTRL+I + salvar as notas em PDF) de um
# carregamento que ja foi gravado. Cada tentativa que falha reabre o Flex e
# refaz so a impressao (nunca o Gravar). Esgotadas, vai pra faturamento manual.
MAX_TENTATIVAS_IMPRESSAO = int(os.environ.get("MAX_TENTATIVAS_IMPRESSAO", "5"))

# Como o Gravar espera o Flex "processar" (ver automacao_flex._esperar_aviso):
#   "off"     - so o tempo fixo (comportamento antigo)
#   "observar"- espera o tempo fixo, mas registra no log a % de mudanca da
#               tela a cada verificacao e quando o aviso teria sido detectado
#               (serve pra calibrar o limiar antes de ligar de verdade)
#   "ligado"  - segue assim que a mudanca na tela passar do limiar
ESPERA_POR_IMAGEM = os.environ.get("ESPERA_POR_IMAGEM", "ligado").strip().lower()

# % minima de pixels da tela que precisam ter mudado (em relacao ao print
# tirado logo depois do Gravar) pra considerar que um aviso apareceu. A bolinha
# girando e uma mudanca minuscula; uma janela de aviso e bem maior.
LIMIAR_MUDANCA_TELA_PERCENT = float(os.environ.get("LIMIAR_MUDANCA_TELA_PERCENT", "1.0"))


# O carregamento chega no banco aos poucos (o n8n insere os pedidos conforme o ERP
# libera). So fatura quando NAO chegou pedido novo nesse carregamento ha pelo menos
# esse tempo - senao o Gravar fatura so uma parte e o resto fica pra tras.
ESTABILIDADE_CARREGAMENTO_MINUTOS = float(os.environ.get("ESTABILIDADE_CARREGAMENTO_MINUTOS", "3"))

# ---- Etapa CAIXA (conferencia do vale pallet no FLEX, documento 6372) ----
# DESLIGADA por padrao: com "false" o worker_flex so marca a etapa como feita e
# segue (nada muda no fluxo). Ligar so DEPOIS de validar com testar_caixa.py.
# Esse valor vale so na maquina do FLEX (o MHA nao precisa saber).
CAIXA_ATIVA = os.environ.get("CAIXA_ATIVA", "false").strip().lower() in ("1", "true", "yes")
CAIXA_DOCUMENTO = os.environ.get("CAIXA_DOCUMENTO", "6372")
# Falhas (antes do documento ser gravado) da CAIXA de um romaneio antes de desistir
# e mandar pra manual. Depois que o documento foi gravado nunca repete: vai direto
# pra manual (repetir criaria o documento 2x).
MAX_TENTATIVAS_CAIXA = int(os.environ.get("MAX_TENTATIVAS_CAIXA", "2"))
# Espera pro produto carregar depois do codigo + Enter na tela 6372. A 1a vez depois
# de cada login do FLEX demora ~2 min (as demais sao rapidas): na sessao "fria" espera
# o minimo FRIO e, se o FLEX ainda estiver sem responder, ate o MAX_FRIO.
# Enters extras (12s entre eles) se a janela de salvar o PDF da CAIXA nao aparecer.
CAIXA_ENTERS_EXTRAS = int(os.environ.get("CAIXA_ENTERS_EXTRAS", "4"))
CAIXA_ESPERA_PRODUTO_SEGUNDOS = int(os.environ.get("CAIXA_ESPERA_PRODUTO_SEGUNDOS", "5"))
CAIXA_ESPERA_PRODUTO_FRIO_SEGUNDOS = int(os.environ.get("CAIXA_ESPERA_PRODUTO_FRIO_SEGUNDOS", "90"))
CAIXA_ESPERA_PRODUTO_FRIO_MAX_SEGUNDOS = int(os.environ.get("CAIXA_ESPERA_PRODUTO_FRIO_MAX_SEGUNDOS", "240"))
# Teclas pra sair da tela 6372 depois de salvar o PDF (sintaxe do send_keys, separadas
# por virgula; espera 3s entre elas). Mesmo par de Alt+S usado ao fechar o documento de
# faturamento - CONFERIR no teste (testar_caixa.py), nao foi validado na tela real.
CAIXA_TECLAS_SAIR = os.environ.get("CAIXA_TECLAS_SAIR", "%s,%s")

# Listagem do MHA as vezes sai com a coluna "Nota Fiscal ERP" VAZIA: o FLEX ainda
# nao sincronizou a fatura com o MHA. Depois de gerar, o robo confere essa coluna
# (pdf_utils.listagem_com_nota_fiscal); se estiver vazia, espera e gera de novo -
# sem travar os outros romaneios. Esgotadas as tentativas, vai pra manual.
ESPERA_ENTRE_TENTATIVAS_LISTAGEM = int(os.environ.get("ESPERA_ENTRE_TENTATIVAS_LISTAGEM", "120"))
MAX_TENTATIVAS_LISTAGEM = int(os.environ.get("MAX_TENTATIVAS_LISTAGEM", "6"))


# Idade maxima (em horas, contada a partir de fila_romaneios.criado_em) pra um
# romaneio ainda ser trabalhado pelos workers. Passou disso, o robo IGNORA ele
# (nao tenta continuar nem recomecar) e so cuida dos romaneios recentes - assim
# sobra de dias atras nunca atrapalha o carregamento novo e ninguem precisa
# limpar o banco na mao. Nada e apagado/alterado no banco: so deixa de ser
# pego. Pra voltar a processar um antigo, aumenta o valor no .env (ou
# atualiza criado_em dele).
IDADE_MAXIMA_ROMANEIO_HORAS = float(os.environ.get("IDADE_MAXIMA_ROMANEIO_HORAS", "3"))

# Romaneio que continua 'pendente' (nunca foi liberado no MHA) por mais de N
# horas desde criado_em e abandonado: vira 'saiu_do_mha' (o mesmo status do
# descarte manual, que painel e n8n ja tratam como "ignorar"). Sem aviso por
# e-mail - e sobra de carregamento cancelado/antigo, nao falha do robo.
PRAZO_PENDENTE_LIBERACAO_HORAS = float(os.environ.get("PRAZO_PENDENTE_LIBERACAO_HORAS", "6"))

# Romaneio com MAIS carregamentos que isso nao e feito pelo robo (cada
# carregamento e faturado individualmente no FLEX - com dezenas, e inviavel). O
# romaneio e ignorado logo na verificacao de liberacao e o faturamento e avisado
# por e-mail pra fazer na mao.
MAX_CARREGAMENTOS_POR_ROMANEIO = int(os.environ.get("MAX_CARREGAMENTOS_POR_ROMANEIO", "2"))


# Limpeza automatica das pastas de saida (ver limpeza.py): apaga as pastas de
# DATA (AAAA-MM-DD) com mais de N dias, tanto na PASTA_COMPARTILHADA (IMPRIMIR.pdf)
# quanto na PASTA_TRABALHO (arquivos soltos). 0 desliga a limpeza.
DIAS_RETENCAO_PASTAS = int(os.environ.get("DIAS_RETENCAO_PASTAS", "1"))


# Horario de RECEBIMENTO (so vale se RESPEITAR_HORARIO=true no .env da maquina
# do FLEX; desligado por padrao pra nao atrapalhar testes fora do horario).
# O n8n so traz romaneio novo dentro desse horario. Passou do fim, o
# worker_flex nao fica esperando mais nada: termina tudo que ja entrou
# (inclusive o que ainda espera liberacao no MHA) e so entao encerra sozinho,
# fechando o Flex. Domingo nao trabalha. Quem LIGA e o Agendador de Tarefas.
RESPEITAR_HORARIO = os.environ.get("RESPEITAR_HORARIO", "false").strip().lower() in ("1", "true", "yes")
HORA_FIM_SEMANA = os.environ.get("HORA_FIM_SEMANA", "22:00")   # fim do recebimento, seg a sex
HORA_FIM_SABADO = os.environ.get("HORA_FIM_SABADO", "15:00")  # fim do recebimento, sabado


# Titulo da tela de login (descoberto via listar_janelas.py)
TITULO_TELA_LOGIN = "Usuário e Senha De Acesso"

# Titulo (regex) da janela principal do FLEX depois do login. So o inicio
# fixo "RP One - Enterprise" - o numero de versao no final varia de maquina
# pra maquina (ex: "5.06.14" vs "5.06.15"), entao nao fixamos ele.
TITULO_JANELA_PRINCIPAL_REGEX = r"RP One - Enterprise.*"


# =========================================================================
# Acesso ao banco de controle (fila_romaneios), via tunel SSH
# =========================================================================
# O Postgres do projeto so aceita conexao vinda de dentro do proprio
# servidor Linux - por isso entramos pelo SSH primeiro (igual o DBeaver).
SSH_HOST = os.environ.get("SSH_HOST")
SSH_PORT = int(os.environ.get("SSH_PORT", "22"))
SSH_USER = os.environ.get("SSH_USER")
SSH_PASSWORD = os.environ.get("SSH_PASSWORD")

DB_PORT_REMOTO = int(os.environ.get("DB_PORT_REMOTO", "5433"))
DB_NAME = os.environ.get("DB_NAME", "faturamento")
DB_USER = os.environ.get("DB_USER", "admin_automacoes")
DB_PASSWORD = os.environ.get("DB_PASSWORD")


# =========================================================================
# Pastas de saida
# =========================================================================
# Pasta COMPARTILHADA - de rede, onde a pessoa que for imprimir acessa.
# Precisa ser uma pasta de rede de verdade, visivel tanto do Linux
# (worker_mha) quanto da VM Windows (worker_flex) - os dois precisam
# enxergar o mesmo lugar. So o PDF final (IMPRIMIR.pdf) fica aqui na
# "raiz" (organizado em <data>/<placa>_<romaneio>/), pronto pra imprimir.
PASTA_COMPARTILHADA = os.environ.get("PASTA_COMPARTILHADA", r"\\servidor\compartilhada")

# Pasta AUXILIAR - uma subpasta "escondida" dentro da PASTA_COMPARTILHADA
# (fora de onde quem for imprimir costuma olhar). E onde os arquivos
# "soltos" de cada romaneio (romaneio.pdf, vale_pallet.pdf, listagem_*.pdf,
# nf_*.pdf) ficam enquanto o romaneio ainda esta sendo processado - as duas
# maquinas usam ela, ate a etapa final copiar so o resultado pra
# PASTA_COMPARTILHADA. Nao precisa existir de antemao: e criada sozinha
# na hora (mkdir) - se alguem apagar a pasta inteira, ela volta a nascer
# sozinha no proximo romaneio que passar por ali.
# Fica NA MESMA PASTA-MAE da compartilhada, mas fora dela: se a compartilhada e
# ...\Faturamento\imprimir_carregamento, a de trabalho e ...\Faturamento\edgar\pasta_auxiliar
# (assim nao se mistura com o que quem imprime enxerga). Funciona igual no
# Windows (X:\...) e no Linux (/DKR/.../Faturamento/...).
PASTA_TRABALHO = Path(PASTA_COMPARTILHADA).parent / "edgar" / "pasta_auxiliar"
try:
    # Garante que o caminho inteiro exista (mkdir -p): se alguem apagar a pasta,
    # ou na primeira vez, ela e recriada em vez de quebrar o codigo.
    PASTA_TRABALHO.mkdir(parents=True, exist_ok=True)
except OSError:
    pass  # compartilhada fora do ar agora: cada etapa tenta criar de novo na hora de salvar


# =========================================================================
# PREENCHIMENTOS FIXOS FATURAR NO FLEX
# =========================================================================
UNIDADE_FATURAMENTO = "002"
# ESPECIE = "3590"
# LOCAL_PGTO = "002"
# PORTADOR_FATURAMENTO = "015"





UNIDADES_DOC_8030 = [
    "101",
    "102",
    "103",
    "104",
    "201",
    "202",
    "301",
    "401",
    "402",
    "403",
    "405",
    "406",
    "407",
    "410",
    "411"
]


UNIDADES_DOC_8050 = [
    "007",
    "008",
    "009",
    "010",
    "011",
    "012",
    "013",
    "014",
    "015",
    "016",
    "017",
    "018",
    "019",
    "020",
    "021",
    "022"
]


def documento_por_loja(loja) -> str:
    """Retorna o documento do FLEX ("8030" ou "8050") para a loja informada.

    Aceita "19", 19 ou "019": tudo vira 3 digitos ("019") antes de comparar
    com as listas. Se a loja nao estiver em nenhuma lista, levanta erro em
    vez de chutar um documento (e nota fiscal, nao pode faturar errado).
    """
    codigo = str(loja).strip().zfill(3)
    if codigo in UNIDADES_DOC_8030:
        return "8030"
    if codigo in UNIDADES_DOC_8050:
        return "8050"
    raise ValueError(f"Loja {codigo} nao esta em UNIDADES_DOC_8030 nem em UNIDADES_DOC_8050")
