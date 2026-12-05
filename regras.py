"""
REGRAS DE APROVAÇÃO DO ROBÔ (lado Python) — funções puras, sem navegador e sem rede.

Tudo o que decide o status de uma viagem fica aqui, para poder ser testado offline
(ver `testes/`). O robô (`auditoria_gr.py`) só coleta os dados nas telas e chama estas funções.

As marcas [FIX Pn] remetem a `docs/historico-correcoes.md`.
As regras da planilha (valor, usuário VIP, mercadoria isenta, agregado pela planilha, consulta
de GR já registrada) ficam no Apps Script: `apps-script/auditoria-gr.gs`.
"""
from __future__ import annotations

import logging
import re
import unicodedata
from datetime import datetime

# ---------------------------------------------------------------------------
# Constantes de negócio
# ---------------------------------------------------------------------------

# [FIX P5] Mesma janela do Apps Script (CONFIG.DIAS_ANTES / DIAS_DEPOIS). Mudou lá, muda aqui.
# Antes: só 0 a 2 dias ANTES da emissão. As analistas aceitam até 2 dias DEPOIS também.
DIAS_ANTES = 2
DIAS_DEPOIS = 2

# Quantos dias distintos de viagem, com a mesma placa, no último ano, tornam o motorista "Agregado".
MINIMO_DIAS_AGREGADO = 5

# Linha 12 da aba é o cabeçalho; os dados começam na 13 (numeração do Sheets, base 1).
LINHA_CABECALHO = 12
PRIMEIRA_LINHA_DADOS = LINHA_CABECALHO + 1

# Status gravados na coluna "STATUS GERAL"
ST_PENDENTE = "Pendente"
ST_PENDENTE_PLATAFORMA = "Pendente Plataforma GR"
ST_AGREGADO = "Agregado"
ST_ERRO_TMS_NAO_ENCONTRADO = "Erro TMS (Não Encontrado)"
ST_ERRO_TMS_FALHA = "Erro TMS (Falha técnica)"
ST_APROVADO_GERAL = "Aprovado Geral"
ST_VERIFICAR_CIDADES = "Verificar Cidades Plataforma GR"
ST_REPROVADO = "Reprovado - Sem consulta"

# [FIX P4] Quem vai para a plataforma de GR. "Erro TMS" agora também vai: no gabarito, a maioria
# das viagens com "Erro TMS (Não Encontrado)" tinha GR encontrada pelas analistas.
STATUS_PARA_PLATAFORMA = (ST_PENDENTE_PLATAFORMA, ST_ERRO_TMS_NAO_ENCONTRADO, ST_ERRO_TMS_FALHA)

# Qualquer um destes na planilha indica que uma rodada anterior já começou.
STATUS_EM_ANDAMENTO = (
    ST_PENDENTE_PLATAFORMA, ST_AGREGADO, ST_ERRO_TMS_NAO_ENCONTRADO, ST_ERRO_TMS_FALHA,
    ST_APROVADO_GERAL, ST_VERIFICAR_CIDADES, ST_REPROVADO,
)


# ---------------------------------------------------------------------------
# Normalização de dados
# ---------------------------------------------------------------------------

def para_data(valor):
    # [FIX P2] Antes só convertia texto com "T" (ISO). Data que estava como texto na planilha
    # ("9/25/2026") ficava string, a diferença de dias dava -1 e a viagem era reprovada
    # sem comparar nada. Agora o Apps Script manda "AAAA-MM-DD"; os outros formatos ficam de reserva.
    if isinstance(valor, datetime): return valor.replace(hour=0, minute=0, second=0, microsecond=0)
    s = str(valor or "").strip()
    m = re.match(r'(\d{4})-(\d{2})-(\d{2})', s)
    if m: return datetime(int(m[1]), int(m[2]), int(m[3]))
    m = re.match(r'(\d{1,2})/(\d{1,2})/(\d{4})', s)
    if m:
        a, b, ano = int(m[1]), int(m[2]), int(m[3])
        try:
            # Mesma regra do Apps Script: texto da base vem M/D/AAAA; se o 1º número > 12 é D/M/AAAA
            return datetime(ano, b, a) if a > 12 else datetime(ano, a, b)
        except ValueError: return None
    return None


def formatar_cpf(cpf_raw):
    # [FIX P9] Antes: split('.') em qualquer texto — "012.345.678-90" virava "012" -> "00000000012".
    # Só tira o ".0" quando o valor veio como número.
    if isinstance(cpf_raw, float) and cpf_raw.is_integer(): cpf_raw = int(cpf_raw)
    cpf = ''.join(filter(str.isdigit, str(cpf_raw)))
    return cpf.zfill(11) if cpf else ""


def variantes_cpf(cpf11):
    # [FIX P12] O Sheets guarda CPF como número e some com o zero da esquerda (01234567890 -> 1234567890).
    # Pesquisa primeiro com 11 dígitos; se não achar, tenta sem os zeros (caso o sistema guarde assim).
    v = [cpf11]
    sem_zero = cpf11.lstrip('0')
    if sem_zero and sem_zero != cpf11: v.append(sem_zero)
    return v


def limpar_string(texto):
    # Remove acentos (Santarém vira Santarem) e caracteres especiais para bater igualzinho
    texto_limpo = unicodedata.normalize('NFKD', str(texto)).encode('ASCII', 'ignore').decode('utf-8')
    return re.sub(r'[^A-Z0-9]', '', texto_limpo.upper())


# ---------------------------------------------------------------------------
# Seleção de linhas da planilha
# ---------------------------------------------------------------------------

def linhas_por_cpf(linhas_planilha, cabecalho, status_alvo=(ST_PENDENTE,)):
    """[FIX P1] Guarda QUAIS linhas de cada CPF estão no status-alvo — só essas recebem o resultado.

    Devolve {cpf11: [número da linha no Sheets, ...]}, na ordem em que aparecem.
    """
    resultado = {}
    for idx, linha in enumerate(linhas_planilha):
        row = dict(zip(cabecalho, linha))
        status_geral = str(row.get('STATUS GERAL', '')).strip()
        cpf = formatar_cpf(row.get('CPF', ''))
        if status_geral in status_alvo and cpf:
            resultado.setdefault(cpf, []).append(PRIMEIRA_LINHA_DADOS + idx)
    return resultado


def viagens_para_plataforma(linhas_planilha, cabecalho):
    """Viagens que vão para a plataforma de GR, agrupadas por CPF: {cpf11: [viagem, ...]}.

    Cada viagem: linha_sheet, cpf, data (datetime ou None), placa, origem, destino — já normalizados.
    """
    por_cpf = {}
    for idx, linha in enumerate(linhas_planilha):
        row = dict(zip(cabecalho, linha))
        if str(row.get('STATUS GERAL', '')).strip() in STATUS_PARA_PLATAFORMA and str(row.get('CPF', '')).strip():
            dt = para_data(row.get('DATA EMISSÃO', ''))
            if dt is None:
                # Não registra o valor da célula: só a linha.
                logging.warning(f"[LINHA {PRIMEIRA_LINHA_DADOS + idx}] DATA EMISSÃO ilegível — a viagem não terá como bater data.")
            viagem = {
                "linha_sheet": PRIMEIRA_LINHA_DADOS + idx,
                "cpf": formatar_cpf(row.get('CPF', '')),
                "data": dt,
                "placa": limpar_string(row.get('CAVALO', '')),
                "origem": limpar_string(row.get('CID ORIGEM', '')),
                "destino": limpar_string(row.get('CIDADE DESTINO', '')),
            }
            por_cpf.setdefault(viagem["cpf"], []).append(viagem)
    return por_cpf


def sessao_em_andamento(linhas_planilha, cabecalho):
    """True se alguma linha já tem status de uma rodada anterior (então o tratamento inicial não é refeito)."""
    for l in linhas_planilha:
        if str(dict(zip(cabecalho, l)).get('STATUS GERAL', '')).strip() in STATUS_EM_ANDAMENTO:
            return True
    return False


# ---------------------------------------------------------------------------
# Regra do TMS: motorista agregado
# ---------------------------------------------------------------------------

def viagens_por_placa(celulas):
    """Recebe [(texto da data de emissão, placa), ...] da tabela de CT-e do TMS.

    [FIX P6] Conta por DIA. Se a célula vier "dd/mm/aaaa hh:mm", dois CT-es do mesmo dia
    contavam como duas viagens e inflavam o "Agregado".
    Devolve {placa: {dias distintos}}.
    """
    resultado = {}
    for dt, pl in celulas:
        dt, pl = (dt or "").strip(), (pl or "").strip()
        m_dt = re.search(r'\d{2}/\d{2}/\d{4}', dt)
        dt = m_dt.group(0) if m_dt else dt
        if pl and dt: resultado.setdefault(pl, set()).add(dt)
    return resultado


def status_pelo_historico_tms(celulas):
    """Status do motorista a partir dos CT-es autorizados no último ano (já filtrados na tela do TMS).

    - Sem CT-e nenhum                                   -> segue para a plataforma de GR
    - Alguma placa com >= 5 dias distintos de viagem    -> "Agregado"
    - Caso contrário                                    -> segue para a plataforma de GR
    """
    if not celulas:
        return ST_PENDENTE_PLATAFORMA
    por_placa = viagens_por_placa(celulas)
    if any(len(d) >= MINIMO_DIAS_AGREGADO for d in por_placa.values()):
        return ST_AGREGADO
    return ST_PENDENTE_PLATAFORMA


# ---------------------------------------------------------------------------
# Regra da plataforma de GR: consulta válida para a viagem
# ---------------------------------------------------------------------------

def extrair_consulta(texto_linha, cidades=()):
    """Interpreta uma linha da tabela de consultas da plataforma de GR.

    texto_linha: innerText da linha (o texto mesmo que o CSS o esconda).
    cidades: textos da lista origem/destino daquela linha, na ordem.
    Devolve dict(data, placa, origem, destino, perfil) ou None se a linha não tiver data.
    """
    texto_linha = texto_linha or ""
    match_data = re.search(r'\d{2}/\d{2}/\d{4}', texto_linha)
    if not match_data:
        return None
    # Placa via regex: "Placa:" seguido de letras/números
    match_placa = re.search(r'Placa:\s*([A-Z0-9]+)', texto_linha, re.IGNORECASE)
    cidades = list(cidades)
    return {
        "data": datetime.strptime(match_data.group(0), "%d/%m/%Y"),
        "placa": match_placa.group(1).upper() if match_placa else "",
        "origem": limpar_string(cidades[0]) if len(cidades) > 0 else "",
        "destino": limpar_string(cidades[1]) if len(cidades) > 1 else "",
        "perfil": "Com perfil securitário" in texto_linha,
    }


def avaliar_viagem(v_plan, consultas):
    """Decide o status de UMA viagem da planilha comparando com as consultas da plataforma de GR.

    Aprovado Geral   -> existe consulta com perfil securitário, mesma placa, dentro da janela de
                        datas e com origem E destino batendo.
    Verificar Cidades-> data, placa e perfil batem, mas as cidades não.
    Reprovado        -> nenhuma consulta serve.
    """
    status_final = ST_REPROVADO
    for v_fb in consultas:
        diff = (v_plan["data"] - v_fb["data"]).days if isinstance(v_plan["data"], datetime) else None
        # [FIX P8] Placa vazia na planilha casava com qualquer placa ("" in "ABC1D23" é True).
        placa_ok = bool(v_plan["placa"]) and v_plan["placa"] in v_fb["placa"]

        if diff is not None and -DIAS_DEPOIS <= diff <= DIAS_ANTES and placa_ok and v_fb["perfil"]:
            if v_plan["origem"] in v_fb["origem"] and v_plan["destino"] in v_fb["destino"]:
                return ST_APROVADO_GERAL
            status_final = ST_VERIFICAR_CIDADES
    return status_final
