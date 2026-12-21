#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$PATH:/opt/homebrew/bin:/Library/Frameworks/Python.framework/Versions/3.11/bin:/usr/local/bin"
export PYTHONUTF8=1
machine="$(uname -m)"
if [[ "$(uname -s)" != Darwin ]] || [[ "$machine" != arm64 && "$machine" != x86_64 ]] || [[ "$(sysctl -in sysctl.proc_translated 2>/dev/null)" == 1 ]]; then
  echo '请在 Apple Silicon 或 Intel Mac 上使用原生终端运行（不要在 Rosetta 模式下）。'
  exit 1
fi
if ! command -v python3.11 >/dev/null; then
  echo '请先安装 Python 3.11（macOS universal2），再重新运行。'
  echo 'https://www.python.org/downloads/release/python-3119/'
  exit 1
fi
if ! /usr/bin/xcode-select -p >/dev/null 2>&1; then
  echo '请先在终端运行 xcode-select --install 安装命令行工具，再重新运行。'
  exit 1
fi
python3.11 scripts/build_macos.py --check-input
python3.11 -m venv .venv-mac
.venv-mac/bin/python -m pip install --disable-pip-version-check -r requirements.txt
.venv-mac/bin/python -m pip check
.venv-mac/bin/python scripts/build_macos.py
if [[ -z "${CI:-}" ]]; then /usr/bin/open dist; fi
