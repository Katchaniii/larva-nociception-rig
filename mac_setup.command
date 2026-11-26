#!/bin/bash
# 幼虫の録画：Mac の準備（最初に 1 回ダブルクリック）。何度やり直しても大丈夫です。
# やること: Homebrew → ffmpeg・Python → 道具を ~/Library/Application Support/LarvaRig に入れる → デスクトップに「幼虫の録画」を作る
set -e
SRC="$(cd "$(dirname "$0")" && pwd)"
LR="$HOME/Library/Application Support/LarvaRig"
APP="$LR/app"; VENV="$LR/venv"
echo "== 1/4 Homebrew"
if ! command -v brew >/dev/null 2>&1; then
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
fi
if ! command -v brew >/dev/null 2>&1; then
  echo "Homebrew を入れます。Mac のログインのパスワードを聞かれたら入れてください（文字は表示されません）。"
  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"
  for b in /opt/homebrew/bin/brew /usr/local/bin/brew; do [ -x "$b" ] && eval "$("$b" shellenv)"; done
fi
echo "== 2/4 ffmpeg と Python"
if xcodebuild -version >/dev/null 2>&1 && ! xcodebuild -license check >/dev/null 2>&1; then
  echo "Xcode の利用規約への同意が要ります。Mac のログインのパスワードを入れてください（文字は表示されません）。"
  sudo xcodebuild -license accept
fi
xcode-select -p >/dev/null 2>&1 || { echo "開発の道具（Command Line Tools）を入れます。出てきた画面で「インストール」を押し、終わったらこのファイルをもう一度開いてください。"; xcode-select --install; exit 0; }
brew install ffmpeg python@3.12 python-tk@3.12
PY="$(brew --prefix python@3.12)/bin/python3.12"
echo "== 3/4 録画の道具"
mkdir -p "$LR"
if [ "$SRC" != "$APP" ]; then
  rm -rf "$APP"; mkdir -p "$APP"
  rsync -a --exclude .git --exclude data --exclude .previous --exclude __pycache__ "$SRC/" "$APP/"
fi
[ -x "$VENV/bin/python" ] || "$PY" -m venv "$VENV"
"$VENV/bin/pip" install -q --upgrade pip
"$VENV/bin/pip" install -q -r "$APP/requirements.txt"
echo "== 4/4 デスクトップ"
cat > "$HOME/Desktop/幼虫の録画.command" <<EOS
#!/bin/bash
# ダブルクリックで録画の画面が開きます。開くたびに道具を最新の版にします。
export PATH="/opt/homebrew/bin:/usr/local/bin:\$PATH"
cd "$APP"
"$VENV/bin/python" -I update.py
exec "$VENV/bin/python" -I recorder.py "\$@"
EOS
chmod +x "$HOME/Desktop/幼虫の録画.command"
echo "デスクトップに「幼虫の録画」を作りました。"
echo
cat <<'TXT'
準備ができました。使い方:
  1. カメラの HDMI → 取り込み機 → Mac の USB-C をつなぐ
  2. デスクトップの「幼虫の録画」をダブルクリック（取り込み機は自動で選びます）
     初めての時は、録画を保存するフォルダーを選びます
  3. 初めての時は「カメラへのアクセス」を許可する
     映らない時: システム設定 → プライバシーとセキュリティ → カメラ → ターミナルをオン
開くたびに、道具は自動で最新の版になります。
TXT
read -n1 -p "Enter で閉じます"
