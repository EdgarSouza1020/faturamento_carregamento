"""Painel de acompanhamento (Streamlit) - SOMENTE LEITURA sobre fila_romaneios
e leitura_erp. Nao participa do fluxo de nenhum worker, nunca escreve nada no
banco - serve so pra visualizar o andamento: quantos carregamentos foram
faturados, em que etapa cada romaneio esta agora, quais estao travados, etc.

Roda num container Docker separado, no mesmo servidor Linux dos workers (ver
Dockerfile.dashboard) - acessa o banco do mesmo jeito que eles (tunel SSH,
ver db.py).

Uso local (fora do Docker, pra testar): streamlit run dashboard.py
"""
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st
from streamlit_autorefresh import st_autorefresh

import db

st.set_page_config(page_title="Painel de Faturamento", page_icon="📦", layout="wide")

# Romaneio sem nenhum avanco por mais tempo que isso (e ainda nao concluido
# nem "saiu_do_mha") acende o alerta de "travado" no painel.
LIMITE_TRAVADO = timedelta(hours=2)


def _etapa_atual(row) -> str:
    """Traduz as colunas de status (cruas) numa frase humana - a logica
    aqui espelha a ordem das etapas em orquestrador.py."""
    if row["status_liberacao"] == "saiu_do_mha":
        return "⚠️ Saiu do MHA (feito na mao)"
    if row["status_liberacao"] == "ignorado_unidade_001":
        return "➖ Unidade 001 (nao feito pelo robo)"
    if row["status_liberacao"] == "ignorado_carregamentos_lojas":
        return "➖ Carregamentos x lojas diferentes (nao feito pelo robo)"
    if row["status_portaria"] == "feito":
        return "✅ Concluido"
    if row["status_liberacao"] == "pendente":
        return "⏳ Aguardando liberacao"
    if row["status_arquivo_final"] == "feito":
        return "🚪 Aguardando portaria"
    if row["status_listagem"] == "feito":
        return "📎 Aguardando montar arquivo final"
    if row["total_pedidos"] and row["pedidos_faturados"] == row["total_pedidos"]:
        return "📋 Aguardando listagem"
    if row["status_vale_pallet"] == "feito" and row["status_romaneio_doc"] == "feito":
        return f"🧾 Faturando ({row['pedidos_faturados']}/{row['total_pedidos']} pedidos)"
    return "📄 Gerando documentos no MHA"


def _esta_travado(row) -> bool:
    if row["status_liberacao"] in ("saiu_do_mha", "ignorado_unidade_001", "ignorado_carregamentos_lojas") or row["status_portaria"] == "feito":
        return False
    return datetime.now() - row["atualizado_em"] > LIMITE_TRAVADO


# --- Barra lateral: filtro de periodo e auto-atualizacao -------------------
st.sidebar.header("Filtros")
periodo = st.sidebar.date_input(
    "Periodo",
    value=(datetime.now().date() - timedelta(days=30), datetime.now().date()),
)
if isinstance(periodo, tuple) and len(periodo) == 2:
    data_inicio, data_fim = periodo
else:
    data_inicio = data_fim = periodo
inicio_dt = datetime.combine(data_inicio, datetime.min.time())
fim_dt = datetime.combine(data_fim + timedelta(days=1), datetime.min.time())  # inclui o dia final inteiro

st.sidebar.divider()
atualizar_auto = st.sidebar.checkbox("Atualizar automaticamente", value=True)
intervalo = st.sidebar.selectbox("Intervalo de atualizacao", [30, 60, 120], format_func=lambda s: f"{s}s")
if atualizar_auto:
    st_autorefresh(interval=intervalo * 1000, key="autorefresh")
st.sidebar.caption(f"Ultima consulta: {datetime.now().strftime('%H:%M:%S')}")

# --- Busca os dados ----------------------------------------------------
with st.spinner("Consultando banco..."):
    linhas_romaneios = db.buscar_romaneios_para_painel(data_inicio=inicio_dt, data_fim=fim_dt)
    linhas_grafico = db.buscar_carregamentos_faturados_por_dia(data_inicio=inicio_dt, data_fim=fim_dt)

st.title("📦 Painel de Faturamento - Carregamentos")

df = pd.DataFrame(linhas_romaneios)
df_grafico = pd.DataFrame(linhas_grafico)

if df.empty:
    st.info("Nenhum romaneio no periodo selecionado.")
    st.stop()

df["etapa_atual"] = df.apply(_etapa_atual, axis=1)
df["travado"] = df.apply(_esta_travado, axis=1)

# --- Metricas no topo ----------------------------------------------------
total_romaneios = len(df)
concluidos = int((df["status_portaria"] == "feito").sum())
saiu_do_mha = int((df["status_liberacao"] == "saiu_do_mha").sum())
ignorados_001 = int(df["status_liberacao"].isin(["ignorado_unidade_001", "ignorado_carregamentos_lojas"]).sum())
em_andamento = total_romaneios - concluidos - saiu_do_mha - ignorados_001
travados = int(df["travado"].sum())
carregamentos_faturados = int(df_grafico["qtd"].sum()) if not df_grafico.empty else 0

col1, col2, col3, col4 = st.columns(4)
col1.metric("Carregamentos faturados", carregamentos_faturados)
col2.metric("Romaneios concluidos", concluidos)
col3.metric("Em andamento", em_andamento)
col4.metric("Travados (> 2h sem avancar)", travados)

if travados:
    st.warning(f"⚠️ {travados} romaneio(s) parado(s) ha mais de 2h sem avancar - vale a pena olhar.")

# --- Grafico por periodo ---------------------------------------------------
st.subheader("Carregamentos faturados por periodo")
granularidade = st.radio("Agrupar por", ["Dia", "Mes"], horizontal=True)
if not df_grafico.empty:
    df_grafico["dia"] = pd.to_datetime(df_grafico["dia"])
    serie = df_grafico.set_index("dia")["qtd"]
    if granularidade == "Mes":
        serie = serie.resample("MS").sum()
    st.bar_chart(serie)
else:
    st.info("Nenhum carregamento faturado no periodo selecionado.")

# --- Tabela de status de cada romaneio -------------------------------------
st.subheader("Status atual de cada romaneio")
tabela = df[[
    "romaneio", "placa", "etapa_atual", "pedidos_faturados", "total_pedidos",
    "criado_em", "atualizado_em", "travado",
]].sort_values("atualizado_em", ascending=False)
tabela = tabela.rename(columns={
    "romaneio": "Romaneio",
    "placa": "Placa",
    "etapa_atual": "Etapa atual",
    "pedidos_faturados": "Pedidos faturados",
    "total_pedidos": "Total de pedidos",
    "criado_em": "Criado em",
    "atualizado_em": "Atualizado em",
    "travado": "Travado?",
})
st.dataframe(tabela, width="stretch", hide_index=True)
