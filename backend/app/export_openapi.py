import argparse
import json
from pathlib import Path

from app.config import Settings
from app.main import create_app

OUTPUT = Path(__file__).resolve().parents[2] / "docs" / "openapi.json"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    settings = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://localhost/skupulse",
    )
    schema = json.dumps(create_app(settings).openapi(), indent=2, sort_keys=True) + "\n"
    if args.check:
        if not OUTPUT.exists() or OUTPUT.read_text(encoding="utf-8") != schema:
            raise SystemExit("OpenAPI document is stale. Run python -m app.export_openapi.")
    else:
        OUTPUT.parent.mkdir(exist_ok=True)
        OUTPUT.write_text(schema, encoding="utf-8")


if __name__ == "__main__":
    main()
