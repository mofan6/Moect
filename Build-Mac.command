#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$PATH:/opt/homebrew/bin:/Library/Frameworks/Python.framework/Versions/3.11/bin:/usr/local/bin"
export PYTHONUTF8=1 MACOSX_DEPLOYMENT_TARGET=14.0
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
export ARCHFLAGS="-arch $machine"
python3.11 -m venv .venv-mac
.venv-mac/bin/python scripts/build_macos.py --check-input
if [[ "$machine" == x86_64 ]]; then
  export PATH="$PATH:$HOME/.cargo/bin"
  if [[ -z "${OPENSSL_DIR:-}" ]] && command -v brew >/dev/null; then
    OPENSSL_DIR="$(brew --prefix openssl@3)"
  fi
  if ! command -v cargo >/dev/null || [[ -z "${OPENSSL_DIR:-}" ||
        ! -f "$OPENSSL_DIR/include/openssl/ssl.h" ||
        ! -f "$OPENSSL_DIR/lib/libcrypto.a" || ! -f "$OPENSSL_DIR/lib/libssl.a" ]]; then
    echo 'Intel 构建需要 Rust 和 OpenSSL 3。可运行 brew install rust openssl@3，或配置 OPENSSL_DIR。'
    exit 1
  fi
  export OPENSSL_DIR OPENSSL_STATIC=1
fi
.venv-mac/bin/python -m pip install --disable-pip-version-check -r requirements.txt
.venv-mac/bin/python -m pip check
.venv-mac/bin/python scripts/build_macos.py
if [[ -z "${CI:-}" ]]; then /usr/bin/open dist; fi
