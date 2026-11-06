import argparse
import json
import time
from dotenv import load_dotenv
from arm_api.microsoft365 import GraphClient,GraphError,GraphSettings,MailIntake
from arm_api.migrations import require_current_schema
from arm_api.settings import Settings
from arm_api.storage import make_engine


def main():
    parser=argparse.ArgumentParser(description='Read-only Microsoft 365 intake; never sends mail.')
    parser.add_argument('--env-file',default='.env')
    parser.add_argument('--once',action='store_true')
    args=parser.parse_args()
    load_dotenv(args.env_file,override=True)
    graph=GraphClient(GraphSettings.from_env())
    settings=Settings.from_env()
    engine=make_engine(settings.database_url)
    try:
        require_current_schema(engine)
        intake=MailIntake(engine,settings,graph)
        while True:
            wait=30
            try:
                print(json.dumps(intake.poll_once()),flush=True)
            except GraphError as error:
                if args.once:
                    raise SystemExit(error.code) from None
                print(json.dumps({'status':error.code}),flush=True)
                wait=max(wait,error.retry_after)
            if args.once:
                return
            time.sleep(wait)
    finally:
        graph.close()
        engine.dispose()


if __name__=='__main__':
    try:
        main()
    except GraphError as error:
        raise SystemExit(error.code) from None
