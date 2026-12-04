#!/bin/zsh
studio_dir="$(cd -- "$(dirname -- "$0")" && pwd)"
exec "$studio_dir/../.venv/bin/python" "$studio_dir/serve.py"
