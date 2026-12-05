"""
Máscaras para log. O robô trabalha com CPF e placa de motorista; o log é texto puro, fica no
disco e costuma ser copiado para chamado/conversa. Por isso nada sai inteiro nele.
"""
from __future__ import annotations

import re


def mascarar_cpf(cpf) -> str:
    """'12345678909' -> '***.456.789-**'. Mantém só o miolo, suficiente para conferir a linha."""
    d = re.sub(r"\D", "", str(cpf or ""))
    if not d:
        return "(vazio)"
    d = d.zfill(11)[-11:]
    return f"***.{d[3:6]}.{d[6:9]}-**"


def mascarar_placa(placa) -> str:
    """'ABC1D23' -> 'ABC****'. Mantém as 3 letras iniciais."""
    p = re.sub(r"[^A-Za-z0-9]", "", str(placa or "")).upper()
    if not p:
        return "(vazia)"
    return p[:3] + "*" * max(len(p) - 3, 0)


def mascarar_nome(nome) -> str:
    """'MARIA DA SILVA' -> 'M. D. S.'. Só as iniciais."""
    partes = str(nome or "").split()
    return " ".join(p[0].upper() + "." for p in partes) if partes else "(vazio)"


def resumo_erro(e: BaseException) -> str:
    """Tipo do erro + 1ª linha, sem URL. Exceções de rede costumam trazer a URL completa
    (que, no caso do Apps Script, é um segredo) dentro da mensagem."""
    primeira = (str(e).strip().splitlines() or [""])[0]
    primeira = re.sub(r"https?://\S+", "<url>", primeira)
    return f"{type(e).__name__}: {primeira[:200]}"
