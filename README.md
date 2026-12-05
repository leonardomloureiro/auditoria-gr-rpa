# Auditoria de GR — robô RPA

Robô que audita o **gerenciamento de risco (GR)** de cada viagem de uma transportadora: confere se
o motorista foi consultado numa gerenciadora de risco, com perfil aprovado, perto da data da viagem
e com o mesmo caminhão — e grava o veredito na planilha de auditoria.

> Versão vitrine (portfólio) de um robô em produção. Nomes de empresa, clientes, sistemas e pessoas
> foram trocados por genéricos; os dados e os seletores de tela (`seletores.py`) são fictícios; as falhas de segurança da versão original
> foram corrigidas aqui e estão descritas em [SEGURANCA.md](SEGURANCA.md).

> **Resultado (set/2026, ~5,6 mil viagens no mês):** 85% das viagens do escopo decididas direto pela regra,
> sem consulta manual · 96% das aprovações do robô batem com a analista · acertos +19% depois das
> correções · 100% das viagens pareadas com o gabarito.

## O problema

Toda viagem precisa de uma consulta de GR válida: a seguradora só cobre a carga se o motorista tinha
perfil securitário no momento do embarque. A conferência era manual: para **cada viagem do mês**,
uma analista procurava a consulta na exportação das gerenciadoras, abria o TMS para ver se o
motorista era agregado (recorrente) e, se não achasse, pesquisava o CPF na plataforma de consulta,
comparando data, placa, origem e destino.

O volume de viagens por mês é alto, com regras de isenção (valor, tipo de mercadoria, usuário) que
cada pessoa aplicava de memória — e, como a validação mostrou, de forma nem sempre igual.

## A solução

```mermaid
flowchart LR
    subgraph Google
        S[(Google Sheets<br/>planilha de auditoria)]
        A[Apps Script<br/>Web App = API REST<br/>regras da planilha]
        S <--> A
    end
    subgraph Máquina do robô
        P[auditoria_gr.py<br/>orquestração]
        R[regras.py<br/>funções puras]
        C[(Cofre do Windows<br/>segredos)]
        P --> R
        C -. keyring .-> P
    end
    P <-- "HTTPS + token (POST JSON)" --> A
    P -- Selenium --> T[TMS<br/>histórico de CT-e]
    P -- "Selenium + perfil persistente (MFA)" --> G[Plataforma de consulta de GR]
```

1. **Planilha (Apps Script):** na primeira execução do mês, aplica as isenções, detecta agregados
   pela própria planilha e casa as consultas já exportadas das gerenciadoras. O que sobra fica
   *Pendente*.
2. **TMS (Selenium):** para cada CPF pendente, lista os CT-es autorizados do último ano. Mesma placa em
   5+ dias distintos → *Agregado*.
3. **Plataforma de GR (Selenium):** pesquisa o CPF, lê as consultas e compara cada viagem: janela de
   ±2 dias, placa, perfil securitário, origem e destino → *Aprovado Geral*, *Verificar Cidades* ou
   *Reprovado*.

Regras completas, em linguagem de negócio: [docs/regras-de-aprovacao.md](docs/regras-de-aprovacao.md).

## Decisões de projeto

- **Apps Script como API em vez de `gspread`.** A planilha é acessada só por um Web App publicado
  pelo dono da planilha. Não há conta de serviço do Google nem arquivo de credencial JSON na máquina
  do robô, e as regras que dependem de várias abas rodam perto dos dados, numa só chamada. O robô
  conhece três ações: `ler`, `tratar`, `atualizar`.
- **Token no corpo da requisição.** Um Web App do Apps Script não expõe os cabeçalhos HTTP ao
  `doPost`, então `Authorization: Bearer` não funciona. O token vai no JSON (`{"token": ..., "acao": ...}`)
  e é comparado com o valor em Script Properties. Nada vai na URL.
- **Perfil persistente do Chrome para a plataforma de GR.** O login exige MFA aprovado no celular.
  Com um perfil dedicado (`PerfilChrome/`), a sessão aprovada sobrevive entre execuções e o robô não
  pede MFA a cada rodada. O TMS, sem MFA, usa um perfil descartável.
- **Regras isoladas e testadas.** O que decide o status está em `regras.py` como funções puras;
  o robô só coleta texto das telas e chama essas funções. Os testes rodam sem navegador nem rede.
- **Gravação por linha exata.** Cada resultado vai para a linha da viagem, nunca "para todas as
  linhas do CPF" — esse atalho já transformou viagens aprovadas em reprovadas (ver histórico).
- **Falha técnica não reprova.** Erro no TMS segue para a plataforma; erro na plataforma mantém a
  viagem pendente e lista o CPF no fim da rodada.

## Resultado

Validação da etapa da planilha contra a auditoria manual das analistas
([docs/historico-correcoes.md](docs/historico-correcoes.md)):

Setembro de 2026: ~5,6 mil viagens no mês, das quais ~2,4 mil no escopo da auditoria (as demais
são de mercadorias isentas). Números arredondados.

| Indicador | Resultado |
|---|---|
| Viagens do gabarito pareadas linha a linha, sem chave duplicada | **100%** |
| Decididas direto pela regra, sem consulta manual | **85%** |
| Aprovações do robô que batem com a analista | **96%** |
| Aprovações que batem com a analista, antes → depois das correções | ~1,6 mil → ~1,9 mil (**+19%**) |
| Viagens com GR válida que a regra não reconhecia (iam para os robôs) | ~550 → ~240 (**−57%**) |
| Viagens auditadas fora do escopo das analistas | ~240 → ~40 (**−84%**) |

O que a regra não resolve vai para os robôs de consulta (TMS e plataforma de GR), não direto para uma
pessoa. A conferência também achou erro no gabarito: em parte das divergências havia consulta válida
da mesma placa que a analista não tinha visto. O tempo poupado ainda não foi medido.

## Estrutura

```
auditoria_gr.py              robô: orquestra planilha → TMS → plataforma de GR
regras.py                    regras de decisão (funções puras)
seletores.py                 seletores de tela do TMS e da plataforma (fictícios)
privacidade.py               máscaras de CPF/placa/nome para log
cofre.py                     segredos no Cofre do Windows (keyring)
apps-script/auditoria-gr.gs  Web App da planilha: tratamento + API autenticada
ferramentas/                 diagnóstico da busca na plataforma (só leitura)
testes/                      testes unitários offline
docs/                        regras de negócio e histórico de correções
```

## Instalação

Requisitos: Windows, Python 3.10+ (testado com 3.12), Google Chrome.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Atrás de proxy corporativo com inspeção TLS, o `pip` 24.2+ e o robô (via `truststore`) usam os
certificados do Windows — não é preciso `--trusted-host` nem desligar verificação.

## Configuração

**1. Apps Script**

1. Na planilha, *Extensões → Apps Script*; cole `apps-script/auditoria-gr.gs`. Ajuste `ABAS` e
   `CONFIG` (usuários VIP, mercadorias) para a sua operação.
2. Gere o token na máquina do robô: `python cofre.py gerar-token` (grava no Cofre e mostra uma vez).
3. No Apps Script: *Configurações do projeto → Propriedades do script → Adicionar*:
   `TOKEN_API` = o valor gerado. Limpe o terminal.
4. *Implantar → Nova implantação → App da Web*: **Executar como: Eu**; **Quem pode acessar:
   Qualquer pessoa** (necessário para o Python chamar sem OAuth; a proteção é o token).
   Em atualizações: *Gerenciar implantações → editar → Nova versão*, senão a URL serve o código antigo.
5. Opcional: rode `testarRegras()` no editor para conferir as regras da planilha.

**2. Robô**

```powershell
copy .env.exemplo .env        # preencha URL_TMS, LOGIN_TMS, URL_PLATAFORMA_GR, LOGIN_PLATAFORMA_GR
python cofre.py definir URL_WEB_APP
python cofre.py definir SENHA_TMS
python cofre.py definir SENHA_PLATAFORMA_GR
python cofre.py listar        # confere o que está no Cofre, sem mostrar valores
```

Segredos ficam **vazios** no `.env`; o `cofre.py` os preenche a partir do Cofre de Credenciais
do Windows depois que o `.env` é carregado.

## Como rodar

```powershell
python auditoria_gr.py                            # rodada normal
python auditoria_gr.py --reprocessar-reprovados   # só os "Reprovado - Sem consulta"
```

Na primeira execução (ou quando a sessão expirar) o Chrome da plataforma de GR para no login e
espera até 60 s pela aprovação do MFA no celular.

## Testes

```powershell
python -m unittest discover -s testes -v
```

33 testes, offline, só com dados fictícios: normalização de CPF/data/placa, seleção de linhas,
regra de agregado no TMS, leitura da linha da plataforma, decisão de aprovação (janela de datas,
placa, perfil, cidades) e máscaras de log. As regras da planilha (JavaScript) têm o equivalente em
`testarRegras()`, executado no editor do Apps Script.

## Limitações

- **RPA de tela:** os seletores do TMS e da plataforma de GR quebram quando as telas mudam.
  Nesta vitrine eles são **fictícios** e ficam todos em `seletores.py`: para usar o robô, troque
  pelos da sua tela (o fluxo em `auditoria_gr.py` não muda).
- **Casamento por nome + placa na planilha:** a exportação da gerenciadora entregava o CPF em
  notação científica; nome com grafia diferente não casa (vai para os robôs).
- **Uma janela de Chrome por vez**, sequencial: o tempo da rodada cresce com o número de CPFs.
- **MFA exige uma pessoa** quando a sessão do perfil persistente expira.
- **Divergências de critério** com as analistas registradas e decididas (agregado pela planilha,
  usuários VIP) — ver histórico.
- As regras JavaScript não rodam na suíte Python; dependem de `testarRegras()` no editor.

## Licença

Código publicado como portfólio, sem licença de uso: todos os direitos reservados.


---

## Autor

**Leonardo Machado Loureiro** · Engenharia de Produção (Escola Politécnica da USP) · automação de processos,
RPA, agentes de IA e dados · [LinkedIn](https://www.linkedin.com/in/leonardomloureiro/)
