# 幼虫の録画：Windows の準備（windows_setup.bat から呼ばれます）。何度やり直しても大丈夫です。
# 入れる場所は %LOCALAPPDATA%\LarvaRig（管理者の権限は要りません）。
#   python\  … Python 3.12（この道具専用。PC のほかの Python には触りません）
#   ffmpeg\  … 動画の保存に使う ffmpeg
#   venv\    … 道具の部品
#   app\     … 録画の道具（起動のたびに GitHub の最新版に入れ替わります）
param([switch]$NoPause, [switch]$NoShortcut)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # 進み具合の表示を出すとダウンロードがとても遅くなるため
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Src = Split-Path -Parent $PSScriptRoot
$LR = Join-Path $env:LOCALAPPDATA 'LarvaRig'
$PyVer = '3.12.10'
$PyDir = Join-Path $LR 'python'
$Py = Join-Path $PyDir 'python.exe'
$Venv = Join-Path $LR 'venv'
$VPy = Join-Path $Venv 'Scripts\python.exe'
$App = Join-Path $LR 'app'
$FF = Join-Path $LR 'ffmpeg'

function Done($msg) {
    Write-Host ''
    Write-Host $msg
    if (-not $NoPause) { Read-Host 'Enter で閉じます' | Out-Null }
}

try {
    New-Item -ItemType Directory -Force -Path $LR | Out-Null

    Write-Host '== 1/5 Python'
    if (-not (Test-Path $Py)) {
        $exe = Join-Path $env:TEMP "python-$PyVer-amd64.exe"
        Write-Host "Python $PyVer を取ってきます…"
        Invoke-WebRequest "https://www.python.org/ftp/python/$PyVer/python-$PyVer-amd64.exe" -OutFile $exe
        Write-Host 'Python を入れています（1〜2 分）…'
        $p = Start-Process $exe -Wait -PassThru -ArgumentList @('/quiet', 'InstallAllUsers=0', "TargetDir=`"$PyDir`"",
            'PrependPath=0', 'Include_launcher=0', 'Include_test=0', 'Include_tcltk=1', 'Include_pip=1', 'Shortcuts=0', 'AssociateFiles=0')
        Remove-Item $exe -ErrorAction SilentlyContinue
        if (-not (Test-Path $Py)) { throw "Python を入れられませんでした（終了コード $($p.ExitCode)）" }
    }
    & $Py -c "import tkinter" 2>$null
    if ($LASTEXITCODE -ne 0) { throw 'Python の画面の部品（tkinter）がありません。%LOCALAPPDATA%\LarvaRig\python を消してから、もう一度開いてください。' }

    Write-Host '== 2/5 ffmpeg'
    if (-not (Test-Path (Join-Path $FF 'bin\ffmpeg.exe'))) {
        $zip = Join-Path $env:TEMP 'larva-ffmpeg.zip'
        $tmp = Join-Path $env:TEMP 'larva-ffmpeg'
        Write-Host 'ffmpeg を取ってきます（約 150 MB）…'
        Invoke-WebRequest 'https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip' -OutFile $zip
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
        Expand-Archive $zip -DestinationPath $tmp -Force
        $top = Get-ChildItem $tmp -Directory | Select-Object -First 1
        Remove-Item $FF -Recurse -Force -ErrorAction SilentlyContinue
        Move-Item $top.FullName $FF
        Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }
    & (Join-Path $FF 'bin\ffmpeg.exe') -hide_banner -version | Select-Object -First 1

    Write-Host '== 3/5 録画の道具'
    if ((Resolve-Path $Src).Path -ne $App) {
        Remove-Item $App -Recurse -Force -ErrorAction SilentlyContinue
        New-Item -ItemType Directory -Force -Path $App | Out-Null
        Get-ChildItem $Src -Force | Where-Object { $_.Name -notin @('.git', 'data', '.previous', '__pycache__') } |
            Copy-Item -Destination $App -Recurse -Force
    }

    Write-Host '== 4/5 道具の部品（数分かかります）'
    if (-not (Test-Path $VPy)) { & $Py -m venv $Venv; if ($LASTEXITCODE -ne 0) { throw '部品の置き場を作れませんでした' } }
    & $VPy -m pip install -q --disable-pip-version-check --upgrade pip
    & $VPy -m pip install -q --disable-pip-version-check -r (Join-Path $App 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { throw '部品を入れられませんでした。ネットにつながっているか確かめて、もう一度開いてください。' }

    Write-Host '== 5/5 デスクトップ'
    if (-not $NoShortcut) {
        $desk = [Environment]::GetFolderPath('Desktop')
        $sh = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $desk '幼虫の録画.lnk'))
        $sh.TargetPath = Join-Path $App 'windows_start.bat'
        $sh.WorkingDirectory = $App
        $sh.Description = '幼虫の熱刺激の録画'
        $sh.Save()
        Write-Host 'デスクトップに「幼虫の録画」を作りました。'
    }

    Done @'
準備ができました。使い方:
  1. カメラの HDMI → 取り込み機 → PC の USB（青い USB 3 の口）をつなぐ
  2. デスクトップの「幼虫の録画」をダブルクリック
     初めての時は、録画を保存するフォルダーを選びます
  3. 映らない時は、Windows の「設定」→「プライバシーとセキュリティ」→「カメラ」で
     「デスクトップ アプリにカメラへのアクセスを許可する」をオンにしてください
開くたびに、道具は自動で最新の版になります。
'@
    exit 0
}
catch {
    Done ("うまくいきませんでした：" + $_.Exception.Message + "`nこの画面の写真を撮って、道具を作った人に送ってください。")
    exit 1
}
