# 幼虫の熱刺激の録画

ショウジョウバエの幼虫の熱侵害試験（heat nociception assay）を録画する道具です。実体顕微鏡のカメラの HDMI を取り込み機で PC に入れ、1 匹ずつ録画します。録画中にキーを 1 つ押すと、反応（回転・C 字だけ・無視・失敗）を記録して保存し、次の幼虫へ進みます。

- Windows / Mac / Linux で使えます。
- 開くたびに、この GitHub の最新の版へ自動で入れ替わります。ネットにつながらない時は、今の版のまま開きます。
- 録画・系統の一覧・PC の設定は、入れ替えても消えません。

## 用意するもの

- カメラの HDMI 出力（実体顕微鏡のカメラなど）
- HDMI → USB の取り込み機（UVC 対応・1080p の録画出力のもの）
- 録画を保存する場所（外付けの HDD など。1 本で数十〜数百 MB）

## Windows

1. 右上の緑の「Code」→「Download ZIP」で取ってきて、展開します。
2. 展開したフォルダーの `windows_setup.bat` をダブルクリックします（最初の 1 回だけ）。
   - 「Windows によって PC が保護されました」と出たら、「詳細情報」→「実行」を押します。
   - Python・ffmpeg・道具の部品を `%LOCALAPPDATA%\LarvaRig` に入れます。管理者の権限は要りません。PC のほかの Python には触りません。
   - 終わると、デスクトップに「幼虫の録画」ができます。
3. カメラの HDMI → 取り込み機 → PC の USB（できれば青い USB 3 の口）をつなぎます。
4. デスクトップの「幼虫の録画」をダブルクリックします。初めての時は、録画を保存するフォルダーを選びます。

ZIP を使わずに、PowerShell に次の 1 行を貼って入れることもできます。

```powershell
irm https://raw.githubusercontent.com/Katchaniii/larva-nociception-rig/main/windows/install.ps1 | iex
```

映らない時は、次を確かめてください。

- 取り込み機の USB を挿し直す
- Zoom や Teams など、カメラを使うアプリを閉じる
- Windows の「設定」→「プライバシーとセキュリティ」→「カメラ」で、「カメラへのアクセス」と「デスクトップ アプリにカメラへのアクセスを許可する」をオンにする

## Mac

1. ZIP を取ってきて展開し、`mac_setup.command` をダブルクリックします（最初の 1 回だけ）。開けない時は、右クリック →「開く」を選びます。
2. デスクトップの「幼虫の録画」をダブルクリックします。初めての時は、カメラへのアクセスを許可し、保存先を選びます。

## Linux

```bash
git clone https://github.com/Katchaniii/larva-nociception-rig.git && cd larva-nociception-rig
sudo apt install python3-venv python3-tk ffmpeg
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
bash run.sh
```

git で取ってきたフォルダーでは自動の入れ替えをしないので、`git pull` で最新にします。

## 使い方

1. 画面の右の「系統と実験者の一覧を直す」を押して、自分の系統と名前に書き換えます（最初の 1 回）。保存したら、画面を閉じて開き直します。
2. 実験者・系統・段階・餌などを選び、スペースキー（または「録画開始」）で録画を始めます。
3. 幼虫が反応したら、キーを 1 つ押します。押すと、録画を止めて保存し、次の幼虫へ進みます。

| キー | 反応 |
|---|---|
| r（テンキーは 0） | 回転 |
| 1 | C 字だけ |
| 2 | 無視（反応なし） |
| 3 | 失敗（壁へ行った・離れた・うまく当てられなかった） |
| スペース・Enter | 反応を記録せずに止める |

「続けて録る」に印があると、反応のキーを押したあと、すぐ次の幼虫を録り始めます。

保存先には、日付ごとのフォルダーに、動画（.mkv）・各コマの時刻（.frames.csv）・条件と反応の記録（.json）を残します。ファイル名には系統名が入ります（例 `2026.11.26_Heat_rig1_Genotype_CS_ID_L01_Exp_YourName.mkv`）。

部品・配線（Arduino で温度を測る場合）・保存内容のくわしい説明は [docs/DETAILS.md](docs/DETAILS.md) にあります。

## 道具を直す人へ

- `main` に入れた変更は、次に開いた時から全員の PC に届きます。`main` に入れる前に、GitHub のテスト（Actions の Windows / Mac / Linux）が通るのを確かめてください。
- 記録の .json の `software_commit` に、録った時の版（commit）が残ります。
- テスト: `python -m unittest discover -s tests -t .`

---

## English (short)

A recorder for *Drosophila* larval heat-nociception assays. It captures the microscope camera's HDMI through a USB capture device, records one larva per file, and saves the response with one key press (r/0 roll, 1 C-bend only, 2 no response, 3 failed). It runs on Windows, macOS and Linux, and updates itself from this repository each time it opens.

- **Windows**: download the ZIP, run `windows_setup.bat` once, then open "幼虫の録画" on the desktop.
- **macOS**: run `mac_setup.command` once.
- **Linux**: see above.
