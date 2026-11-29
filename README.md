# FFXIV 繁體中文補丁

用繁體中文 CSV 替換《Final Fantasy XIV》國際服的文字。Windows 桌面版可產包、套用與還原，也支援只換文字或字體。

## 開始使用

1. 安裝 Python 3.11 或更新版本，並保留 Windows 安裝程式的 Tcl/Tk 選項。
2. 雙擊 [FFXIV繁中補丁.pyw](FFXIV繁中補丁.pyw)。
3. 選擇遊戲安裝目錄、備份位置、語言槽和 CSV。隨附的 `resource/rawexd` 是 7.4 的繁中資源，其他版本可選擇對應的定稿 CSV。
4. 關閉遊戲和啟動器，再按「備份並套用」。需要復原時選擇同一個備份目錄，按「還原原檔」。

有 Python 產出的 SqPack 時，可切換到「已有 SqPack 補丁」，選擇含 `ffxiv-patch.json` 的資料夾。

文字匯出、簡繁轉換、審校、驗證與命令列操作見 [Python 使用說明](docs/PYTHON.md)。移植的驗證結果見 [Java 與 Python 審核報告](docs/java-python-audit.html)。

原版實作與歷史使用說明保存在 [Java 分支](https://github.com/GpointChen/FFXIVChnTextPatch-GP/tree/java)。本專案使用 [GPL-3.0](LICENSE)。
