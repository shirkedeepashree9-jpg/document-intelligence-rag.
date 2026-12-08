import argparse
import json
from pathlib import Path

from nova_docintel.main import create_app

from .security import issue_token
from .settings import Settings


def main() -> None:
    parser = argparse.ArgumentParser(description="Local Nova API administration.")
    commands = parser.add_subparsers(dest="command", required=True)
    token = commands.add_parser("token", help="sign a short-lived token with the local environment key")
    token.add_argument("--subject", required=True)
    token.add_argument("--role", choices=("admin", "engineer", "maintenance", "viewer"), required=True)
    token.add_argument("--seconds", type=int, default=900)
    schema = commands.add_parser("openapi")
    schema.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.command == "token":
        print(issue_token(Settings.from_env(), args.subject, args.role, args.seconds))
    else:
        args.output.write_text(json.dumps(create_app(Settings()).openapi(), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
