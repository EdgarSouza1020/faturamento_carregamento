"""importacoes"""
from dotenv import load_dotenv
import os

load_dotenv()

companhia_mha = os.environ.get("COMPANHIA_MHA")
print(companhia_mha)