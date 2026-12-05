"""
COFRE — os segredos do robô no Cofre de Credenciais do Windows, e não em texto no .env.

Como funciona
  · O robô lê o .env normalmente (só com o que NÃO é segredo). Logo depois, `carregar()`
    preenche, a partir do Cofre, toda chave secreta que estiver VAZIA no .env.
  · Ordem importa: chame `carregar()` DEPOIS do `load_dotenv()`. Se o load_dotenv rodasse
    depois com override=True, as chaves vazias do .env apagariam o que veio do Cofre.
  · O Cofre é o "Gerenciador de Credenciais" do Windows (Painel de Controle → Gerenciador de
    Credenciais → Credenciais do Windows), protegido pelo login do Windows do usuário.
    Os itens aparecem como "auditoria-gr-rpa" / "<CHAVE>". Em outros sistemas, o `keyring`
    usa o cofre nativo (Keychain no macOS, Secret Service no Linux).

Uso (no terminal, dentro da pasta do robô):
    python cofre.py definir SENHA_TMS   # grava/troca um segredo (pede sem mostrar na tela)
    python cofre.py migrar              # copia os segredos que estiverem no .env para o Cofre e apaga do .env
    python cofre.py listar              # mostra o que está no Cofre (sem mostrar o valor)
    python cofre.py gerar-token         # cria um TOKEN_API forte, grava no Cofre e mostra UMA vez
                                        # para colar nas Propriedades do script do Apps Script
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

SERVICO = "auditoria-gr-rpa"
PASTA = Path(__file__).resolve().parent

# Chaves que são segredo. Logins (usuário) e URLs públicas dos sistemas continuam no .env.
SEGREDOS = ["URL_WEB_APP", "TOKEN_API", "SENHA_TMS", "SENHA_PLATAFORMA_GR"]


def _arquivo_env() -> Path:
    return PASTA / ".env"


def carregar() -> list[str]:
    """Preenche os.environ com o Cofre para cada chave secreta que estiver vazia. Devolve as que vieram do Cofre."""
    try:
        import keyring
    except ImportError:
        return []
    vieram = []
    for chave in SEGREDOS:
        if os.environ.get(chave, "").strip():
            continue  # ainda está no .env: vale o .env
        try:
            valor = keyring.get_password(SERVICO, chave)
        except Exception:  # noqa: BLE001 — Cofre indisponível: segue com o que tiver
            valor = None
        if valor:
            os.environ[chave] = valor
            vieram.append(chave)
    return vieram


def faltando() -> list[str]:
    """Chaves secretas que não vieram nem do .env nem do Cofre."""
    return [c for c in SEGREDOS if not os.environ.get(c, "").strip()]


def _migrar() -> int:
    import keyring
    from dotenv import dotenv_values
    env = _arquivo_env()
    valores = dotenv_values(env)
    movidas = []
    for chave in SEGREDOS:
        valor = (valores.get(chave) or "").strip()
        if not valor:
            continue
        keyring.set_password(SERVICO, chave, valor)
        if keyring.get_password(SERVICO, chave) != valor:
            print(f"✖ {chave}: o Cofre não devolveu o mesmo valor — o .env NÃO foi alterado.")
            return 1
        movidas.append(chave)
    if not movidas:
        print("Nada a migrar: as chaves secretas já estão vazias no .env.")
        return 0
    novas = []
    for linha in env.read_text(encoding="utf-8").splitlines():
        nome = linha.split("=", 1)[0].strip()
        if nome in movidas and "=" in linha and not linha.lstrip().startswith("#"):
            novas.append(f"{nome}=")
        else:
            novas.append(linha)
    env.write_text("\n".join(novas) + "\n", encoding="utf-8")
    print(f"✔ {len(movidas)} segredo(s) movido(s) para o Cofre e apagado(s) do .env: {', '.join(movidas)}")
    return 0


def _definir(chave: str) -> int:
    import getpass
    import keyring
    if chave not in SEGREDOS:
        print(f"✖ {chave} não é uma chave secreta deste robô. Válidas: {', '.join(SEGREDOS)}")
        return 1
    valor = getpass.getpass(f"Novo valor para {chave} (não aparece na tela): ").strip()
    if not valor:
        print("Nada digitado — nada mudou.")
        return 1
    keyring.set_password(SERVICO, chave, valor)
    print(f"✔ {chave} gravada no Cofre.")
    return 0


def _gerar_token() -> int:
    import secrets
    import keyring
    token = secrets.token_urlsafe(48)  # 64 caracteres; o Apps Script recusa token com menos de 32
    keyring.set_password(SERVICO, "TOKEN_API", token)
    print("✔ TOKEN_API gravado no Cofre. Cole o valor abaixo no Apps Script em")
    print("  Configurações do projeto → Propriedades do script → TOKEN_API, e limpe o terminal depois:")
    print(token)
    return 0


def _listar() -> int:
    import keyring
    for chave in SEGREDOS:
        v = keyring.get_password(SERVICO, chave)
        print(f"  {chave:20} {'no Cofre (' + str(len(v)) + ' caracteres)' if v else '— não está no Cofre'}")
    return 0


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "migrar":
        sys.exit(_migrar())
    if cmd == "definir" and len(sys.argv) > 2:
        sys.exit(_definir(sys.argv[2]))
    if cmd == "listar":
        sys.exit(_listar())
    if cmd == "gerar-token":
        sys.exit(_gerar_token())
    print(__doc__)
