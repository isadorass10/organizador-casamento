"""Ponto de entrada privado da aplicação de produção."""
import os

from operacao.producao_ingresso import ingresso_producao
from operacao.producao_runtime import HOST, ORIGIN_PORT


def main():
    expected = {
        "AUTH_CANONICAL_ORIGIN": f"https://{HOST}",
        "AUTH_TRUSTED_HOSTS": HOST,
        "FLASK_ENV": "production",
        "FLASK_DEBUG": "0",
        "CHECKOUT_HABILITADO": "false",
        "ASAAS_WEBHOOK_HABILITADO": "false",
        "TRUSTED_PROXY_CIDRS": "",
        "TRUSTED_PROXY_HOPS": "",
    }
    for name, value in expected.items():
        if os.getenv(name, "") != value:
            raise SystemExit(f"Configuração de produção divergente: {name}.")

    from waitress import serve
    from app import app

    serve(ingresso_producao(app), host="127.0.0.1", port=ORIGIN_PORT, threads=4)


if __name__ == "__main__":
    main()
