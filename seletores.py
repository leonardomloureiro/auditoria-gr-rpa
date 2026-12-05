"""
SELETORES DE TELA — único lugar com os localizadores usados pelo robô e pela ferramenta de diagnóstico.

Seletores fictícios — a vitrine não aponta para nenhum sistema real; para usar, troque pelos da sua tela.

Cada localizador é uma tupla (By, valor), pronta para `find_element(*SELETOR)` ou para
`esperar_visivel(*SELETOR, "nome")`. Os nomes dizem O QUE o elemento é; os valores (ids, classes,
XPaths, CSS) foram inventados e precisam ser substituídos pelos da tela de quem for usar.
Mudou a tela, muda só aqui: o fluxo em `auditoria_gr.py` não precisa ser tocado.
"""
from selenium.webdriver.common.by import By

# ===========================================================================
# TMS (sistema de transporte: cadastro de motoristas e painel de CT-e)
# ===========================================================================

# Login
TMS_MARCA_LOGADO = (By.XPATH, "//nav[@id='tms-menu-principal']")   # presente = sessão já aberta
TMS_CAMPO_USUARIO = (By.CSS_SELECTOR, "#tms-login-usuario")
TMS_CAMPO_SENHA = (By.CSS_SELECTOR, "#tms-login-senha")
TMS_BOTAO_ENTRAR = (By.CSS_SELECTOR, "#tms-login-entrar")

# Menu -> cadastro de motorista
TMS_MENU_CADASTRO = (By.XPATH, "//div[@id='tms-menu-cadastro']")
# Pode haver mais de um item com esse papel no menu; o robô usa o 2º quando existir.
TMS_ITENS_MENU_MOTORISTA = (By.XPATH, "//span[@data-menu-item='tms-cadastro-motorista']")
TMS_CAMPO_CPF = (By.CSS_SELECTOR, "#tms-motorista-cpf")
TMS_BOTAO_PESQUISAR_MOTORISTA = (By.CSS_SELECTOR, "#tms-motorista-pesquisar")
TMS_CAMPO_CODIGO_MOTORISTA = (By.CSS_SELECTOR, "#tms-motorista-codigo")

# Menu -> painel de CT-e
TMS_MENU_VIAGENS = (By.XPATH, "//div[@id='tms-menu-viagens']")
TMS_ITEM_PAINEL_CTE = (By.XPATH, "//span[@id='tms-menu-painel-cte']")
TMS_CAMPO_DATA_INICIAL = (By.CSS_SELECTOR, "#tms-painel-data-inicial")
TMS_CAMPO_MOTORISTA = (By.CSS_SELECTOR, "#tms-painel-motorista")      # autocomplete pelo código
TMS_SELECT_STATUS_CTE = (By.CSS_SELECTOR, "#tms-painel-status")
TMS_TEXTO_STATUS_AUTORIZADO = "Autorizado"   # opção do select: só CT-e autorizado conta
TMS_BOTAO_FILTRAR = (By.ID, "tms-painel-filtrar")

# Tabela de CT-e (resultado do painel)
TMS_LINHAS_CTE = (By.XPATH, "//tbody[@id='tms-tabela-cte']/tr")
# Relativos a uma linha da tabela (começam com ".")
TMS_CELULA_EMISSAO = (By.XPATH, ".//td[contains(@class, 'tms-col-emissao')]//div[@class='tms-celula']")
TMS_CELULA_PLACA = (By.XPATH, ".//td[contains(@class, 'tms-col-placa')]//div[@class='tms-celula']")

# ===========================================================================
# PLATAFORMA DE GR (consulta de perfil do motorista; login com MFA)
# ===========================================================================

# Login
PLATAFORMA_BOTAO_COOKIES = (By.ID, "plataforma-aceitar-cookies")
PLATAFORMA_CAMPO_USUARIO = (By.ID, "plataforma-usuario")
PLATAFORMA_CAMPO_SENHA = (By.ID, "plataforma-senha")
PLATAFORMA_BOTAO_LOGIN = (By.CSS_SELECTOR, "#plataforma-botao-login")

# Busca por CPF
# Pelo id: usado só para saber se a sessão do perfil persistente ainda vale.
PLATAFORMA_CAMPO_BUSCA_ID = (By.ID, "plataforma-campo-busca")
# Pelo atributo: usado para esperar o fim do MFA e para digitar o CPF.
PLATAFORMA_CAMPO_BUSCA = (By.XPATH, "//input[@data-campo='plataforma-busca-cpf']")

# Tabela de consultas (resultado da busca)
PLATAFORMA_LINHAS_CONSULTA = (By.XPATH, "//tbody[contains(@class, 'plataforma-tabela-consultas')]/tr")
# Relativo a uma linha: lista com origem e destino, nessa ordem.
PLATAFORMA_CIDADES_DA_LINHA = (By.XPATH, ".//ul[@data-campo='plataforma-origem-destino']//li")

# Ferramenta de diagnóstico: elementos de paginação / total de resultados (CSS para querySelectorAll).
PLATAFORMA_CSS_PAGINACAO = '[class*="plataforma-paginacao"], nav[aria-label]'
