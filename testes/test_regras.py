"""
Testes das regras de aprovação (regras.py) e das máscaras de log (privacidade.py).

Offline: sem navegador, sem rede, sem planilha. Todos os dados são fictícios
(CPFs de exemplo, placas no padrão Mercosul/antigo inventadas, cidades genéricas).

Rodar na raiz do repositório:
    python -m unittest discover -s testes -v
"""
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import regras  # noqa: E402
from regras import (  # noqa: E402
    ST_AGREGADO, ST_APROVADO_GERAL, ST_PENDENTE_PLATAFORMA, ST_REPROVADO, ST_VERIFICAR_CIDADES,
)
from privacidade import mascarar_cpf, mascarar_nome, mascarar_placa, resumo_erro  # noqa: E402

CABECALHO = ["DATA EMISSÃO", "NOME MOTORISTA", "CPF", "CAVALO", "CID ORIGEM", "CIDADE DESTINO", "STATUS GERAL"]


def viagem(data="2026-09-10", placa="ABC1D23", origem="SORRISO", destino="SANTOS", cpf="12345678909", linha=13):
    return {"linha_sheet": linha, "cpf": cpf, "data": regras.para_data(data),
            "placa": regras.limpar_string(placa), "origem": regras.limpar_string(origem),
            "destino": regras.limpar_string(destino)}


def consulta(data="09/09/2026", placa="ABC1D23", origem="Sorriso - MT", destino="Santos - SP", perfil=True):
    return {"data": datetime.strptime(data, "%d/%m/%Y"), "placa": placa,
            "origem": regras.limpar_string(origem), "destino": regras.limpar_string(destino), "perfil": perfil}


class TestNormalizacao(unittest.TestCase):
    def test_para_data_iso(self):
        self.assertEqual(regras.para_data("2026-09-25"), datetime(2026, 9, 25))
        self.assertEqual(regras.para_data("2026-09-25T03:00:00.000Z"), datetime(2026, 9, 25))

    def test_para_data_texto_md_e_dm(self):
        # Texto da base vem M/D/AAAA; se o 1º número > 12 é D/M/AAAA  [FIX P2]
        self.assertEqual(regras.para_data("9/25/2026"), datetime(2026, 9, 25))
        self.assertEqual(regras.para_data("25/09/2026"), datetime(2026, 9, 25))
        self.assertEqual(regras.para_data("03/04/2026"), datetime(2026, 3, 4))  # ambíguo -> M/D

    def test_para_data_invalida(self):
        self.assertIsNone(regras.para_data(""))
        self.assertIsNone(regras.para_data(None))
        self.assertIsNone(regras.para_data("2/30/2026"))
        self.assertIsNone(regras.para_data("amanhã"))

    def test_para_data_datetime_zera_hora(self):
        self.assertEqual(regras.para_data(datetime(2026, 9, 25, 14, 30)), datetime(2026, 9, 25))

    def test_formatar_cpf(self):
        self.assertEqual(regras.formatar_cpf("012.345.678-90"), "01234567890")  # [FIX P9]
        self.assertEqual(regras.formatar_cpf(1234567890.0), "01234567890")     # número do Sheets
        self.assertEqual(regras.formatar_cpf(1234567890), "01234567890")
        self.assertEqual(regras.formatar_cpf(""), "")

    def test_variantes_cpf(self):
        self.assertEqual(regras.variantes_cpf("01234567890"), ["01234567890", "1234567890"])  # [FIX P12]
        self.assertEqual(regras.variantes_cpf("12345678909"), ["12345678909"])

    def test_limpar_string(self):
        self.assertEqual(regras.limpar_string("Santarém - PA"), "SANTAREMPA")
        self.assertEqual(regras.limpar_string("abc-1d23"), "ABC1D23")


class TestSelecaoDeLinhas(unittest.TestCase):
    LINHAS = [
        ["2026-09-01", "MOTORISTA A", "12345678909", "ABC1D23", "SORRISO", "SANTOS", "Pendente"],
        ["2026-09-02", "MOTORISTA A", "123.456.789-09", "ABC1D23", "SORRISO", "SANTOS", "Aprovado Direto"],
        ["2026-09-03", "MOTORISTA A", "12345678909", "ABC1D23", "SORRISO", "SANTOS", "Pendente"],
        ["2026-09-04", "MOTORISTA B", "1234567890", "XYZ9A87", "RIO VERDE", "PARANAGUA", "Erro TMS (Não Encontrado)"],
        ["9/5/2026", "MOTORISTA C", "98765432100", "", "CUIABA", "SANTOS", "Pendente Plataforma GR"],
        ["2026-09-06", "MOTORISTA D", "", "DEF4G56", "CUIABA", "SANTOS", "Pendente"],
    ]

    def test_linhas_por_cpf_so_status_alvo(self):
        # [FIX P1] Só as linhas "Pendente" recebem o resultado; a aprovada (linha 14) fica de fora.
        r = regras.linhas_por_cpf(self.LINHAS, CABECALHO)
        self.assertEqual(r, {"12345678909": [13, 15]})

    def test_viagens_para_plataforma(self):
        r = regras.viagens_para_plataforma(self.LINHAS, CABECALHO)
        self.assertEqual(set(r), {"01234567890", "98765432100"})  # [FIX P4] Erro TMS também vai
        v = r["98765432100"][0]
        self.assertEqual(v["linha_sheet"], 17)
        self.assertEqual(v["data"], datetime(2026, 9, 5))
        self.assertEqual(v["placa"], "")

    def test_sessao_em_andamento(self):
        self.assertTrue(regras.sessao_em_andamento(self.LINHAS, CABECALHO))
        so_pendentes = [l for l in self.LINHAS if l[-1] in ("Pendente", "Aprovado Direto")]
        self.assertFalse(regras.sessao_em_andamento(so_pendentes, CABECALHO))


class TestAgregadoTMS(unittest.TestCase):
    def test_sem_cte_vai_para_plataforma(self):
        self.assertEqual(regras.status_pelo_historico_tms([]), ST_PENDENTE_PLATAFORMA)

    def test_cinco_dias_mesma_placa_e_agregado(self):
        celulas = [(f"0{d}/08/2026", "ABC1D23") for d in range(1, 6)]
        self.assertEqual(regras.status_pelo_historico_tms(celulas), ST_AGREGADO)

    def test_quatro_dias_nao_e_agregado(self):
        celulas = [(f"0{d}/08/2026", "ABC1D23") for d in range(1, 5)]
        self.assertEqual(regras.status_pelo_historico_tms(celulas), ST_PENDENTE_PLATAFORMA)

    def test_conta_por_dia_e_nao_por_cte(self):
        # [FIX P6] 5 CT-es no mesmo dia, com hora, contam 1 dia só.
        celulas = [(f"01/08/2026 0{h}:00", "ABC1D23") for h in range(5)]
        self.assertEqual(regras.viagens_por_placa(celulas), {"ABC1D23": {"01/08/2026"}})
        self.assertEqual(regras.status_pelo_historico_tms(celulas), ST_PENDENTE_PLATAFORMA)

    def test_placas_diferentes_nao_somam(self):
        celulas = [(f"0{d}/08/2026", "ABC1D23") for d in range(1, 4)] + \
                  [(f"0{d}/08/2026", "XYZ9A87") for d in range(4, 7)]
        self.assertEqual(regras.status_pelo_historico_tms(celulas), ST_PENDENTE_PLATAFORMA)

    def test_celula_vazia_ignorada(self):
        self.assertEqual(regras.viagens_por_placa([("", "ABC1D23"), ("01/08/2026", "")]), {})


class TestExtrairConsulta(unittest.TestCase):
    def test_linha_completa(self):
        texto = "MOTORISTA EXEMPLO\n09/09/2026\nPlaca: abc1d23 (+1)\nCom perfil securitário"
        c = regras.extrair_consulta(texto, ["Sorriso - MT", "Santos - SP"])
        self.assertEqual(c["data"], datetime(2026, 9, 9))
        self.assertEqual(c["placa"], "ABC1D23")
        self.assertEqual((c["origem"], c["destino"]), ("SORRISOMT", "SANTOSSP"))
        self.assertTrue(c["perfil"])

    def test_sem_perfil_e_sem_cidades(self):
        c = regras.extrair_consulta("09/09/2026 Placa: XYZ9A87 Sem perfil securitário")
        self.assertFalse(c["perfil"])
        self.assertEqual((c["origem"], c["destino"]), ("", ""))

    def test_sem_data_descarta(self):
        self.assertIsNone(regras.extrair_consulta("Placa: ABC1D23 Com perfil securitário"))


class TestAvaliarViagem(unittest.TestCase):
    def test_match_perfeito(self):
        self.assertEqual(regras.avaliar_viagem(viagem(), [consulta()]), ST_APROVADO_GERAL)

    def test_janela_dois_dias_antes_e_depois(self):
        # [FIX P5] Consulta até 2 dias antes OU depois da emissão (10/09).
        for d in ("08/09/2026", "09/09/2026", "10/09/2026", "11/09/2026", "12/09/2026"):
            self.assertEqual(regras.avaliar_viagem(viagem(), [consulta(data=d)]), ST_APROVADO_GERAL, d)
        for d in ("07/09/2026", "13/09/2026"):
            self.assertEqual(regras.avaliar_viagem(viagem(), [consulta(data=d)]), ST_REPROVADO, d)

    def test_sem_perfil_reprova(self):
        self.assertEqual(regras.avaliar_viagem(viagem(), [consulta(perfil=False)]), ST_REPROVADO)

    def test_placa_diferente_reprova(self):
        self.assertEqual(regras.avaliar_viagem(viagem(), [consulta(placa="XYZ9A87")]), ST_REPROVADO)

    def test_placa_contida_aprova(self):
        # A plataforma pode listar "ABC1D23 (+1)"; basta a placa da planilha estar contida.
        self.assertEqual(regras.avaliar_viagem(viagem(), [consulta(placa="ABC1D23XYZ9A87")]), ST_APROVADO_GERAL)

    def test_placa_vazia_nao_casa_com_tudo(self):
        # [FIX P8]
        self.assertEqual(regras.avaliar_viagem(viagem(placa=""), [consulta()]), ST_REPROVADO)

    def test_data_ilegivel_reprova(self):
        self.assertEqual(regras.avaliar_viagem(viagem(data="sem data"), [consulta()]), ST_REPROVADO)

    def test_cidades_divergentes_pede_verificacao(self):
        self.assertEqual(regras.avaliar_viagem(viagem(), [consulta(destino="Paranaguá - PR")]), ST_VERIFICAR_CIDADES)

    def test_match_perfeito_vence_verificar_cidades(self):
        consultas = [consulta(destino="Paranaguá - PR"), consulta()]
        self.assertEqual(regras.avaliar_viagem(viagem(), consultas), ST_APROVADO_GERAL)

    def test_sem_consultas(self):
        self.assertEqual(regras.avaliar_viagem(viagem(), []), ST_REPROVADO)


class TestPrivacidade(unittest.TestCase):
    def test_mascarar_cpf(self):
        self.assertEqual(mascarar_cpf("123.456.789-09"), "***.456.789-**")
        self.assertEqual(mascarar_cpf("1234567890"), "***.345.678-**")
        self.assertEqual(mascarar_cpf(""), "(vazio)")

    def test_mascarar_placa(self):
        self.assertEqual(mascarar_placa("ABC-1D23"), "ABC****")
        self.assertEqual(mascarar_placa(""), "(vazia)")

    def test_mascarar_nome(self):
        self.assertEqual(mascarar_nome("Maria da Silva"), "M. D. S.")

    def test_resumo_erro_tira_url(self):
        e = ConnectionError("Max retries exceeded with url: https://exemplo.invalid/macros/abc?x=1 (Caused by ...)")
        r = resumo_erro(e)
        self.assertNotIn("exemplo.invalid", r)
        self.assertIn("ConnectionError", r)


if __name__ == "__main__":
    unittest.main()
