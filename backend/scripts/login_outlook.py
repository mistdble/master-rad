import argparse
import json
import os
from dotenv import load_dotenv
from arm_api.microsoft365 import GraphError
from arm_api.microsoft_login import begin_login,finish_login


def main():
    parser=argparse.ArgumentParser(description='Sign in to a personal test Outlook account; passwords stay at Microsoft.')
    parser.add_argument('action',choices=['begin','complete'])
    parser.add_argument('--env-file',default='.env')
    args=parser.parse_args()
    load_dotenv(args.env_file,override=True)
    client_id=os.environ.get('ARM_MS_CLIENT_ID','')
    if args.action=='begin':
        print(json.dumps(begin_login(client_id)),flush=True)
    else:
        finish_login(client_id)
        print('Microsoft sign-in complete; tokens saved in the Windows-protected local cache.')


if __name__=='__main__':
    try:
        main()
    except GraphError as error:
        raise SystemExit(error.code) from None
