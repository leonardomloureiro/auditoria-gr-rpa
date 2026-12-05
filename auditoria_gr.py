"""
AUDITORIA DE GERENCIAMENTO DE RISCO (GR) — robô RPA.

Fluxo:
  0. Lê a planilha de viagens pelo Apps Script publicado como API (sem gspread).
     Na 1ª execução, pede ao Apps Script o tratamento inicial (aprovações diretas e consultas já registradas).
  1. FASE TMS: para cada motorista "Pendente", consulta os CT-es autorizados no último ano.
     Mesma placa em >= 5 dias distintos -> "Agregado". Senão, segue para a plataforma de GR.
  2. FASE PLATAFORMA DE GR: pesquisa o CPF, lê as consultas e compara com cada viagem
     (data, placa, perfil securitário, origem e destino).
  Cada resultado é gravado na linha exata da planilha.

As regras de decisão estão em `regras.py` (funções puras, testadas em `testes/`).
Os seletores de tela estão em `seletores.py` (fictícios; troque pelos da sua tela).

Uso:
    python auditoria_gr.py                          # rodada normal
    python auditoria_gr.py --reprocessar-reprovados # só as viagens "Reprovado - Sem consulta"
"""
import os
import re
import sys
import time
import logging
from datetime import datetime
from pathlib import Path

# Certificados: usa o repositório de certificados do sistema operacional (no Windows, o mesmo do
# navegador). Resolve proxy corporativo com inspeção TLS SEM desligar a verificação de HTTPS.
import truststore
truststore.inject_into_ssl()

import requests
from dateutil.relativedelta import relativedelta
from dotenv import load_dotenv
from selenium import webdriver
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.support.ui import Select
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, WebDriverException, StaleElementReferenceException
from selenium.webdriver.chrome.options import Options

import cofre
import regras
import seletores as S
from privacidade import mascarar_cpf, mascarar_placa, resumo_erro
from regras import (
    formatar_cpf, variantes_cpf, limpar_string,
    ST_PENDENTE, ST_PENDENTE_PLATAFORMA, ST_AGREGADO, ST_ERRO_TMS_NAO_ENCONTRADO,
    ST_ERRO_TMS_FALHA, ST_APROVADO_GERAL, ST_REPROVADO,
)

PASTA = Path(__file__).resolve().parent

# .env primeiro (só não-segredos); depois o Cofre preenche os segredos que estiverem vazios.
load_dotenv(PASTA / ".env")
cofre.carregar()
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s', datefmt='%H:%M:%S')

URL_WEB_APP = os.getenv("URL_WEB_APP")        # segredo (Cofre)
TOKEN_API = os.getenv("TOKEN_API")            # segredo (Cofre) — o mesmo gravado nas Script Properties

URL_TMS = os.getenv("URL_TMS")                # página de login do TMS
LOGIN_TMS = os.getenv("LOGIN_TMS")
SENHA_TMS = os.getenv("SENHA_TMS")            # segredo (Cofre)

URL_PLATAFORMA_GR = os.getenv("URL_PLATAFORMA_GR")  # página de gestão de risco da plataforma
LOGIN_PLATAFORMA_GR = os.getenv("LOGIN_PLATAFORMA_GR")
SENHA_PLATAFORMA_GR = os.getenv("SENHA_PLATAFORMA_GR")  # segredo (Cofre)

# Perfil persistente do Chrome: guarda a sessão já aprovada no MFA da plataforma de GR.
# Contém cookies de sessão — está no .gitignore e não deve sair desta máquina.
PASTA_PERFIL_CHROME = os.getenv("PASTA_PERFIL_CHROME") or str(PASTA / "PerfilChrome")

TIMEOUT_HTTP = 120  # segundos; o "tratar" do Apps Script pode demorar

OBRIGATORIAS = ["URL_WEB_APP", "TOKEN_API", "URL_TMS", "LOGIN_TMS", "SENHA_TMS",
                "URL_PLATAFORMA_GR", "LOGIN_PLATAFORMA_GR", "SENHA_PLATAFORMA_GR"]

navegador = None
wait = None


def conferir_configuracao():
    faltam = [k for k in OBRIGATORIAS if not (os.getenv(k) or "").strip()]
    if faltam:
        # Só os NOMES das chaves; nunca os valores.
        logging.error(f"Configuração incompleta. Faltam: {', '.join(faltam)}. "
                      f"Preencha o .env (não-segredos) e use 'python cofre.py definir <CHAVE>' para os segredos.")
        sys.exit(1)


def iniciar_navegador(perfil_persistente=False):
    global navegador, wait
    if navegador:
        try: navegador.quit()
        except: pass

    logging.info(f"A iniciar o Google Chrome (Persistente: {perfil_persistente})...")
    opcoes = Options()
    opcoes.set_capability("pageLoadStrategy", "normal")
    # Sem --no-sandbox: no Windows ele não é necessário e desligaria o isolamento do Chrome.
    if perfil_persistente:
        opcoes.add_argument(f"user-data-dir={PASTA_PERFIL_CHROME}")

    # Selenium 4.6+ localiza/baixa o chromedriver sozinho (Selenium Manager).
    navegador = webdriver.Chrome(options=opcoes)
    navegador.maximize_window()
    wait = WebDriverWait(navegador, 60 if perfil_persistente else 15)
    return navegador, wait


def esperar_visivel(by, locator, nome_campo=""):
    try: return wait.until(EC.visibility_of_element_located((by, locator)))
    except TimeoutException:
        logging.error(f"Timeout ao esperar por {nome_campo}")
        raise


def esperar_click_js(by, locator, nome_campo=""):
    try:
        elemento = wait.until(EC.presence_of_element_located((by, locator)))
        navegador.execute_script("arguments[0].click();", elemento)
        logging.info(f"Clique realizado em: {nome_campo}")
    except TimeoutException:
        logging.error(f"Timeout ao tentar clicar em {nome_campo}")
        raise


def preencher_campo(elemento, valor, nome_campo=""):
    elemento.clear()
    elemento.send_keys(valor)


def preencher_campo_humano(elemento, valor, nome_campo=""):
    elemento.send_keys(Keys.CONTROL + "a")
    elemento.send_keys(Keys.DELETE)
    for char in str(valor):
        elemento.send_keys(char)
        time.sleep(0.03)


# ==========================================
# API DA PLANILHA (Apps Script publicado como Web App)
# O token vai no CORPO JSON: um Web App do Apps Script não expõe os cabeçalhos HTTP da requisição
# ao doPost/doGet, então "Authorization: Bearer" não chega ao script. Ver apps-script/auditoria-gr.gs.
# ==========================================
def atualizar_planilha(cpf, status, linha_sheet=None, linhas=None):
    # [FIX P1] Sempre manda as linhas exatas. Antes, o TMS mandava só o CPF e o doPost
    # gravava o status em TODAS as linhas daquele CPF — inclusive viagens já aprovadas.
    payload = {"token": TOKEN_API, "acao": "atualizar", "cpf": cpf, "status": status}
    if linhas: payload["linhas_sheet"] = list(linhas)
    elif linha_sheet: payload["linha_sheet"] = linha_sheet
    else:
        logging.error(f"atualizar_planilha chamado sem linha para o CPF {mascarar_cpf(cpf)} — ignorado para não sobrescrever outras viagens.")
        return
    try:
        resp = requests.post(URL_WEB_APP, json=payload, timeout=TIMEOUT_HTTP)
        alvo = linhas if linhas else [linha_sheet]
        logging.info(f"Planilha atualizada -> Linhas: {alvo} | CPF: {mascarar_cpf(cpf)} | Status: {status} | Resposta: {resp.text[:80]}")
    except Exception as e:
        logging.error(f"Falha ao atualizar a planilha: {resumo_erro(e)}")


def carregar_dados_planilha(acao="ler"):
    # [FIX P11] Antes qualquer falha virava só "O Google devolveu um erro na API." — agora mostra o motivo.
    # Leitura também por POST: o token vai no corpo e não aparece em URL (histórico, proxy, logs).
    try:
        r = requests.post(URL_WEB_APP, json={"token": TOKEN_API, "acao": acao}, timeout=TIMEOUT_HTTP)
    except Exception as e:
        logging.error(f"Não consegui falar com o Web App (acao={acao}): {resumo_erro(e)}")
        sys.exit(1)
    try:
        resp = r.json()
    except ValueError:
        # Não ecoa o HTML devolvido: pode conter a URL do script ou dados da conta Google.
        logging.error(f"O Web App não devolveu JSON (acao={acao}, HTTP {r.status_code}). "
                      f"Confira se a implantação está ativa e com acesso 'Qualquer pessoa'.")
        sys.exit(1)
    if isinstance(resp, dict) and resp.get("erro"):
        logging.error(f"O Apps Script recusou/deu erro (acao={acao}): {resp['erro']}")
        sys.exit(1)
    if not isinstance(resp, list) or len(resp) < regras.PRIMEIRA_LINHA_DADOS:
        logging.error(f"Resposta inesperada do Apps Script (acao={acao}): tipo {type(resp).__name__}, tamanho {len(resp) if hasattr(resp, '__len__') else '?'}")
        sys.exit(1)
    return resp[regras.LINHA_CABECALHO - 1], resp[regras.LINHA_CABECALHO:]


def digitar_cpf(campo, cpf, onde=""):
    # [FIX P13] Limpa o campo e CONFERE que ficou vazio antes de digitar; depois confere que o campo
    # ficou com exatamente os dígitos do CPF. Antes, se a limpeza falhasse, o CPF novo era digitado
    # colado no anterior e a busca voltava vazia ("CPF não encontrado").
    for _ in range(3):
        campo.send_keys(Keys.CONTROL + "a"); campo.send_keys(Keys.DELETE)
        time.sleep(0.3)
        if not (campo.get_attribute("value") or "").strip(): break
        navegador.execute_script("arguments[0].value='';", campo)
        campo.send_keys(Keys.BACKSPACE * 20)
    campo.send_keys(cpf)
    time.sleep(0.5)
    ficou = re.sub(r'\D', '', campo.get_attribute("value") or "")
    if ficou != cpf:
        logging.warning(f"[{onde}] Campo ficou diferente do CPF {mascarar_cpf(cpf)} — redigitando devagar.")
        preencher_campo_humano(campo, cpf, f"CPF {onde}")
        time.sleep(0.5)
        ficou = re.sub(r'\D', '', campo.get_attribute("value") or "")
    logging.info(f"[{onde}] CPF digitado: {mascarar_cpf(cpf)} | campo {'OK' if ficou == cpf else '<<< DIFERENTE'}")
    return ficou == cpf


# ==========================================
# MÓDULO TMS
# ==========================================
def login_tms():
    logging.info("Acedendo ao TMS...")
    navegador.get(URL_TMS)
    time.sleep(1.5)
    try:
        if navegador.find_elements(*S.TMS_MARCA_LOGADO): return
    except: pass

    preencher_campo(esperar_visivel(*S.TMS_CAMPO_USUARIO, "Usuário"), LOGIN_TMS)
    preencher_campo(esperar_visivel(*S.TMS_CAMPO_SENHA, "Senha"), SENHA_TMS)
    esperar_click_js(*S.TMS_BOTAO_ENTRAR, "Entrar")
    time.sleep(1.5)


def ler_tabela_cte():
    """Lê (data de emissão, placa) de cada CT-e listado na tela do TMS."""
    celulas = []
    for l in navegador.find_elements(*S.TMS_LINHAS_CTE):
        try:
            dt = l.find_element(*S.TMS_CELULA_EMISSAO).text
            pl = l.find_element(*S.TMS_CELULA_PLACA).text
            celulas.append((dt, pl))
        except: pass
    return celulas


def executar_bot_tms(linhas_planilha, cabecalho, status_alvo=(ST_PENDENTE,)):
    linhas_por_cpf = regras.linhas_por_cpf(linhas_planilha, cabecalho, status_alvo)
    cpfs_unicos = list(linhas_por_cpf.keys())

    if not cpfs_unicos:
        logging.info(f">>> FASE 1: Sem motoristas {list(status_alvo)} para consultar no TMS.")
        return

    logging.info(f">>> FASE 1: Iniciando TMS para {len(cpfs_unicos)} motoristas.")
    iniciar_navegador(perfil_persistente=False)
    login_tms()
    data_ha_um_ano = (datetime.now() - relativedelta(years=1)).strftime("%d/%m/%Y 00:00:00")

    for cpf_motorista in cpfs_unicos:
        linhas_cpf = linhas_por_cpf[cpf_motorista]
        sucesso = False
        tentativas = 0
        while not sucesso and tentativas < 2:
            try:
                # [FIX P12] Tenta o CPF com 11 dígitos e, se não achar, sem os zeros da esquerda.
                codigo_gerado = None
                for cpf_busca in variantes_cpf(cpf_motorista):
                    esperar_click_js(*S.TMS_MENU_CADASTRO, "Menu cadastro")
                    time.sleep(0.5)
                    menus_mot = navegador.find_elements(*S.TMS_ITENS_MENU_MOTORISTA)
                    navegador.execute_script("arguments[0].click();", menus_mot[1] if len(menus_mot)>=2 else menus_mot[0])
                    time.sleep(0.5)

                    campo_cpf = esperar_visivel(*S.TMS_CAMPO_CPF, "Campo CPF")
                    digitar_cpf(campo_cpf, cpf_busca, "TMS")
                    esperar_click_js(*S.TMS_BOTAO_PESQUISAR_MOTORISTA, "Lupa")
                    time.sleep(2)
                    try:
                        codigo_gerado = esperar_visivel(*S.TMS_CAMPO_CODIGO_MOTORISTA).get_attribute("value")
                    except Exception:
                        codigo_gerado = None
                    if codigo_gerado:
                        logging.info(f"[TMS] Motorista achado com o CPF {mascarar_cpf(cpf_busca)}")
                        break
                    logging.info(f"[TMS] CPF {mascarar_cpf(cpf_busca)} não encontrado.")

                if not codigo_gerado:
                    atualizar_planilha(cpf_motorista, ST_ERRO_TMS_NAO_ENCONTRADO, linhas=linhas_cpf)
                    sucesso = True; continue

                esperar_click_js(*S.TMS_MENU_VIAGENS)
                time.sleep(0.5)
                esperar_click_js(*S.TMS_ITEM_PAINEL_CTE)
                time.sleep(0.5)

                campo_data = esperar_visivel(*S.TMS_CAMPO_DATA_INICIAL)
                preencher_campo(campo_data, data_ha_um_ano)
                campo_auto = esperar_visivel(*S.TMS_CAMPO_MOTORISTA)
                preencher_campo_humano(campo_auto, codigo_gerado, "Motorista Autocomplete")

                time.sleep(0.5); campo_auto.send_keys(Keys.ENTER); time.sleep(0.5); campo_auto.send_keys(Keys.ARROW_DOWN); campo_auto.send_keys(Keys.ENTER)
                Select(navegador.find_element(*S.TMS_SELECT_STATUS_CTE)).select_by_visible_text(S.TMS_TEXTO_STATUS_AUTORIZADO)
                esperar_click_js(*S.TMS_BOTAO_FILTRAR, "Pesquisar Viagens")
                time.sleep(2.5)

                celulas = ler_tabela_cte()
                por_placa = regras.viagens_por_placa(celulas)
                logging.info(f"[TMS] CPF {mascarar_cpf(cpf_motorista)}: viagens por placa no último ano -> "
                             f"{ {mascarar_placa(p): len(d) for p, d in por_placa.items()} }")
                atualizar_planilha(cpf_motorista, regras.status_pelo_historico_tms(celulas), linhas=linhas_cpf)
                sucesso = True
                navegador.back()
                time.sleep(2)
            except Exception as e:
                tentativas += 1
                logging.error(f"[TMS] Falha no CPF {mascarar_cpf(cpf_motorista)} (tentativa {tentativas}/2): {resumo_erro(e)}")
                iniciar_navegador(False); login_tms()
        # [FIX P3] Antes, depois de 2 falhas a linha ficava "Pendente" para sempre, em silêncio.
        # Agora sai marcada e segue para a plataforma de GR.
        if not sucesso:
            logging.error(f"[TMS] CPF {mascarar_cpf(cpf_motorista)} desistido após 2 tentativas -> {ST_ERRO_TMS_FALHA}")
            atualizar_planilha(cpf_motorista, ST_ERRO_TMS_FALHA, linhas=linhas_cpf)
    if navegador: navegador.quit()


# ==========================================
# MÓDULO PLATAFORMA DE GR (consulta de perfil do motorista; login com MFA)
# ==========================================
def login_plataforma_gr():
    logging.info("Acedendo à plataforma de GR...")
    navegador.get(URL_PLATAFORMA_GR)
    time.sleep(3)
    try:
        if navegador.find_elements(*S.PLATAFORMA_CAMPO_BUSCA_ID): return  # sessão do perfil persistente ainda vale
    except: pass

    try: navegador.execute_script("arguments[0].click();", navegador.find_element(*S.PLATAFORMA_BOTAO_COOKIES))
    except: pass

    try:
        preencher_campo(esperar_visivel(*S.PLATAFORMA_CAMPO_USUARIO), LOGIN_PLATAFORMA_GR)
        preencher_campo(esperar_visivel(*S.PLATAFORMA_CAMPO_SENHA), SENHA_PLATAFORMA_GR)
        esperar_click_js(*S.PLATAFORMA_BOTAO_LOGIN)
        logging.info("Aguardando verificação MFA (60 segundos)...")
        WebDriverWait(navegador, 60).until(EC.presence_of_element_located(S.PLATAFORMA_CAMPO_BUSCA))
        time.sleep(3)
    except TimeoutException: raise


def pesquisar_cpf_plataforma(cpf):
    # [FIX P15] O site redesenha o campo de busca enquanto se digita (React). A referência guardada
    # ficava "obsoleta" (StaleElementReference) e o Enter quebrava -> o bot reiniciava o Chrome
    # e pedia MFA de novo, em loop. Agora: reencontra o campo antes do Enter, confere que o CPF
    # continua lá e, se o elemento sumir no meio, tenta de novo (até 4x) sem reiniciar nada.
    valor_do_campo = lambda c: re.sub(r'\D', '', c.get_attribute("value") or "")
    for tentativa in range(1, 5):
        # 1) Digita — só se o CPF ainda não estiver no campo (o redesenho mantém o texto digitado)
        try:
            campo = esperar_visivel(*S.PLATAFORMA_CAMPO_BUSCA, "Busca plataforma GR")
            if valor_do_campo(campo) != cpf:
                digitar_cpf(campo, cpf, "Plataforma GR")
        except StaleElementReferenceException:
            logging.info(f"[Plataforma GR] Campo redesenhado durante a digitação (tentativa {tentativa}/4) — conferindo o campo novo.")
        time.sleep(1)
        # 2) Enter no campo REENCONTRADO, conferindo que o CPF está lá
        try:
            campo = esperar_visivel(*S.PLATAFORMA_CAMPO_BUSCA, "Busca plataforma GR")
            if valor_do_campo(campo) != cpf:
                logging.warning(f"[Plataforma GR] Campo diferente do CPF {mascarar_cpf(cpf)} (tentativa {tentativa}/4) — redigitando.")
                continue
            campo.send_keys(Keys.ENTER)
            return
        except StaleElementReferenceException:
            logging.warning(f"[Plataforma GR] Campo redesenhado antes do Enter (tentativa {tentativa}/4) — tentando de novo.")
            time.sleep(1.5)
    raise WebDriverException(f"Não consegui pesquisar o CPF {mascarar_cpf(cpf)} após 4 tentativas (campo de busca instável).")


def ler_consultas_plataforma(linhas_html):
    """Converte as linhas da tabela da plataforma em consultas (ver regras.extrair_consulta)."""
    consultas = []
    for tr in linhas_html:
        try:
            # get_attribute("innerText") extrai o texto mesmo que o CSS o esconda
            texto_linha = tr.get_attribute("innerText") or tr.text
            cids = [c.get_attribute("innerText") for c in tr.find_elements(*S.PLATAFORMA_CIDADES_DA_LINHA)]
            consulta = regras.extrair_consulta(texto_linha, cids)
            if consulta: consultas.append(consulta)
        except Exception:
            pass
    return consultas


def executar_bot_plataforma(linhas_planilha, cabecalho):
    motoristas = regras.viagens_para_plataforma(linhas_planilha, cabecalho)

    if not motoristas:
        return logging.info(">>> FASE 2: Sem motoristas para a plataforma de GR.")

    logging.info(f">>> FASE 2: Iniciando plataforma de GR para {len(motoristas)} motoristas únicos.")
    iniciar_navegador(True)
    login_plataforma_gr()

    cpfs_falhados = []
    for cpf_motorista, viagens_deste_cpf in motoristas.items():
        sucesso, tentativas = False, 0
        while not sucesso and tentativas < 2:
            try:
                logging.info("\n" + "="*50)
                logging.info(f"--- Pesquisando CPF: {mascarar_cpf(cpf_motorista)} ---")

                for v_plan in viagens_deste_cpf:
                    data_str = v_plan['data'].strftime('%d/%m/%Y') if isinstance(v_plan['data'], datetime) else v_plan['data']
                    logging.info(f"[PLANILHA - LINHA {v_plan['linha_sheet']}] Data: {data_str} | Placa: {mascarar_placa(v_plan['placa'])} | Origem: {v_plan['origem']} | Destino: {v_plan['destino']}")

                # [FIX P12/P13] CPF com 11 dígitos, campo conferido; se não vier nada, tenta sem os zeros.
                linhas_html = []
                for cpf_busca in variantes_cpf(cpf_motorista):
                    pesquisar_cpf_plataforma(cpf_busca)
                    time.sleep(5)
                    linhas_html = navegador.find_elements(*S.PLATAFORMA_LINHAS_CONSULTA)

                    # [FIX P7] Tabela vazia pode ser só lentidão: espera mais 8s antes de desistir.
                    if len(linhas_html) == 0:
                        logging.info(f"Tabela vazia para o CPF {mascarar_cpf(cpf_busca)} — aguardando mais 8s...")
                        time.sleep(8)
                        linhas_html = navegador.find_elements(*S.PLATAFORMA_LINHAS_CONSULTA)
                    if linhas_html:
                        logging.info(f"{len(linhas_html)} linha(s) na plataforma com o CPF {mascarar_cpf(cpf_busca)}.")
                        break

                if len(linhas_html) == 0:
                    logging.warning(f"Nenhum resultado na plataforma para o CPF {mascarar_cpf(cpf_motorista)}.")
                    for v_plan in viagens_deste_cpf:
                        atualizar_planilha(cpf_motorista, ST_REPROVADO, v_plan["linha_sheet"])
                    sucesso = True
                    continue

                consultas = ler_consultas_plataforma(linhas_html)
                for v_fb in consultas:
                    logging.info(f"  -> [PLATAFORMA] Data: {v_fb['data'].strftime('%d/%m/%Y')} | Placa: {mascarar_placa(v_fb['placa'])} | Origem: {v_fb['origem']} | Destino: {v_fb['destino']} | Perfil Sec.: {v_fb['perfil']}")

                for v_plan in viagens_deste_cpf:
                    status_final = regras.avaliar_viagem(v_plan, consultas)
                    logging.info(f"LINHA {v_plan['linha_sheet']}: {status_final}")
                    atualizar_planilha(cpf_motorista, status_final, v_plan["linha_sheet"])

                sucesso = True

            except StaleElementReferenceException:
                # [FIX P15] Elemento redesenhado pelo site não é Chrome quebrado: tenta de novo sem reiniciar.
                tentativas += 1
                logging.warning(f"Elemento redesenhado pelo site - CPF {mascarar_cpf(cpf_motorista)} (Tent. {tentativas}/2). Repetindo sem reiniciar o Chrome.")
                time.sleep(2)
            except WebDriverException as e:
                tentativas += 1
                # [FIX P16] Antes o log não dizia QUAL erro aconteceu.
                logging.error(f"Erro na plataforma - CPF {mascarar_cpf(cpf_motorista)}: {resumo_erro(e)}. A reiniciar (Tent. {tentativas}/2).")
                iniciar_navegador(True)
                login_plataforma_gr()
        # [FIX P10] Depois de 2 falhas o CPF ficava pendente sem aviso no fim da rodada.
        # Continua pendente (a próxima execução tenta de novo), mas agora fica registrado.
        if not sucesso:
            cpfs_falhados.append((cpf_motorista, [v["linha_sheet"] for v in viagens_deste_cpf]))

    if cpfs_falhados:
        logging.error(f">>> FASE 2: {len(cpfs_falhados)} CPF(s) NÃO foram concluídos e continuam pendentes — rode o bot de novo:")
        for cpf_f, linhas_f in cpfs_falhados:
            logging.error(f"    CPF {mascarar_cpf(cpf_f)} -> linhas {linhas_f}")
    if navegador: navegador.quit()


# ==========================================
# EXECUÇÃO MESTRE DO WORKFLOW
# ==========================================
if __name__ == "__main__":
    conferir_configuracao()
    logging.info("=========================================")
    logging.info("INÍCIO DA AUDITORIA AUTOMÁTICA")
    logging.info("=========================================")

    cabecalho, linhas_ini = carregar_dados_planilha("ler")

    # [FIX P14] MODO REPROCESSAR: python auditoria_gr.py --reprocessar-reprovados
    # Pega só as viagens "Reprovado - Sem consulta", passa de novo pelo TMS (pode virar Agregado)
    # e o que não for agregado vai de novo para a plataforma de GR. Não mexe em nenhuma outra linha.
    if "--reprocessar-reprovados" in sys.argv:
        alvo = (ST_REPROVADO,)
        qtd = sum(1 for l in linhas_ini if str(dict(zip(cabecalho, l)).get('STATUS GERAL', '')).strip() in alvo)
        logging.info(f"MODO REPROCESSAR: {qtd} viagem(ns) '{ST_REPROVADO}' vão passar de novo por TMS + plataforma de GR.")
        executar_bot_tms(linhas_ini, cabecalho, status_alvo=alvo)
        logging.info("A sincronizar dados entre fases...")
        cabecalho, linhas_att = carregar_dados_planilha("ler")
        executar_bot_plataforma(linhas_att, cabecalho)
        logging.info("REPROCESSAMENTO CONCLUÍDO.")
        sys.exit(0)

    if regras.sessao_em_andamento(linhas_ini, cabecalho):
        logging.info("Sessão anterior detetada. O tratamento do Apps Script não será forçado.")
        linhas_atuais = linhas_ini
    else:
        logging.info("Primeira Execução! Ordenando tratamento inicial no Apps Script...")
        cabecalho, linhas_atuais = carregar_dados_planilha("tratar")

    # Executa TMS
    executar_bot_tms(linhas_atuais, cabecalho)

    # Executa plataforma de GR
    logging.info("A sincronizar dados entre fases...")
    cabecalho, linhas_att = carregar_dados_planilha("ler")
    executar_bot_plataforma(linhas_att, cabecalho)

    logging.info("=========================================")
    logging.info("PROCESSO GLOBAL CONCLUÍDO COM SUCESSO!")
    logging.info("=========================================")
