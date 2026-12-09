#!/usr/bin/env python3
"""
Script de uso ÚNICO E MANUAL, rodado uma vez no seu computador (não no
GitHub Actions), para gerar o refresh token OAuth2 do YouTube.

Depois de rodar, guarde o refresh_token impresso como secret
YOUTUBE_REFRESH_TOKEN no GitHub. Veja README.md para o passo a passo
completo de como criar as credenciais OAuth no Google Cloud Console.
"""
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]


def main() -> None:
    flow = InstalledAppFlow.from_client_secrets_file("client_secret.json", SCOPES)
    credentials = flow.run_local_server(port=0)

    print("\n=== Guarde estes valores como secrets no GitHub ===")
    print(f"YOUTUBE_CLIENT_ID={credentials.client_id}")
    print(f"YOUTUBE_CLIENT_SECRET={credentials.client_secret}")
    print(f"YOUTUBE_REFRESH_TOKEN={credentials.refresh_token}")
    print("====================================================\n")


if __name__ == "__main__":
    main()
