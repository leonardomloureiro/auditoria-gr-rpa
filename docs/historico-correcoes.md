# Histórico de correções — validação contra o gabarito das analistas

Comparação da planilha produzida pelo robô com a planilha auditada à mão pelas analistas, linha a
linha, pela chave `numero` + `numConhec` (número da viagem + número do CT-e).
Todas as viagens do gabarito foram pareadas, sem chave duplicada.

> Os arquivos de divergência linha a linha usados nesta análise contêm dados reais de motoristas
> e **não fazem parte deste repositório**. Os números abaixo são de setembro de 2026, arredondados.

## Qual é o gabarito de verdade

A planilha das analistas marcava "FALTA CONSULTA" em muitas viagens que **não foram auditadas**:
eram justamente as de mercadorias isentas (milho, soja, garrafa etc.). O universo que as analistas
realmente auditam é a **Base Real** (~2,4 mil viagens no mês), e toda a comparação usa esse universo.

## Resultado (etapa da planilha, antes dos robôs TMS / plataforma de GR)

| Base Real (viagens com veredito) | Efeito das correções |
|---|---|
| Aprovadas e batem com a analista | **subiu** |
| Aprovadas, mas a analista diz SEM GR | subiu pouco |
| Vão para os robôs e a analista achou GR | **caiu** |
| Vão para os robôs e a analista não achou GR | caiu pouco |
| Viagens auditadas pelo robô mas não pelas analistas | **caiu bastante** |

Valores antes × depois, arredondados:

| Indicador | Antes | Depois |
|---|---|---|
| Aprovadas e batem com a analista | ~1,6 mil | ~1,9 mil (+19%) |
| Vão para os robôs e a analista achou GR | ~550 | ~240 (−57%) |
| Auditadas pelo robô mas não pelas analistas | ~240 | ~40 (−84%) |

Depois das correções, 96% das aprovações do robô batem com a analista e 85% das viagens com veredito
são decididas direto pela regra.

Esses resultados vêm de uma porta linha a linha do Apps Script para Python. A porta da versão antiga
reproduziu integralmente as colunas de resultado da planilha original, o que dá confiança de
que a comparação mede o código de verdade.

## Defeitos corrigidos

### Apps Script (`apps-script/auditoria-gr.gs`)
| # | Defeito | Efeito medido |
|---|---|---|
| 2 | `doPost` sem `linha_sheet` gravava o status em **todas** as linhas do CPF | Viagem já aprovada virava pendente / reprovada. Na aba principal, viagens "Aprovado" e "Aprovado Direto" viraram pendentes; na cópia de teste, aprovadas viraram "Reprovado" e "Erro TMS" |
| 3 | Isenção por mercadoria usava igualdade exata | "GARRAFA CERVEJA 0,60L", "GERGELIM 40KG", "PALETE PLASTICO FORNECEDOR", "TORTA DE ALGODAO MOIDA" etc. eram auditadas |
| 4 | Só `tipo = consulta` contava como GR; `cadastro` + `Com_perfil` era ignorado | Maior fonte de divergência: muitas viagens com GR segundo as analistas |
| 5 | Janela da consulta só 0 a 2 dias **antes** | As analistas aceitam até 2 dias **depois** da emissão (mais acertos) |
| 10 | Gerenciadora B só era olhada se não houvesse **nenhuma** consulta na plataforma | Quem tinha consulta vencida na plataforma e válida na gerenciadora B ficava pendente |
| 1 | Valor: `9999.5` virava `99995` (o código tirava o ponto decimal de um número) | Não aparecia nesta base, mas quebraria em outro mês |
| 6, 9 | Nome sem normalizar acento/espaço; placa vazia casava com qualquer placa | Casos pontuais |
| 7 | Aba de consultas varrida inteira para cada viagem | Índice por nome, lido uma vez |
| 8 | Agregado pela planilha saía como "Aprovado Direto" | Agora sai "Agregado" (o motivo fica visível) |
| 11 | `doGet` mandava a data como estava; texto "9/25/2026" chegava cru no Python | Agora sempre sai `AAAA-MM-DD` |
| 12 | Aba com espaço no fim do nome quebrava o script (`getSheetByName` = null) | `pegarAba()` tolera espaço/maiúscula e, se faltar aba, diz qual |

### Python (`auditoria_gr.py` / `regras.py`)
| # | Defeito | Correção |
|---|---|---|
| P1 | TMS atualizava por CPF (ver #2) | Envia as linhas exatas que estavam "Pendente" |
| P2 | Data em texto nunca batia na plataforma: virava "Reprovado - Sem consulta" | `para_data()` entende ISO, `M/D/AAAA` e `D/M/AAAA` |
| P3 | Após 2 falhas no TMS, a linha ficava "Pendente" em silêncio | Marca "Erro TMS (Falha técnica)" e manda para a plataforma |
| P4 | "Erro TMS" não ia para a plataforma | Vai: a maioria das viagens com "Erro TMS" tinha GR segundo as analistas |
| P5 | Janela 0..2 | Mesma do Apps Script (`DIAS_ANTES` / `DIAS_DEPOIS`) |
| P6 | TMS contava viagens por texto da célula (pode incluir hora) | Conta por dia |
| P7 | Tabela vazia (site lento) virava reprovação na hora | Espera mais 8s antes de concluir |
| P8 | Placa vazia casava com tudo | Bloqueado |
| P9 | `formatar_cpf("012.345.678-90")` dava `00000000012` | Corrigido |
| P10 | Após 2 falhas na plataforma, o CPF ficava pendente sem aviso | Continua pendente, mas é listado no fim da rodada |
| P11 | Erro do Apps Script aparecia só como "o Google devolveu um erro" | O log mostra a mensagem do script |
| P12 | CPF que perdeu o zero à esquerda no Sheets | Pesquisa com 11 dígitos e, se não achar, sem os zeros (TMS e plataforma) |
| P13 | Limpeza do campo de busca não era conferida: o CPF novo podia ser digitado colado no anterior | Confere o campo vazio antes e o valor digitado depois |
| P14 | Reprocessar exigia rodar tudo de novo | `--reprocessar-reprovados` passa só os "Reprovado - Sem consulta" de novo por TMS + plataforma |
| P15 | O site redesenha o campo de busca durante a digitação (React); o Enter quebrava, o Chrome reiniciava e pedia MFA de novo, em loop | Reencontra o campo antes do Enter e tenta até 4x sem reiniciar |
| P16 | O log de erro não dizia qual erro aconteceu | Tipo + primeira linha da mensagem (sem URL) |

## Decisões em aberto registradas na época

1. **Agregado pela planilha.** A regra "≥ 5 datas com o mesmo CPF + cavalo" marca agregado algumas
   viagens que as analistas marcaram SEM GR. Nos outros casos a regra acerta, com alta concordância.
   **Decisão do dono do processo: a regra fica** — a divergência é a analista não ter observado o
   histórico.
2. **GR na aba, mas a analista marcou SEM GR.** Em quase todas há consulta com perfil da mesma placa
   0 a 2 dias antes da emissão. Parece erro do gabarito. Parte delas são consultas da gerenciadora B
   do mesmo dia, que as analistas não aceitaram.
3. **Parte das viagens depende dos robôs.** A analista achou GR, mas não na aba exportada: muitas têm
   nome que não existe na aba (consulta feita fora do mês ou com outra grafia). Só se valida rodando
   os robôs.
4. **Um cliente siderúrgico** de bobina e placa de aço: as analistas auditaram umas viagens e não
   outras. Não foi encontrada regra.
5. **Um usuário VIP:** as analistas auditaram algumas viagens dele. O robô aprova direto. O
   resultado é o mesmo, mas a regra difere.

## Lições para implantar

1. Depois de colar o `.gs`, é preciso **Implantar → Gerenciar implantações → editar → Nova versão**.
   Sem isso a URL do Web App continua servindo o código antigo.
2. Na exportação da aba de consultas, a coluna de CPF chegava em notação científica e ficava inútil;
   por isso o casamento é por nome + placa. Exportar a coluna como **texto** permitiria casar por CPF.
3. Existia uma versão avulsa antiga do robô da plataforma, ainda com o defeito #2. Ela **não** está
   neste repositório.
