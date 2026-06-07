import os
import datetime
from dotenv import load_dotenv
from google.oauth2 import service_account
from googleapiclient.discovery import build
from supabase import create_client, Client

# Carrega as variáveis de ambiente
load_dotenv()

# --- CONFIGURAÇÕES ---
# Google Admin
SERVICE_ACCOUNT_FILE = os.getenv("SERVICE_ACCOUNT_FILE")
ADMIN_USER_EMAIL = os.getenv("ADMIN_USER_EMAIL")
CUSTOMER_ID = "my_customer"
SCOPES = ['https://www.googleapis.com/auth/admin.directory.device.chromeos.readonly']

# Supabase
SUPABASE_URL = os.getenv("SUPABASE_URL")
SUPABASE_KEY = os.getenv("SUPABASE_KEY")

TOTAL_ESPERADO = 28173

# --- FUNÇÕES AUXILIARES ---
def diferenca_em_dias(data1, data2):
    if not isinstance(data1, datetime.date) or not isinstance(data2, datetime.date):
        return 0
    return abs((data2 - data1).days)

def ms_para_horas_minutos(ms):
    if not isinstance(ms, int) or ms <= 0:
        return ""
    segundos_totais = ms // 1000
    minutos_totais = segundos_totais // 60
    horas = minutos_totais // 60
    minutos = minutos_totais % 60
    return f"{horas:02d}:{minutos:02d}"

def verificar_banco(supabase_client, data_hoje):
    """Consulta o Supabase para confirmar quantos registros existem na data especificada."""
    print("\n--- VERIFICAÇÃO NO SUPABASE ---")
    try:
        # head=True e count='exact' faz uma contagem rápida sem baixar os dados
        response = supabase_client.table("chromebooks_historico") \
            .select("*", count="exact", head=True) \
            .eq("exec_date", data_hoje) \
            .execute()
        
        count = response.count
        print(f"Confirmação: Existem {count} registros gravados com a data {data_hoje}.")
        return count
    except Exception as e:
        print(f"Não foi possível verificar o banco: {e}")
        return 0

def processar_dispositivos():
    print("Iniciando o script de exportação de Chromebooks para SUPABASE...")

    # 1. Autenticação Google
    print("Autenticando com Google Admin...")
    creds = service_account.Credentials.from_service_account_file(
        SERVICE_ACCOUNT_FILE, scopes=SCOPES, subject=ADMIN_USER_EMAIL)
    admin_service = build('admin', 'directory_v1', credentials=creds)
    
    # 2. Autenticação Supabase
    print("Conectando ao Supabase...")
    supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
    
    total_processado_nesta_execucao = 0

    try:
        now = datetime.datetime.now()
        exec_date = now.strftime("%Y-%m-%d")
        exec_time_str = now.strftime("%H:%M:%S")

        # --- Lógica de Histórico: Limpar dados de HOJE antes de inserir ---
        print(f"Verificando e limpando registros existentes de hoje ({exec_date})...")
        
        # Deleta onde exec_date é igual a hoje para evitar duplicatas na mesma data
        data = supabase.table("chromebooks_historico").delete().eq("exec_date", exec_date).execute()
        
        # Conta quantos foram deletados (se houver)
        deleted_count = len(data.data) if data.data else 0
        if deleted_count > 0:
            print(f"Limpeza concluída: {deleted_count} registros antigos de hoje removidos.")
        else:
            print("Nenhum registro de hoje encontrado. Iniciando inserção limpa.")

        page_token = None
        
        while True:
            print(f"Buscando lote de dispositivos no Google... (Token: {'Sim' if page_token else 'Não'})")
            results = admin_service.chromeosdevices().list(
                customerId=CUSTOMER_ID,
                maxResults=500,
                projection='FULL',
                pageToken=page_token
            ).execute()

            devices = results.get('chromeosdevices', [])
            if not devices:
                break

            lista_para_supabase = []
            
            print(f"Processando {len(devices)} dispositivos...")
            for device in devices:
                
                # --- Tratamento de Dados ---
                last_sync_date = '1900-10-01'
                last_sync_time = '00:00:00'
                sync_dt = None 
                
                last_sync_str = device.get('lastSync')
                if last_sync_str:
                    sync_dt = datetime.datetime.fromisoformat(last_sync_str.replace('Z', '+00:00'))
                    last_sync_date = sync_dt.strftime("%Y-%m-%d")
                    last_sync_time = sync_dt.strftime("%H:%M:%S")

                enrollment_date = '1900-10-01'
                enrollment_time_str = device.get('lastEnrollmentTime')
                if enrollment_time_str:
                    enroll_dt = datetime.datetime.fromisoformat(enrollment_time_str.replace('Z', '+00:00'))
                    enrollment_date = enroll_dt.strftime("%Y-%m-%d")

                active_status = 'Inativo'
                raw_usage_time = ''
                if device.get('activeTimeRanges'):
                    raw_usage_time = device['activeTimeRanges'][-1].get('activeTime', '')
                
                usage_time_ms = int(raw_usage_time) if str(raw_usage_time).isdigit() else 0
                
                if sync_dt: 
                    dias = diferenca_em_dias(sync_dt.date(), datetime.date.today())
                    if dias <= 7:
                        active_status = 'Ativo'
                
                tempoDeUsoFormatado = ms_para_horas_minutos(usage_time_ms)
                if not tempoDeUsoFormatado:
                    tempoDeUsoFormatado = '00:00:00'

                # --- Montagem do Dicionário ---
                dados_dispositivo = {
                    "serial_number": device.get('serialNumber') or "vazio",
                    "status": device.get('status') or "vazio",
                    "device_id": device.get('deviceId') or "vazio",
                    "org_unit_path": device.get('orgUnitPath') or "vazio",
                    "last_sync_date": last_sync_date,
                    "last_sync_time": last_sync_time,
                    "location": device.get('annotatedLocation') or "vazio",
                    "recent_user": device.get('recentUsers', [{}])[0].get('email') or "vazio",
                    "model": device.get('model') or "vazio",
                    "os_version": device.get('osVersion') or "vazio",
                    "enrollment_date": enrollment_date,
                    "active_status": active_status,
                    "usage_time": tempoDeUsoFormatado,
                    "exec_date": exec_date,
                    "exec_time": exec_time_str
                }
                lista_para_supabase.append(dados_dispositivo)

            # Inserir no Supabase
            if lista_para_supabase:
                try:
                    supabase.table("chromebooks_historico").insert(lista_para_supabase).execute()
                    
                    qtd_inserida = len(lista_para_supabase)
                    total_processado_nesta_execucao += qtd_inserida
                    print(f"Sucesso: {qtd_inserida} registros inseridos. Total parcial: {total_processado_nesta_execucao}")
                except Exception as db_err:
                    print(f"Erro ao inserir no Supabase: {db_err}")

            page_token = results.get('nextPageToken')
            if not page_token:
                break

        # --- AQUI ESTA A RECOMENDAÇÃO INTEGRADA ---
        # Faz uma chamada final ao banco para confirmar o total
        total_no_banco = verificar_banco(supabase, exec_date)

    except Exception as e:
        print(f"\nOcorreu um erro geral: {e}")
        total_no_banco = 0
            
    finally:
        print("Script finalizado.")

    print("\n" + "="*50)
    print("RESUMO DA EXECUÇÃO")
    print("="*50)
    print(f"Total processado pelo script: {total_processado_nesta_execucao}")
    print(f"Total confirmado no banco:    {total_no_banco}")
    print(f"Total esperado (meta):        {TOTAL_ESPERADO}")

    if total_no_banco >= TOTAL_ESPERADO:
        print("\n[SUCESSO] Todos os dispositivos foram processados e salvos.")
    else:
        print(f"\n[ATENÇÃO] O número de dispositivos ({total_no_banco}) está ABAIXO do esperado.")
    print("="*50)

if __name__ == "__main__":
    processar_dispositivos()