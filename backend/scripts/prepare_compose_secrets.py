import json
import os
from pathlib import Path
import secrets


def main():
    folder=Path(__file__).resolve().parents[1]/'.local-postgres/compose'
    folder.mkdir(parents=True,exist_ok=True)
    if os.name!='nt':
        folder.chmod(0o700)
    for name in ('admin-password.txt','migrator-password.txt','runtime-password.txt'):
        path=folder/name
        if not path.exists():
            path.write_text(secrets.token_urlsafe(40),encoding='utf-8')
    path=folder/'bootstrap-credentials.json'
    if not path.exists():
        path.write_text(json.dumps([{'token':secrets.token_urlsafe(40),'tenant_id':'demo','actor_id':'operator1'}]),encoding='utf-8')
    (folder/'openai-key.txt').touch(exist_ok=True)
    if os.name!='nt':
        for path in folder.iterdir():
            # Compose file-backed secrets retain host modes. Private parent (0700)
            # protects host access; mounted files must be readable by container UID 10001.
            path.chmod(0o644)
    print('Local Compose secrets ready; existing values preserved; no secrets printed.')


if __name__=='__main__':
    main()
