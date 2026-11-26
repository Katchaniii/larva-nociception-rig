# 録画装置のくわしい説明

Windows / Mac / Linux、Python 3.10以降で使います。かんたんな入れ方は [README](../README.md) にあります。この文書は部品・配線・保存内容のくわしい説明です。PCが映像を録画し、Arduinoがペダルと温度を送ります。Arduinoがなくても録画できます。

## 用意するもの

金額は国内購入の予算目安（2026年10月、送料別）です。キャプチャー以外の表の金額は見積もり用の概算で、販売価格の照合はしていません。

| 部品 | 目安 | 選ぶ条件 |
|---|---:|---|
| HDMI → USB3 UVCキャプチャー | 3,000〜10,000円 | Linux / Windows、1080p30/60の**録画出力**対応。4K入力対応だけの表示では判断しない |
| Arduino Uno / Nano | 1,500〜5,500円 | ATmega328P、USBケーブル付き、または別途ケーブル |
| フットペダル | 1,000〜3,000円 | 無電圧の接点、押すと導通するモーメンタリ式。USBキーボード型は対象外 |
| LED、330Ω抵抗 | 100〜300円 | 視野の隅に置けるもの |
| MAX31855の基板 | 2,000〜4,000円 | K型、5V電源・5V信号に対応する基板 |
| K型熱電対 | 1,000〜3,000円 | 非接地型。プローブに固定して応答を確認 |
| SHT31の基板 | 1,000〜3,000円 | 5V対応、I2Cアドレス0x44 |
| 配線、ブレッドボード、USB/HDMIケーブル | 1,000〜3,000円 | コネクタの寸法も確認 |
| HDMI分配器（任意） | 2,000〜4,000円 | モニターを併用するとき。PCのプレビューだけなら不要 |

キャプチャーの価格例は、[CAP-HDUSB01の国内販売ページ](https://www.ark-pc.co.jp/i/40002344/)（2,880円、1080p60録画出力）です。UVC対応と使用OSは購入前に販売元へ確認してください。

この実装ではセンサーの選択肢から **MAX31855 + SHT31** を採用しました。MAX6675 / DHT22はプログラムを変更せずには使えません。

## 映像の接続

```text
Olympus実体顕微鏡 + ToupCam XCAM Full HD（DC12V）
                       |
                     HDMI
                       |
               [HDMI分配器・任意] ---> モニター
                       |
              HDMI → USB3 UVC
                       |
                  PCのUSB3端子
```

XCAMの「WiFi/USB Mouse」端子はPCへ映像を送るUSB端子として使いません。カメラ単体がSD等へ保存する `VID_XXXX.asf` も、このソフトの入力には使いません。

**カメラのメニュー、カーソル、日時などの画面表示を消してから録画してください。** HDMIに重なった表示は動画に残ります。HDMI出力が30fpsならキャプチャーが60fps対応でも独立した映像が毎秒60枚になるとは限りません。実際のLEDや動きを見て確認します。

## Arduinoの配線

電源を外して配線します。下図はUno /従来型Nanoの5V基板と、5V信号対応のセンサー基板を使う場合です。MAX31855のIC単体や3.3V専用基板へ5Vを入れず、対応する基板またはレベル変換器を使ってください。

```text
Arduino Uno / Nano                 接続先
USB ----------------------------- PC（電源とシリアル通信）
D2 ----- フットペダル接点 -------- GND   （内部プルアップ、押すとLOW）
D6 ----- 330Ω ----- LEDの＋
GND ---------------- LEDの－

5V ---------------- MAX31855 VIN / SHT31 VIN
GND --------------- MAX31855 GND / SHT31 GND
D13 --------------- MAX31855 CLK
D10 --------------- MAX31855 CS
D12 --------------- MAX31855 DO
                    MAX31855 T+ / T- ---- K型熱電対（プローブに固定）
A4 ---------------- SHT31 SDA
A5 ---------------- SHT31 SCL
                    SHT31 ADDRはLOW（0x44）
```

LEDは幼虫やプローブを隠さない視野の隅に置きます。ペダルは接触の目印で、ヒーターの制御は行いません。熱電対は非接地型を使い、先端や取付箇所が電気的にGNDにつながらないようにします。[MAX31855のメーカー配線説明](https://learn.adafruit.com/thermocouple?view=all)も確認してください。SHT31の電源・アドレスは[メーカーの端子説明](https://learn.adafruit.com/adafruit-sht31-d-temperature-and-humidity-sensor-breakout/pinouts)に従います。

Arduino IDEで「Arduino AVR Boards」（1.8.3以降）と「Adafruit MAX31855 library」「Adafruit BusIO」を入れます。`arduino/noci_rig.ino` を開き、IDEから同名フォルダーへの移動を求められたら `noci_rig/noci_rig.ino` として別の作業場所に保存します。Uno / Nanoとポートを選んで書き込みます。Nano互換品ではOld Bootloaderの指定が必要な場合があります。

115200 baudのシリアルモニターで確認します。確認後はモニターを閉じて録画ソフトへポートを渡します。

```text
T,1050,42.25,24.50,55.00
P,1240,1
P,1780,0
```

`T` は約50msごとの送信時刻（Arduinoのmillis）、プローブ℃、室温℃、相対湿度%。`P` は10ms安定して押下/解除と判定した時刻と1/0です。LEDもその状態に合わせます。プローブは約100ms、室温・湿度は約1秒ごとに測り、最新値を送ります。欠測・断線は `nan`、JSONの集計値は有効な測定だけを使います。SHT31の変換中もペダルを監視します。

## PCへのインストール

### Linux（Ubuntuの例）

```bash
sudo apt install python3-venv python3-tk ffmpeg
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

シリアルの権限がない場合は `sudo usermod -aG dialout "$USER"` を実行してログインし直します。映像デバイスの権限も確認します。必要なら `v4l2-ctl --list-formats-ext -d /dev/video0`（v4l-utils）で1080pの対応fpsを調べます。

### Windows（手で入れる場合）

ふつうは README の `windows_setup.bat` を使ってください。手で入れる場合は、python.org版PythonをTcl/Tk付きでインストールします。FFmpeg（`ffmpeg.exe` と `ffprobe.exe`、libx264対応）をインストールし、PATHに追加します。

```powershell
py -3 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.txt
ffmpeg -version
ffprobe -version
```

## 設定と起動

保存先の `genotypes.yaml`（初回に `genotypes.example.yaml` から写されます。画面の右の「系統と実験者の一覧を直す」で開けます）の `genotypes` を実際の系統へ置き換え、`experimenters` に実験者名を並べてください。例示の系統のまま実験に使わないでください。画面では一覧から選択します。実験者、幼虫の段階、餌、メモは保存先の `preferences.json` に記憶します。

起動は一つのコマンドです（インストール後、リポジトリ内で）。

```bash
.venv/bin/python recorder.py
```

Windowsでは `.venv\Scripts\python.exe recorder.py` です。Arduinoなしなら上のまま使えます。Arduinoを使う場合はLinuxで `--serial /dev/ttyACM0`、Windowsで `--serial COM3` を追加します。別のカメラは `--device 1` 等で選びます。使用できないシリアルポートでも映像は保存し、JSONに `serial_error` を残します。

保存先は初回の起動で選び、PC の設定（Windows は `%APPDATA%\LarvaRig\settings.json`、Mac は `~/Library/Application Support/LarvaRig/settings.json`、Linux は `~/.config/LarvaRig/settings.json`）に残します。環境変数 `NOCI_ROOT` または `--root 保存先` が優先です。Linuxでは `export NOCI_ROOT=/保存用ディスク/noci`、PowerShellでは `$env:NOCI_ROOT = 'D:\noci'` のように設定します。

1. 実験者、系統、幼虫の段階、餌、メモを選びます。
2. 「録画開始」を押します。系統名は画面から隠れ、設定欄が固定されます。録画中の映像はPCに表示されます。
3. ペダルを踏んで接触の目印を記録します。
4. 「停止」を押して保存完了を待ちます。保存フレーム数と欠落数を確認します。
5. 「次の幼虫」を押すとL02、L03…へ進みます。次の系統を選んで録画します。同じ日・保存先では再起動後も続きのIDを割り当てます。停止後の同じIDへの追記は行いません。

ウィンドウを閉じた場合も録画を止め、動画とJSONの保存完了後に終了します。強制終了・停電ではファイルが途中になることがあります。予約ファイルを残して次回の上書きを防ぎます。

## 保存内容と盲検用キー

```text
NOCI_ROOT/
  preferences.json
  keys/2026.10.23.json                  ← 系統名とG1等の対応。解析担当へ渡さない
  raw/2026.10.23/
    2026.10.23_Heat_rig1_Genotype_G1_ID_L01_Exp_YourName.mkv
    （同じstem）.frames.csv
    （同じstem）.serial.csv
    （同じstem）.json
    （同じstem）.ffmpeg.log
    .L01.reserved                        ← 上書き防止用
```

日付ごとに系統をランダムな順でG1…に割り当てます。その日は再起動しても割り当てを維持し、新しい系統は末尾へ追加します。`keys/` を消すと対応が失われるので、動画とは別に管理・バックアップしてください。Linuxではキーを所有者のみ読み書きできる権限で保存します。Windowsではフォルダーのアクセス権も設定してください。系統名を餌やメモへ書くとそこから分かってしまうため、盲検で渡す記録には書かないでください。

- `.mkv`: FFmpegのH.264、CRF 18、ultrafast。OpenCVで取得したフレームを別スレッドで保存します。MJPEGの再圧縮やパススルーは選択しません。
- `.frames.csv`: `frame_index`（動画の0始まり番号）、`host_monotonic_ns`（PCで画像を取得した直後の単調時刻、ns）、`capture_index`（取得側の0始まり番号）。停止時にffprobeで動画内のフレーム数と照合します。
- `.serial.csv`: 全受信行をPCの同じ単調時刻とともに保存します。`valid=0` は不正な形式です。温度の全経過は `T` 行から取り出せます。Arduinoのmillisが折り返したり再起動してもPC時刻を使います。
- `.json`: `rig_id`、`assay: Heat`、盲検コード、幼虫ID、実験条件、温度・湿度の平均/最小/最大/件数、fps、解像度、入力機器、欠落、ペダルイベント、ソフト版、終了状態。既存の逃避実験の `individual_id`、`temperature`、`humidity`、`recording_fps` に対応する項目も持ちます。段階は `stage` に保存し、日齢不明の `age` はnullです。元の逃避実験ファイルは変更しません。

Arduinoなしでは温度・湿度・プローブ集計と `pedal_events` はnullです。接続済みでイベントがなければ空配列です。撮影中にセンサーが切れた場合、取得済みの値とエラーを残します。

## 時刻と欠落の読み方

PC時刻は撮像素子の露光時刻ではありません。`pedal_events[].camera_frame` はシリアル受信時刻に最も近い**保存済み**フレームです。映像の開始前・終了後のイベントはnullにし、受信行自体は残します。`frame_time_delta_ms` は対応フレームとイベントの時刻差です。USB/HDMIのバッファ遅延があるため、LEDの見え始めと対応フレームを実機で比べてください。LEDを見て実際の接触時刻を補正できます。ハードウェア同期を保証するものではありません。

`dropped_frames` は保存待ちキューが満杯になって落とした枚数です。`estimated_missing_frames` はPCの取得間隔がfpsから期待する間隔より長かった分の推定です。OSの待ち時間でも増えるため、確定した欠落ではありません。UVC内部で失われた枚数はOpenCVから確定できず、`device_dropped_frames` はnullにしています。0枚の表示から装置全体の欠落ゼロとは判断しません。

実カメラでは1080p MJPEG・60fpsを要求し、24フレームの実測が50fps未満なら30fpsで開き直します。1080pを受け付けないWebカメラでも、取得できた解像度・fpsを記録して使えます。JSONの `capture_attempts`、`resolution`、`fps`、`measured_capture_fps` を確認してください。

MKVは指定fpsの等間隔で再生されます。取得間隔に揺れや欠落がある場合、実時間の解析には必ずCSVを使います。H.264は非可逆圧縮です。最初にLEDや幼虫の輪郭が解析に十分残るか確認してください。

## 装置なしで試す

画面付きで模擬映像・模擬センサーを使う場合:

```bash
.venv/bin/python recorder.py --simulate --root /tmp/noci-demo
```

画面なしで1080p60を10秒間保存する場合:

```bash
.venv/bin/python recorder.py --simulate --headless --duration 10 --root /tmp/noci-test
```

`--simulate --no-serial` でArduinoなしを試せます。`--fps 30` で模擬映像を30fpsにできます。`--video test.avi --headless` なら動画を元のfpsで最後まで読みます（`--simulate` を加えるとセンサーも模擬になります）。動画の内容をループして水増ししません。

```bash
.venv/bin/python -m unittest discover -s tests -v
```

画面がある場合はGUI操作の試験も実行します。画面がない場合、その1件だけスキップします。模擬出力は実験データとは別の保存先に置いてください。

## Mac で録画する

1. `mac_setup.command` をダブルクリック（最初の 1 回だけ）。Homebrew・ffmpeg・Python・道具を入れ、道具を `~/Library/Application Support/LarvaRig` に入れ、デスクトップに「幼虫の録画」を作ります。途中で Mac のパスワードを聞かれることがあります。
2. カメラの HDMI → 取り込み機 → Mac の USB-C をつなぎ、デスクトップの「幼虫の録画」をダブルクリック。取り込み機は自動で選びます（内蔵カメラ・iPhone は外します）。選び直すときは `--device 番号`。
3. 初回は「カメラへのアクセス」を許可します。映らない時は「システム設定」→「プライバシーとセキュリティ」→「カメラ」でターミナルをオン。

- Mac では映像を専用回路（h264_videotoolbox、40Mbps）で圧縮します。Linux / Windows は libx264 です。
- Windows では ffmpeg の DirectShow に取り込み機の名前を渡して受け取ります（MJPEG の 1080p を先に試し、無ければ非圧縮）。内蔵カメラは外して選びます。選び直すときは `--device "機器の名前"`、番号で OpenCV から開くときは `--device 0`。
- ファイル名には系統名がそのまま入ります（例 `2026.11.13_Heat_rig1_Genotype_example-control_ID_L01_Exp_YourName.mkv`。空白と _ は - に）。系統を隠すのは印付けの段階だけです。前の匿名コード（G1…）で録る時は `--blind` を付けます。

## 入力欄

ほとんどの欄は選ぶ形で、前回の値を覚えます。保存する値は英語・数字で、手で付ける記録の表（Date・Genotype・Feed・Others）とそろえています。

| 欄 | 選び方 | 最初の値 |
|---|---|---|
| 実験者・系統 | genotypes.yaml の一覧 | 前回の値 |
| 段階 | L3 / L3 feeding / L3 wandering / L2 / L1 / unknown | L3 |
| 餌 | standard food / water / sucrose / yeast / AutoS / starved（一覧にない値も書ける。書いた値は次から一覧に出る） | standard food |
| 餌の時間 | - / 10 min / 30 min / 1 h / 2 h / 4 h / overnight（書ける） | - |
| プローブの温度 | 45.0 / 45.5 / 46.0 / 46.5 / 47.0 °C（書ける） | 46.0 °C |
| その他 | 自由に書く | 空 |
| 詳しく：日齢 | - / 72 / 96 / 120 h AEL（書ける） | - |
| 詳しく：飼育の温度 | 25 / 18 / 29 °C（書ける） | 25 °C |

## 反応のキー

録画中に 1 キーで反応を記録し、録画を止めて保存し、次の幼虫へ進みます（画面のボタンでも同じ）。

| キー | 反応 | 記録の値 |
|---|---|---|
| r（テンキーは 0） | 回転 | roll |
| 1 | C字だけ | c_bend_only |
| 2 | 無視（反応なし） | no_response |
| 3 | 失敗（壁へ行った・離れた・うまく当てられなかった） | failed |

- 記録（.json）の `quick_outcome` に、反応・押した時刻にいちばん近いコマの番号・録画の頭からの秒を残します。押すまでの遅れを含む大まかな時刻です。
- 「続けて録る」は最初から印ありで、反応のキーを押すと保存してすぐ次の幼虫を録り始めます。録画開始を押すのはその日の最初だけ。本当に止める時はスペースキーか停止ボタン（印の有無は覚えます）。
- スペースキー・停止ボタン・Enter（テンキーの Enter も）で止めた時は、反応は記録しません。
- Bluetooth のテンキー（例 エレコム TK-TBM023SKBK）でそのまま使えます。0 = 回転、1・2・3 は同じ、Enter = 停止。
