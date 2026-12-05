# Regras de aprovação — em linguagem de negócio

**O que se audita:** toda viagem precisa ter o motorista checado por uma gerenciadora de risco
(GR) antes de sair. A consulta mostra se o motorista tem **perfil securitário**, ou seja, se a
seguradora aceita a carga com ele. A auditoria confere, viagem por viagem, se essa consulta
existiu, se foi feita perto da data da viagem e se é do mesmo motorista e do mesmo caminhão.

A decisão acontece em três etapas, nesta ordem. Uma viagem aprovada numa etapa não passa pelas seguintes.

```
Planilha (Apps Script)          TMS (robô)                    Plataforma de GR (robô)
──────────────────────          ──────────                    ───────────────────────
Aprovado Direto  ◄─ isenção     Agregado ◄─ histórico         Aprovado Geral
Agregado         ◄─ planilha    Erro TMS ─┐                   Verificar Cidades
Aprovado         ◄─ consulta              ├─► vai para ──►     Reprovado - Sem consulta
Pendente ──────────────────────► Pendente Plataforma GR ┘
```

---

## Etapa 1 — Tratamento na planilha (`apps-script/auditoria-gr.gs`)

Roda uma vez por rodada, quando nenhuma viagem ainda tem status de robô.

### 1.1 Isenções → **Aprovado Direto**

A viagem é aprovada sem consulta se **qualquer** uma valer:

| Regra | Detalhe |
|---|---|
| Valor da mercadoria até **R$ 15.000** | O valor é lido como número; textos `R$ 15.000,50` também são entendidos |
| Viagem lançada por um **usuário VIP** | Lista configurável (`CONFIG.USUARIOS_VIP`) |
| **Mercadoria isenta** | Por família: basta o nome *conter* a palavra (sem acento): milho, soja, sorgo, feijão, DDG, garrafa, vasilhame, caixa plástica, palete, gergelim, torta de algodão, clínquer, escória, adubo, minério (lote configurado). **Exceção:** "amido de milho" contém "milho" mas é auditado |

### 1.2 Agregado pela planilha → **Agregado**

Mesmo CPF + mesmo cavalo (placa do caminhão) com **5 ou mais datas de emissão diferentes** dentro
de 365 dias na própria planilha. Motorista recorrente da casa: dispensa nova consulta.

### 1.3 Consulta já registrada → **Aprovado**

As consultas exportadas das gerenciadoras ficam em abas da planilha. A viagem é aprovada se houver
consulta que satisfaça **tudo**:

- mesmo **nome** do motorista (sem acento, sem espaço duplo) e mesma **placa** do cavalo;
- tipo **consulta** ou **cadastro**, com status **com perfil**;
- feita entre **2 dias antes e 2 dias depois** da emissão do CT-e.

A plataforma de GR é olhada primeiro; se ela não tiver consulta válida, olha-se a gerenciadora B
(que exige também o mesmo CPF).

Placa vazia na planilha **nunca** casa com consulta nenhuma.

Quem não se encaixou em nada fica **Pendente** e segue para o robô.

---

## Etapa 2 — Histórico no TMS (robô, `regras.status_pelo_historico_tms`)

Para cada motorista **Pendente**, o robô pesquisa o CPF no TMS e lista os CT-es **autorizados**
do **último ano**.

| Situação | Status |
|---|---|
| CPF não existe no TMS (tenta com 11 dígitos e sem zeros à esquerda) | **Erro TMS (Não Encontrado)** |
| Alguma placa aparece em **5 ou mais dias diferentes** | **Agregado** |
| Menos que isso, ou nenhum CT-e | **Pendente Plataforma GR** |
| O TMS falhou 2 vezes seguidas para esse CPF | **Erro TMS (Falha técnica)** |

Vários CT-es no mesmo dia contam como **um** dia.
Todos os status de erro também seguem para a etapa 3: um erro técnico não pode reprovar a viagem.

---

## Etapa 3 — Consulta na plataforma de GR (robô, `regras.avaliar_viagem`)

O robô pesquisa o CPF na plataforma e lê a lista de consultas. Cada viagem da planilha é comparada
com **cada** consulta:

| Data da consulta (±2 dias da emissão) | Placa contida | Com perfil securitário | Origem **e** destino batem | Resultado |
|---|---|---|---|---|
| sim | sim | sim | sim | **Aprovado Geral** (para de procurar) |
| sim | sim | sim | não | **Verificar Cidades Plataforma GR** (uma pessoa decide) |
| qualquer outra combinação | | | | não serve |

- Se nenhuma consulta serve: **Reprovado - Sem consulta**.
- Se a pesquisa não retorna nada (depois de esperar a página mais 8 segundos): **Reprovado - Sem consulta**.
- Se o robô falhar 2 vezes no mesmo CPF, a viagem **continua pendente** e o CPF é listado no fim da
  rodada para nova execução — falha técnica não vira reprovação.
- Cidades são comparadas sem acento, sem espaço e sem pontuação ("Santarém - PA" = "SANTAREMPA");
  basta a cidade da planilha estar contida no texto da plataforma.

### Reprocessar reprovados

`python auditoria_gr.py --reprocessar-reprovados` pega só as viagens **Reprovado - Sem consulta**
e repete as etapas 2 e 3 (podem virar Agregado ou Aprovado Geral). Nenhuma outra linha é tocada.

---

## Garantias de integridade

- Cada resultado é gravado **na linha exata** da viagem, nunca "em todas as linhas do CPF" — isso
  já fez viagens aprovadas voltarem a pendentes (ver `historico-correcoes.md`, #2 e P1).
- O Apps Script só aceita gravar os status da lista acima e só em linhas de dados existentes.
- Datas em texto (`9/25/2026`, `25/09/2026`) e datas reais do Sheets são tratadas do mesmo jeito
  nos dois lados (Apps Script e Python).

## Parâmetros (onde mudar)

| Parâmetro | Valor | Onde |
|---|---|---|
| Limite de valor para isenção | R$ 15.000 | `CONFIG.LIMITE_VALOR` (.gs) |
| Janela da consulta | 2 dias antes / 2 dias depois | `CONFIG.DIAS_ANTES/DEPOIS` (.gs) **e** `DIAS_ANTES/DEPOIS` (`regras.py`) — mudar nos dois |
| Mínimo de datas para agregado | 5 | `.gs` (planilha, 365 dias) e `MINIMO_DIAS_AGREGADO` (`regras.py`, TMS, último ano) |
| Usuários VIP / mercadorias isentas | listas | `CONFIG` (.gs) — os valores no repositório são fictícios |
