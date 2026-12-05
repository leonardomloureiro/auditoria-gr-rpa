// =====================================================================
// AUDITORIA GR — Apps Script (planilha "Auditoria_de_Fretes")
// Publicado como Web App e usado como API REST pelo robô Python (sem gspread).
// Cada correção está marcada com [FIX n] — ver docs/historico-correcoes.md.
//
// SEGURANÇA
//  · Toda requisição precisa do campo "token" no CORPO JSON. O valor esperado fica em
//    Arquivo → Configurações do projeto → Propriedades do script → TOKEN_API.
//    Sem essa propriedade configurada, o script recusa TUDO (falha fechada).
//  · Por que no corpo e não num cabeçalho "Authorization": o objeto de evento que o Apps Script
//    entrega ao doPost/doGet (e.parameter, e.postData) não inclui os cabeçalhos HTTP da requisição.
//    Por que não na URL (?token=...): URL vai para histórico, logs de proxy e de execução.
//  · Leitura e escrita são por POST. O doGet não devolve dados.
//  · Respostas de erro são genéricas; o detalhe vai só para os registros de execução (console.error).
// =====================================================================

// ---------- CONFIGURAÇÃO (regras de negócio ficam aqui, não no meio do código) ----------
// Os valores de USUARIOS_VIP e das listas de mercadoria são EXEMPLOS fictícios — cada operação
// preenche com os seus.
var CONFIG = {
  LIMITE_VALOR: 15000,
  // [FIX 5] Janela da consulta GR em relação à DATA EMISSÃO.
  // Antes: só consulta feita 0 a 2 dias ANTES. As analistas também aceitam consulta
  // feita até 2 dias DEPOIS da emissão (CT-e emitido antes da saída do caminhão).
  DIAS_ANTES: 2,
  DIAS_DEPOIS: 2,
  // [FIX 4] Na aba GR PLATAFORMA, "cadastro" com status Com_perfil também é GR válida
  // para as analistas. Antes só "consulta" contava — era a maior fonte de divergência.
  TIPOS_GR_VALIDOS: ["CONSULTA", "CADASTRO"],
  USUARIOS_VIP: ["ANALISTA.A", "ANALISTA.B", "ANALISTA.C"],
  // [FIX 3] Isenção por mercadoria agora é por FAMÍLIA (contém), sem acento.
  // Antes era igualdade exata, e "GARRAFA CERVEJA 0,60L", "GERGELIM 40KG",
  // "PALETE PLASTICO FORNECEDOR", "TORTA DE ALGODAO MOIDA" etc. escapavam da isenção.
  MERCADORIAS_FAMILIA: [
    "MILHO", "SOJA", "SORGO", "FEIJAO", "DDG", "GARRAFA", "GARAFFA", "VASIL",
    "CAIXA PLAST", "PALET", "PALLET", "GERGELIM", "TORTA DE ALGODAO",
    "CLINQUER", "ESCORIA", "ADUBO", "MINERIO DE FERRO - LOTE A"
  ],
  // Contém a palavra da família, mas as analistas auditam mesmo assim.
  MERCADORIAS_EXCECAO: ["AMIDO DE MILHO"],
  LINHA_CABECALHO: 12,
  COL_STATUS: 21 // coluna U
};

// Nomes das abas da planilha
var ABAS = {
  BASE: 'Base Fretes - TMS',
  RESPONSAVEIS: 'Responsáveis',
  GR_PLATAFORMA: 'GR PLATAFORMA',
  GR_B: 'Gerenciadora B',
  RASTREAMENTO: 'Rastreamento (Jira)'
};

var TITULOS = [
  "DATA EMISSÃO", "numero", "numConhec", "NOME MOTORISTA", "CPF", "CAVALO",
  "PROPRIETÁRIO", "CLIENTE", "CID ORIGEM", "CIDADE DESTINO", "MERCADORIA",
  "VALOR MERCADORIA", "USUÁRIO", "DescTipoCte", "COORDENADOR", "BU",
  "Consulta Status Plataforma GR", "Consulta Data Plataforma GR", "Consulta Status GR B",
  "Consulta Data GR B", "STATUS GERAL", "Rastreamento"
];

// Únicos valores que o robô pode gravar em STATUS GERAL (bloqueia texto arbitrário/fórmula).
var STATUS_PERMITIDOS = [
  "Pendente", "Pendente Plataforma GR", "Agregado", "Erro TMS (Não Encontrado)",
  "Erro TMS (Falha técnica)", "Aprovado Geral", "Verificar Cidades Plataforma GR",
  "Reprovado - Sem consulta"
];

// =====================================================================
// AUTENTICAÇÃO E RESPOSTAS
// =====================================================================
function responderJSON(obj) {
  return ContentService.createTextOutput(JSON.stringify(obj)).setMimeType(ContentService.MimeType.JSON);
}

// Comparação em tempo constante (não revela, pelo tempo de resposta, quantos caracteres acertou).
function iguaisTempoConstante(a, b) {
  a = String(a); b = String(b);
  var diff = a.length ^ b.length;
  var n = Math.max(a.length, b.length);
  for (var i = 0; i < n; i++) diff |= (a.charCodeAt(i) || 0) ^ (b.charCodeAt(i) || 0);
  return diff === 0;
}

function tokenValido(recebido) {
  var esperado = PropertiesService.getScriptProperties().getProperty('TOKEN_API');
  if (!esperado || String(esperado).length < 32) return false; // sem token configurado (ou fraco): recusa tudo
  if (!recebido) return false;
  return iguaisTempoConstante(recebido, esperado);
}

// Erro de configuração da planilha: mensagem útil para quem opera (sem stack trace).
function ErroConfig(msg) { this.message = msg; this.name = 'ErroConfig'; }

// [FIX 12] Acha a aba mesmo com espaço sobrando ou maiúscula diferente ("Gerenciadora B " = "gerenciadora b").
// Se não achar, para com uma mensagem que diz qual aba falta.
function pegarAba(spreadsheet, nome) {
  var aba = spreadsheet.getSheetByName(nome);
  if (aba) return aba;
  var alvo = nome.trim().toUpperCase();
  var abas = spreadsheet.getSheets();
  for (var i = 0; i < abas.length; i++) {
    if (abas[i].getName().trim().toUpperCase() === alvo) return abas[i];
  }
  throw new ErroConfig("Aba '" + nome + "' não encontrada na planilha.");
}

// ---------- FUNÇÕES AUXILIARES ----------
function limparCPF(cpf) { return String(cpf).replace(/\D/g, ''); }
function cpf11(cpf) { var c = limparCPF(cpf); return (c.length > 0 && c.length < 11) ? c.padStart(11, '0') : c; }
function limparPlaca(placa) { return String(placa).toUpperCase().replace(/[^A-Z0-9]/g, ''); }

// [FIX 6] Nome sem acento e sem espaço duplo — antes "JOSÉ  SILVA" ≠ "JOSE SILVA".
function normNome(s) {
  return String(s).normalize('NFD').replace(/[̀-ͯ]/g, '')
    .toUpperCase().replace(/\s+/g, ' ').trim();
}

// [FIX 1] Valor: se o Sheets já entrega número, usa direto. Antes, 9999.5 virava
// "99995" (o código tirava o ponto decimal) e passava do limite de 15000.
function paraNumero(v) {
  if (typeof v === 'number') return v;
  var s = String(v).replace(/R\$/gi, '').trim();
  if (s.indexOf(',') !== -1) s = s.replace(/\./g, '').replace(',', '.');
  return parseFloat(s);
}

// As datas em texto desta base vêm como M/D/AAAA (padrão US). Se o primeiro número
// for > 12 é D/M/AAAA. Datas já reconhecidas pelo Sheets chegam como Date.
function converterParaData(valor) {
  if (!valor) return null;
  if (valor instanceof Date) return new Date(valor.getFullYear(), valor.getMonth(), valor.getDate());
  var partes = String(valor).trim().split(/[-/]/);
  if (partes.length === 3) {
    var p1 = parseInt(partes[0], 10), p2 = parseInt(partes[1], 10), p3 = parseInt(partes[2], 10);
    if (isNaN(p1) || isNaN(p2) || isNaN(p3)) return null;
    if (p1 > 1000) return new Date(p1, p2 - 1, p3);
    if (p1 > 12) return new Date(p3, p2 - 1, p1);
    return new Date(p3, p1 - 1, p2);
  }
  return null;
}

function formatarDataRetorno(data) {
  if (!data) return "";
  return String(data.getDate()).padStart(2, '0') + '/' + String(data.getMonth() + 1).padStart(2, '0') + '/' + data.getFullYear();
}

function dataISO(data) {
  if (!data) return "";
  return data.getFullYear() + '-' + String(data.getMonth() + 1).padStart(2, '0') + '-' + String(data.getDate()).padStart(2, '0');
}

var MS_DIA = 1000 * 3600 * 24;
function diffDias(emissao, consulta) { return Math.round((emissao.getTime() - consulta.getTime()) / MS_DIA); }
function dentroDaJanela(d) { return d >= -CONFIG.DIAS_DEPOIS && d <= CONFIG.DIAS_ANTES; }

function mercadoriaIsenta(mercadoria) {
  var m = normNome(mercadoria);
  for (var e = 0; e < CONFIG.MERCADORIAS_EXCECAO.length; e++) {
    if (m.indexOf(CONFIG.MERCADORIAS_EXCECAO[e]) !== -1) return false;
  }
  for (var f = 0; f < CONFIG.MERCADORIAS_FAMILIA.length; f++) {
    if (m.indexOf(CONFIG.MERCADORIAS_FAMILIA[f]) !== -1) return true;
  }
  return false;
}

// =====================================================================
// TRATAMENTO PRINCIPAL
// =====================================================================
function rodarTratamentoRPA() {
  var spreadsheet = SpreadsheetApp.getActiveSpreadsheet();
  var abaBase = pegarAba(spreadsheet, ABAS.BASE);
  var abaResp = pegarAba(spreadsheet, ABAS.RESPONSAVEIS);
  var abaGR = pegarAba(spreadsheet, ABAS.GR_PLATAFORMA);
  var abaGrB = pegarAba(spreadsheet, ABAS.GR_B);
  var abaJira = pegarAba(spreadsheet, ABAS.RASTREAMENTO);
  abaBase.getRange(CONFIG.LINHA_CABECALHO, 1, 1, TITULOS.length).setValues([TITULOS]);

  var ultimaLinhaBase = abaBase.getLastRow();
  if (ultimaLinhaBase < 13) return;

  var dadosBase = abaBase.getRange(13, 1, ultimaLinhaBase - 12, 14).getValues();
  var dadosResp = abaResp.getDataRange().getValues();
  var dadosGR = abaGR.getDataRange().getValues();
  var dadosGrB = abaGrB.getDataRange().getValues();
  var dadosJira = abaJira.getDataRange().getValues();

  // CPF com 11 dígitos (zeros à esquerda) — gravado de volta para o Python ler
  var cpfsParaEscrever = [];
  for (var i = 0; i < dadosBase.length; i++) {
    dadosBase[i][4] = cpf11(String(dadosBase[i][4]).trim());
    cpfsParaEscrever.push([dadosBase[i][4]]);
  }
  if (cpfsParaEscrever.length > 0) abaBase.getRange(13, 5, cpfsParaEscrever.length, 1).setValues(cpfsParaEscrever);

  var mapResponsaveis = {};
  for (var i = 1; i < dadosResp.length; i++) {
    var usuario = String(dadosResp[i][0]).toUpperCase().trim();
    if (usuario) mapResponsaveis[usuario] = { coordenador: dadosResp[i][2], bu: dadosResp[i][4] };
  }

  var setJira = new Set();
  for (var i = 1; i < dadosJira.length; i++) {
    var resumo = normNome(dadosJira[i][2]);
    if (resumo) setJira.add(resumo);
  }

  // [FIX 7] Índices por nome: lê a aba GR uma vez em vez de varrer tudo a cada linha.
  // ATENÇÃO: a coluna cpf_motorista da aba GR PLATAFORMA chega estragada (notação científica,
  // ex. 1230000000), por isso o casamento continua sendo por NOME + PLACA. Ver correções.
  var grPorNome = {};
  for (var j = 1; j < dadosGR.length; j++) {
    var tipoGR = String(dadosGR[j][7]).toUpperCase().trim();
    var statusGR = String(dadosGR[j][9]).toUpperCase().trim();
    if (CONFIG.TIPOS_GR_VALIDOS.indexOf(tipoGR) === -1 || statusGR !== "COM_PERFIL") continue;
    var nomeGR = normNome(dadosGR[j][11]);
    if (!grPorNome[nomeGR]) grPorNome[nomeGR] = [];
    grPorNome[nomeGR].push({ placas: limparPlaca(dadosGR[j][12]), data: converterParaData(dadosGR[j][1]) });
  }
  var grBPorNome = {};
  for (var k = 1; k < dadosGrB.length; k++) {
    var nomeB = normNome(dadosGrB[k][3]);
    if (!grBPorNome[nomeB]) grBPorNome[nomeB] = [];
    grBPorNome[nomeB].push({ cpf: cpf11(dadosGrB[k][2]), placa: limparPlaca(dadosGrB[k][5]), data: converterParaData(dadosGrB[k][1]) });
  }

  // ---------- FASE 1: aprovados diretos (valor, VIP, mercadoria) ----------
  var aprovadosFase1 = new Array(dadosBase.length).fill(false);
  for (var i = 0; i < dadosBase.length; i++) {
    var linha = dadosBase[i];
    var valorMercadoria = paraNumero(linha[11]);
    var usuarioBase = String(linha[12]).toUpperCase().trim();
    if (!isNaN(valorMercadoria) && valorMercadoria <= CONFIG.LIMITE_VALOR) aprovadosFase1[i] = true;
    else if (CONFIG.USUARIOS_VIP.indexOf(usuarioBase) !== -1) aprovadosFase1[i] = true;
    else if (mercadoriaIsenta(linha[10])) aprovadosFase1[i] = true;
  }

  // ---------- FASE 2: agregado pela própria planilha (>= 5 datas, mesmo CPF + cavalo) ----------
  var historicoViagens = {};
  for (var i = 0; i < dadosBase.length; i++) {
    if (aprovadosFase1[i]) continue;
    var cpf = dadosBase[i][4];
    var cavalo = limparPlaca(dadosBase[i][5]);
    var dataEmissao = converterParaData(dadosBase[i][0]);
    if (cpf && cavalo && dataEmissao) {
      var chave = cpf + "_" + cavalo;
      if (!historicoViagens[chave]) historicoViagens[chave] = new Set();
      historicoViagens[chave].add(dataEmissao.getTime());
    }
  }
  var agregadosAprovados = new Set();
  for (var chave in historicoViagens) {
    var datas = Array.from(historicoViagens[chave]).sort(function (a, b) { return a - b; });
    for (var k = 0; k + 4 < datas.length; k++) {
      if ((datas[k + 4] - datas[k]) / MS_DIA <= 365) { agregadosAprovados.add(chave); break; }
    }
  }

  // ---------- FASE 3: consultas GR já registradas (plataforma de GR e gerenciadora B) ----------
  var resultadosParaEscrever = [];
  for (var i = 0; i < dadosBase.length; i++) {
    var linha = dadosBase[i];
    var dataEmissao = converterParaData(linha[0]);
    var nomeMotorista = normNome(linha[3]);
    var cpfBase = linha[4];
    var cavaloBase = limparPlaca(linha[5]);
    var usuarioBase = String(linha[12]).toUpperCase().trim();
    var respInfo = mapResponsaveis[usuarioBase] || { coordenador: "", bu: "" };

    var statusPlataforma = 0, dataPlataformaStr = "", statusGrB = 0, dataGrBStr = "";
    var statusGeral = "Pendente";
    var rastreamento = setJira.has(nomeMotorista) ? String(linha[3]).trim() : "Não Encontrado";

    if (aprovadosFase1[i]) {
      statusGeral = "Aprovado Direto";
    } else if (agregadosAprovados.has(cpfBase + "_" + cavaloBase)) {
      statusGeral = "Agregado"; // [FIX 8] antes saía como "Aprovado Direto", escondendo o motivo
    } else {
      // --- Plataforma de GR (aba GR PLATAFORMA) ---
      dataPlataformaStr = "Fora do Prazo";
      var melhorPlat = null;
      var candidatosGR = cavaloBase ? (grPorNome[nomeMotorista] || []) : []; // [FIX 9] placa vazia não casa com tudo
      for (var j = 0; j < candidatosGR.length; j++) {
        if (candidatosGR[j].placas.indexOf(cavaloBase) === -1) continue;
        statusPlataforma++;
        var dtGR = candidatosGR[j].data;
        if (dtGR && dataEmissao) {
          var d = diffDias(dataEmissao, dtGR);
          if (dentroDaJanela(d) && (!melhorPlat || Math.abs(d) < melhorPlat.abs)) melhorPlat = { abs: Math.abs(d), data: dtGR };
        }
      }
      if (melhorPlat) dataPlataformaStr = formatarDataRetorno(melhorPlat.data);

      // --- Gerenciadora B ---
      // [FIX 10] Antes a gerenciadora B só era olhada se NÃO existisse nenhuma consulta na plataforma;
      // quem tinha consulta vencida na plataforma e consulta válida na gerenciadora B ficava reprovado.
      var melhorB = null;
      if (!melhorPlat) {
        var candidatosB = cavaloBase ? (grBPorNome[nomeMotorista] || []) : [];
        for (var k = 0; k < candidatosB.length; k++) {
          var s = candidatosB[k];
          if (s.cpf !== cpfBase || s.placa !== cavaloBase) continue;
          statusGrB++;
          if (s.data && dataEmissao) {
            var d2 = diffDias(dataEmissao, s.data);
            if (dentroDaJanela(d2) && (!melhorB || Math.abs(d2) < melhorB.abs)) melhorB = { abs: Math.abs(d2), data: s.data };
          }
        }
        dataGrBStr = melhorB ? formatarDataRetorno(melhorB.data) : (statusGrB > 0 ? "Fora do Prazo" : "");
      }

      if (melhorPlat || melhorB) statusGeral = "Aprovado";
    }

    resultadosParaEscrever.push([
      respInfo.coordenador, respInfo.bu, statusPlataforma, dataPlataformaStr,
      statusGrB, dataGrBStr, statusGeral, rastreamento
    ]);
  }
  abaBase.getRange(13, 15, resultadosParaEscrever.length, 8).setValues(resultadosParaEscrever);
}

// =====================================================================
// API QUE O PYTHON CHAMA — tudo por POST, com token no corpo JSON
//   {"token": "...", "acao": "ler"}                -> devolve a aba base (lista de linhas)
//   {"token": "...", "acao": "tratar"}             -> roda o tratamento e devolve a aba base
//   {"token": "...", "acao": "atualizar", ...}     -> grava STATUS GERAL nas linhas indicadas
// =====================================================================
function doGet(e) {
  // Leitura por GET exigiria o token na URL. Fechado de propósito.
  return responderJSON({ erro: "Use POST." });
}

function doPost(e) {
  var params;
  try {
    params = JSON.parse(e && e.postData ? e.postData.contents : "");
  } catch (errJson) {
    return responderJSON({ erro: "Requisição inválida." });
  }
  if (!params || !tokenValido(params.token)) {
    return responderJSON({ erro: "Não autorizado." });
  }

  try {
    if (params.acao === "ler" || params.acao === "tratar") return responderDados(params.acao);
    if (params.acao === "atualizar") return atualizarStatus(params);
    return responderJSON({ erro: "Ação desconhecida." });
  } catch (err) {
    // [FIX 12] O erro volta como JSON {"erro": "..."} para o Python mostrar no log —
    // mas sem stack trace. Erro de configuração (aba faltando) volta com a mensagem; o resto, genérico.
    console.error(err && err.stack ? err.stack : err);
    if (err instanceof ErroConfig) return responderJSON({ erro: err.message });
    return responderJSON({ erro: "Erro interno. Veja os registros de execução do Apps Script." });
  }
}

function responderDados(acao) {
  if (acao === "tratar") rodarTratamentoRPA();
  var abaBase = pegarAba(SpreadsheetApp.getActiveSpreadsheet(), ABAS.BASE);
  var dados = abaBase.getDataRange().getValues();
  // [FIX 11] DATA EMISSÃO sai sempre como "AAAA-MM-DD". Antes, data digitada como texto
  // ("9/25/2026") chegava crua no Python, que não convertia — e a viagem era reprovada
  // na plataforma de GR sem nem comparar a data.
  for (var i = CONFIG.LINHA_CABECALHO; i < dados.length; i++) {
    var d = converterParaData(dados[i][0]);
    if (d) dados[i][0] = dataISO(d);
  }
  return responderJSON(dados);
}

// =====================================================================
// RECEBE ATUALIZAÇÕES DO PYTHON
// [FIX 2] Antes, sem "linha_sheet", o status era gravado em TODAS as linhas do CPF —
// inclusive as já "Aprovado"/"Aprovado Direto". Era assim que viagem aprovada virava
// "Pendente Plataforma GR" e depois "Reprovado - Sem consulta".
// Agora: o Python manda as linhas exatas ("linhas_sheet"). O modo por CPF só existe
// como compatibilidade e só mexe em linhas cujo status atual está em "somente_se_status".
// =====================================================================
function atualizarStatus(params) {
  var novoStatus = String(params.status || "");
  if (STATUS_PERMITIDOS.indexOf(novoStatus) === -1) return responderJSON({ erro: "Status não permitido." });

  var abaBase = pegarAba(SpreadsheetApp.getActiveSpreadsheet(), ABAS.BASE);
  var ultima = abaBase.getLastRow();

  var linhas = [];
  if (params.linhas_sheet && params.linhas_sheet.length) linhas = params.linhas_sheet;
  else if (params.linha_sheet) linhas = [params.linha_sheet];

  if (linhas.length) {
    // Só linhas de dados existentes: nunca o cabeçalho nem fora da tabela.
    for (var v = 0; v < linhas.length; v++) {
      var n0 = Number(linhas[v]);
      if (!(n0 % 1 === 0 && n0 > CONFIG.LINHA_CABECALHO && n0 <= ultima)) return responderJSON({ erro: "Linha inválida." });
    }
    for (var n = 0; n < linhas.length; n++) abaBase.getRange(Number(linhas[n]), CONFIG.COL_STATUS).setValue(novoStatus);
    return responderJSON({ status: "sucesso", linhas: linhas.length });
  }

  var permitidos = params.somente_se_status || ["Pendente"];
  var cpfBusca = cpf11(params.cpf);
  var data = abaBase.getDataRange().getValues();
  var atualizadas = 0;
  for (var i = CONFIG.LINHA_CABECALHO; i < data.length; i++) {
    if (cpfBusca && cpf11(data[i][4]) === cpfBusca && permitidos.indexOf(String(data[i][CONFIG.COL_STATUS - 1]).trim()) !== -1) {
      abaBase.getRange(i + 1, CONFIG.COL_STATUS).setValue(novoStatus);
      atualizadas++;
    }
  }
  return responderJSON({ status: "sucesso", linhas: atualizadas });
}

// =====================================================================
// UTILITÁRIOS DE OPERAÇÃO (rodar pelo editor do Apps Script)
// =====================================================================

// O TOKEN_API NÃO é gerado aqui (um console.log deixaria o valor nos registros de execução).
// Gere com `python cofre.py gerar-token` e cole em Configurações do projeto → Propriedades do script.

// Testes rápidos das regras puras deste arquivo, sem tocar na planilha. Rode pelo editor.
function testarRegras() {
  var falhas = [];
  function ok(cond, nome) { if (!cond) falhas.push(nome); }
  ok(mercadoriaIsenta("Soja em grãos") === true, "soja isenta");
  ok(mercadoriaIsenta("GARRAFA CERVEJA 0,60L") === true, "garrafa isenta (família)");
  ok(mercadoriaIsenta("AMIDO DE MILHO") === false, "amido de milho é exceção");
  ok(mercadoriaIsenta("BOBINA DE AÇO") === false, "aço não isento");
  ok(paraNumero(9999.5) === 9999.5, "número fica número");
  ok(paraNumero("R$ 15.000,50") === 15000.5, "texto BR");
  ok(dataISO(converterParaData("9/25/2026")) === "2026-09-25", "M/D/AAAA");
  ok(dataISO(converterParaData("25/09/2026")) === "2026-09-25", "D/M/AAAA");
  ok(dataISO(converterParaData("2026-09-25")) === "2026-09-25", "ISO");
  ok(dentroDaJanela(2) && dentroDaJanela(-2) && !dentroDaJanela(3) && !dentroDaJanela(-3), "janela ±2");
  ok(cpf11("1234567890") === "01234567890", "cpf11 completa zeros");
  ok(iguaisTempoConstante("abc", "abc") && !iguaisTempoConstante("abc", "abd") && !iguaisTempoConstante("abc", "abcd"), "comparação de token");
  console.log(falhas.length ? "FALHAS: " + falhas.join(", ") : "Todas as regras OK.");
}
