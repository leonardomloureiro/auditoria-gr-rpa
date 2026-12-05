"""
DIAGNÓSTICO DA BUSCA NA PLATAFORMA DE GR — só LÊ o site, não grava nada na planilha.

Pesquisa alguns CPFs que o robô reprovou ("Reprovado - Sem consulta") mas que as analistas
marcaram "GR ENCONTRADA", do mesmo jeito que o robô pesquisa. Para cada caso, salva:
  - o texto completo de cada linha da tabela (o que o regex do robô enxerga)
  - o que o regex extraiu (todas as datas, placa, perfil)
  - qualquer texto de paginação / total de resultados
  - um print da tela

Os casos NÃO ficam no código: vêm de um arquivo local `casos_diagnostico.csv` (fora do git), com
cabeçalho `cpf;emissao;placa;nome`, por exemplo:
    cpf;emissao;placa;nome
    12345678909;01/09/2026;ABC1D23;MOTORISTA EXEMPLO

Como rodar (na raiz do repositório):
    python ferramentas/diagnostico_plataforma.py [caminho/do/casos.csv]
Resultado: pasta "diagnostico_plataforma/" (fora do git) com relatorio.txt + prints .png.
ATENÇÃO: o relatório e os prints contêm dados pessoais da tela da plataforma. Não anexe em
chamado nem mande por chat; apague a pasta quando terminar.
"""
import csv
import os
import re
import sys
import time
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))

from selenium.webdriver.common.keys import Keys  # noqa: E402

import auditoria_gr as bot  # noqa: E402  (só carrega as funções; o fluxo principal está protegido por __main__)
import seletores as S  # noqa: E402  (seletores fictícios; troque pelos da sua tela)
from privacidade import mascarar_cpf  # noqa: E402

ARQ_CASOS = Path(sys.argv[1]) if len(sys.argv) > 1 else RAIZ / "casos_diagnostico.csv"
if not ARQ_CASOS.exists():
    print(f"Arquivo de casos não encontrado: {ARQ_CASOS.name}. Veja o cabeçalho deste script.")
    sys.exit(1)
with open(ARQ_CASOS, encoding="utf-8") as f:
    CASOS = [(r["cpf"].strip(), r["emissao"].strip(), r["placa"].strip(), r["nome"].strip())
             for r in csv.DictReader(f, delimiter=";")]

SAIDA = RAIZ / "diagnostico_plataforma"
SAIDA.mkdir(exist_ok=True)
rel = open(SAIDA / "relatorio.txt", "w", encoding="utf-8")


def R(linha_tela, linha_arquivo=None):
    """Tela: versão sem dado pessoal. Arquivo local: versão completa (para diagnosticar)."""
    print(linha_tela)
    rel.write((linha_arquivo if linha_arquivo is not None else linha_tela) + "\n"); rel.flush()


bot.conferir_configuracao()
bot.iniciar_navegador(True)
bot.login_plataforma_gr()
nav = bot.navegador

for n, (cpf, emissao, placa, nome) in enumerate(CASOS, 1):
    R("\n" + "=" * 80)
    R(f"CASO {n} | CPF {mascarar_cpf(cpf)} | emissão {emissao}",
      f"CASO {n} | CPF {cpf} | {nome} | emissão {emissao} | placa {placa}")
    try:
        campo = bot.esperar_visivel(*S.PLATAFORMA_CAMPO_BUSCA, "Busca")
        campo.send_keys(Keys.CONTROL + "a"); campo.send_keys(Keys.DELETE); time.sleep(0.5)
        campo.send_keys(cpf); time.sleep(1); campo.send_keys(Keys.ENTER)
        time.sleep(10)  # bem mais que o robô, para descartar lentidão

        linhas = nav.find_elements(*S.PLATAFORMA_LINHAS_CONSULTA)
        R(f"Linhas na tabela: {len(linhas)}")
        for i, tr in enumerate(linhas, 1):
            txt = tr.get_attribute("innerText") or tr.text or ""
            m = re.search(r'Placa:\s*([A-Z0-9]+)', txt, re.IGNORECASE)
            datas = re.findall(r'\d{2}/\d{2}/\d{4}', txt)
            perfil = 'Com perfil securitário' in txt
            cidades = [c.get_attribute('innerText') for c in tr.find_elements(*S.PLATAFORMA_CIDADES_DA_LINHA)]
            texto_bruto = txt.replace("\n", " | ")
            placa_achada = m.group(1) if m else "(não achou)"
            R(f"  linha {i}: datas {datas} | placa achada: {'sim' if m else 'não'} | perfil securitário: {perfil}",
              f"  --- linha {i} (texto bruto) ---\n  {texto_bruto}"
              f"\n  datas achadas (o robô usa só a 1ª): {datas}"
              f"\n  placa (regex do robô): {placa_achada} | perfil securitário: {perfil}"
              f"\n  cidades: {cidades}")

        # paginação / total de resultados (o seletor CSS vem de seletores.py como arguments[0])
        pag = nav.execute_script("""
            const out = [];
            document.querySelectorAll(arguments[0])
              .forEach(e => out.push('ELEMENTO ' + e.className + ' :: ' + (e.innerText || '').replace(/\\n/g, ' | ')));
            document.querySelectorAll('button, a').forEach(b => {
              const t = (b.innerText || b.getAttribute('aria-label') || '').trim();
              if (/pr[óo]xim|next|carregar mais|ver mais|load more|anterior|›|»/i.test(t)) out.push('BOTAO ' + t);
            });
            return out;
        """, S.PLATAFORMA_CSS_PAGINACAO)
        R(f"  Paginação / botões encontrados: {len(pag or [])}", "  Paginação / botões:\n    " + "\n    ".join(pag or ["(nada)"]))

        nav.save_screenshot(str(SAIDA / f"caso_{n:02d}.png"))
        R(f"  print: caso_{n:02d}.png")
    except Exception as e:
        R(f"  ERRO: {type(e).__name__}")

R("\nFim. Relatório e prints em 'diagnostico_plataforma/' (contêm dados pessoais — não compartilhe).")
rel.close()
nav.quit()
