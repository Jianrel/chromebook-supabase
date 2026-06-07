import pandas as pd
from datetime import datetime, timezone
from google.oauth2 import service_account
from googleapiclient.discovery import build

# ==========================================
# CONFIGURAÇÕES (MUDE O E-MAIL AQUI)
# ==========================================
SCOPES = ['https://www.googleapis.com/auth/admin.directory.device.chromeos.readonly']
CUSTOMER_ID = 'my_customer' 
EMAIL_ADMIN = 'gaust@seduc.to.gov.br' # <--- COLOQUE SEU E-MAIL DE ADMIN AQUI

def autenticar_google():
    """Faz a autenticação na API do Google Workspace usando Conta de Serviço"""
    print("Autenticando no Google Workspace...")
    
    # Carrega o arquivo da Conta de Serviço
    creds = service_account.Credentials.from_service_account_file(
        'credentials.json', scopes=SCOPES
    )
    
    # Como é uma conta de serviço acessando dados do painel Admin, 
    # ela precisa "fingir" que é você (Delegação de Domínio)
    creds = creds.with_subject(EMAIL_ADMIN)
    
    return creds

def extrair_dispositivos(service):
    """Puxa todos os Chromebooks usando paginação"""
    devices = []
    page_token = None
    print("Baixando equipamentos do Google (isso pode levar alguns minutos)...")
    
    while True:
        results = service.chromeosdevices().list(
            customerId=CUSTOMER_ID,
            projection='FULL',
            pageToken=page_token
        ).execute()
        
        items = results.get('chromeosdevices', [])
        devices.extend(items)
        
        page_token = results.get('nextPageToken')
        if not page_token:
            break
            
    print(f"✅ Total de {len(devices)} dispositivos extraídos com sucesso!")
    return devices

def processar_e_gerar_planilhas(devices):
    """Processa as datas e gera 3 planilhas de Excel"""
    hoje = datetime.now(timezone.utc)
    dados = []

    print("Calculando inatividade (7, 15 e 30 dias)...")
    for d in devices:
        last_sync = d.get('lastSync')
        status_oficial = d.get('status', 'DESCONHECIDO')
        
        # Lógica para contar os dias desde o último sincronismo
        if last_sync:
            try:
                # O Google retorna no formato: 2026-02-12T14:30:00.000Z
                sync_date = datetime.strptime(last_sync[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
                dias_sem_sincronizar = (hoje - sync_date).days
            except Exception:
                dias_sem_sincronizar = 9999
        else:
            dias_sem_sincronizar = 9999 # Nunca sincronizou (provavelmente pré-aprovisionado)

        # Regras de Negócio para a apresentação
        ativo_7 = "Ativo" if dias_sem_sincronizar <= 7 else "Inativo"
        ativo_15 = "Ativo" if dias_sem_sincronizar <= 15 else "Inativo"
        ativo_30 = "Ativo" if dias_sem_sincronizar <= 30 else "Inativo"

        # Tratando a data para ficar bonita no Excel
        data_formatada = 'Nunca Sincronizou'
        if last_sync:
            data_formatada = datetime.strptime(last_sync[:19], "%Y-%m-%dT%H:%M:%S").strftime("%d/%m/%Y %H:%M")

        # Montando a linha do Excel
        dados.append({
            'Número de Série': d.get('serialNumber', 'N/A'),
            'Status no Google': status_oficial,
            'Unidade Organizacional (SRE)': d.get('orgUnitPath', '/'),
            'Último Sincronismo': data_formatada,
            'Dias Parado': dias_sem_sincronizar if dias_sem_sincronizar != 9999 else 'N/A',
            'Uso - 7 Dias': ativo_7,
            'Uso - 15 Dias': ativo_15,
            'Uso - 30 Dias': ativo_30
        })

    # Criando a tabela geral em memória (usando Pandas)
    df = pd.DataFrame(dados)

    print("Gerando arquivos Excel...")
    
    # PLANILHA 1: Foco em 7 Dias
    df_7 = df.drop(columns=['Uso - 15 Dias', 'Uso - 30 Dias'])
    df_7.to_excel('Apresentacao_Uso_7_Dias.xlsx', index=False)
    
    # PLANILHA 2: Foco em 15 Dias
    df_15 = df.drop(columns=['Uso - 7 Dias', 'Uso - 30 Dias'])
    df_15.to_excel('Apresentacao_Uso_15_Dias.xlsx', index=False)
    
    # PLANILHA 3: Foco em 30 Dias
    df_30 = df.drop(columns=['Uso - 7 Dias', 'Uso - 15 Dias'])
    df_30.to_excel('Apresentacao_Uso_30_Dias.xlsx', index=False)

    print("🎉 Sucesso! Os três arquivos Excel (.xlsx) foram criados na pasta!")

if __name__ == '__main__':
    try:
        creds = autenticar_google()
        service = build('admin', 'directory_v1', credentials=creds)
        dispositivos = extrair_dispositivos(service)
        processar_e_gerar_planilhas(dispositivos)
    except Exception as e:
        print(f"❌ Ocorreu um erro: {e}")