# Segurança

Este repositório é a versão pública de um robô que roda em produção. Antes de publicar, a
versão original foi revisada; cada problema encontrado está abaixo, descrito de forma genérica,
com o que esta versão faz no lugar. Nenhum valor real (URL, token, senha, ID de planilha, dado
de motorista) está no repositório.

## Problemas da versão original → o que a vitrine faz

| # | Problema na versão original | O que esta versão faz |
|---|---|---|
| 1 | **Verificação de certificado HTTPS desligada** nas chamadas à API da planilha (`verify=False`) e aviso suprimido (`urllib3.disable_warnings`). Era o contorno para o proxy corporativo que inspeciona TLS. Qualquer intermediário na rede podia ler/alterar a planilha e capturar a URL da API. | Verificação **ligada**. `truststore.inject_into_ssl()` faz o Python usar o repositório de certificados do Windows — o mesmo do navegador, onde a TI já instalou o certificado do proxy. Resolve o proxy sem abrir mão do HTTPS. |
| 2 | **API da planilha sem autenticação.** O Web App do Apps Script estava publicado para "qualquer pessoa"; quem tivesse a URL podia ler a base inteira (nomes, CPFs, placas, valores) e gravar qualquer texto em qualquer linha. | O `.gs` exige um **token** em todas as chamadas, comparado em tempo constante com o valor guardado em **Script Properties** (`TOKEN_API`, fora do código). Sem a propriedade configurada, ou com token curto (< 32 caracteres), recusa tudo (falha fechada). Leitura e escrita passaram para **POST** com o token no corpo JSON; o `doGet` não devolve dados. |
| 3 | **Erro interno na resposta da API:** a mensagem de erro voltava com uma linha do stack trace e listava os nomes de todas as abas da planilha. | Resposta genérica (`"Erro interno..."`). Só erro de configuração conhecido (aba faltando) volta com mensagem curta, sem stack. O detalhe vai para os registros de execução do Apps Script (`console.error`), visíveis só para o dono. |
| 4 | **Escrita sem validação:** o `doPost` gravava o texto recebido em qualquer número de linha — inclusive cabeçalho, e inclusive texto começando com `=` (fórmula). | Status só de uma **lista permitida**; linha só **inteira, abaixo do cabeçalho e dentro da tabela**. |
| 5 | **Segredos em texto puro no `.env`** (URL da API, senhas do TMS e da plataforma de GR). | `.env` só com não-segredos. Segredos no **Cofre de Credenciais do Windows** via `keyring` (`cofre.py`), preenchidos em `os.environ` logo depois do `load_dotenv()` quando a chave está vazia no `.env`. `python cofre.py migrar` move o que estiver no `.env` para o Cofre. `.env.exemplo` sem valores. |
| 6 | **URLs internas fixas no código** (endereço do TMS com identificador do cliente, página interna da plataforma). | Vêm do `.env` (`URL_TMS`, `URL_PLATAFORMA_GR`). |
| 7 | **Dado pessoal no log:** CPF completo, placa e, no diagnóstico, nome do motorista, impressos a cada passo. O log fica em disco e costuma ser colado em chamado/conversa. | Tudo mascarado (`privacidade.py`): CPF `***.456.789-**`, placa `ABC****`. Mensagens de exceção passam por `resumo_erro()`, que remove URLs (exceções de rede trazem a URL da API — um segredo — no texto). Resposta não-JSON da API não é mais ecoada no log. |
| 8 | **`webdriver_manager`** baixava um executável (chromedriver) da internet a cada execução, fora do controle de versão de dependências. | Removido. O Selenium 4.6+ resolve o driver com o **Selenium Manager**, que vem no próprio pacote. |
| 9 | **Chrome com `--no-sandbox`** (e `--disable-dev-shm-usage`), flags de contêiner Linux que desligam o isolamento do navegador — logo num navegador que abre sites externos com sessão logada. | Removidas: no Windows não são necessárias. |
| 10 | **Requisições HTTP sem timeout**: uma API travada deixava o robô parado para sempre. | `timeout=120` em todas as chamadas. |
| 11 | **Script de diagnóstico com CPFs, nomes e placas reais escritos no código**, gerando relatório e prints com o CPF no nome do arquivo. | Casos lidos de um CSV local fora do git; tela só com dado mascarado; prints nomeados por número; pasta de saída no `.gitignore` e aviso para apagar. |
| 12 | **Arquivos com dados reais na pasta do robô** (planilhas de divergência com motoristas, perfil do Chrome com sessão, cache Python). | Não copiados. `.gitignore` cobre `.env`, `*.csv`, `*.xlsx`, `*.db`, `*.json`, logs, prints/PDFs, perfis do Chrome, venv e `__pycache__`. |
| 13 | `exit()` em erro de API terminava com **código 0** (sucesso) — um agendador não perceberia a falha. | `sys.exit(1)`. |

## Riscos residuais (não resolvidos aqui)

- **Web App público com token.** O Apps Script continua implantado com acesso "Qualquer pessoa"
  (é o único modo de um script Python chamar sem OAuth do Google). A proteção é o token: quem tiver
  token **e** URL tem acesso total à aba. Troque o token se ele vazar (`python cofre.py gerar-token`
  e atualize a Script Property). Alternativa mais forte, não implementada: chamar a Apps Script API
  com conta de serviço/OAuth.
- **Token não expira e não há limite de tentativas.** O Apps Script não oferece rate limit nativo;
  com 64 caracteres aleatórios, adivinhar é inviável, mas não há trava contra abuso de cota.
- **Sem registro de auditoria das gravações** além do histórico de versões do próprio Sheets.
- **Perfil persistente do Chrome** guarda cookies de uma sessão já aprovada no MFA. Quem copiar a
  pasta `PerfilChrome` herda a sessão. Mitigação: pasta fora de diretórios sincronizados, disco
  cifrado (BitLocker), conta do Windows exclusiva do robô. É o preço de não pedir MFA a cada rodada.
- **Cofre do Windows** protege contra leitura do arquivo, não contra código rodando como o mesmo
  usuário do Windows: qualquer processo dessa conta lê os segredos.
- **Senhas digitadas via Selenium** passam pela memória do processo do Chrome/driver; não há como evitar em RPA de tela.
- **O robô aceita "todos os cookies"** no banner da plataforma (comportamento herdado, mantido para
  não alterar o fluxo de login).
- **Seletores de tela** (XPath/CSS) do TMS e da plataforma: nesta vitrine são **fictícios** e ficam
  todos em `seletores.py`, sem apontar para nenhum sistema real. Na instalação real, refletem a
  estrutura dessas telas: não são segredo, mas mudam sem aviso e quebram o robô.
- **Dado pessoal na planilha** (CPF, nome, placa) é inerente ao processo; o controle de acesso é o
  compartilhamento do próprio Google Sheets.

## Reportar um problema

Abra uma issue **sem** colar log, URL ou dado real.
