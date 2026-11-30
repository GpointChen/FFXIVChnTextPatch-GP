# Python 文本工具

使用 Python 3.11 或更新版本，從本專案根目錄執行。工具只用 Python 標準函式庫。各節範例請使用自己的遊戲安裝目錄與工作資料夾。

```powershell
python -B -m ffxiv_patch validate --source ../data/backup-20251219 --reference ../data/ffxiv-20251219-JP --language ja --table Achievement --table Addon
python -B -m ffxiv_patch build --source ../data/backup-20251219 --language ja --font-dir resource/font --output ../data/python-patch-sample
```

`validate` 可省略 `--table` 以掃描完整 CSV 目錄，或加上 `--json` 供腳本讀取。若比對歷史補丁，可用 `--csv-dir` 指定與補丁同版的 CSV。驗證命令遇到編碼、資料格式或參考輸出差異時會回傳非零狀態。

`build` 在新輸出目錄產出 variant 1 文本和選用字庫。它按歷史樣本的方式附加 `.dat0` 並改寫 `.index` 的指向，重讀每個改寫的資源後才發布。可重複指定 `--table` 建置指定表，或省略它整批產包。輸出內的 `ffxiv-patch.json` 記錄原檔與補丁檔的 SHA-256。若 `--source` 指向遊戲安裝根目錄，也記錄 `game/ffxivgame.ver`。

CSV 統一用 UTF-8 讀取，可含 BOM。與歷史補丁比對時，可重複指定 `--exclude-reference-table TABLE` 來排除指定表的歷史比對。這些表的欄位和指令碼照常驗證，也會納入產包。

## CSV 模式與桌面工具

在 Windows 安裝 Python 後，雙擊 [FFXIVPatchTool.pyw](../FFXIVPatchTool.pyw) 開啟主視窗。

範例設定選擇日文槽，並勾選替換文本和字體。

![FFXIV 補丁工具的日文槽範例設定](patch-tool-example-config.jpg)

- 選擇遊戲安裝目錄和備份位置。瀏覽至備份的上層資料夾時，工具會填入新的備份目錄名稱。
- 選擇「CSV 與字體」，選擇要覆蓋的遊戲語言槽，並指定 CSV 和字體目錄，再按「備份並套用」或「只產生補丁…」。只產包會將結果放在選定的輸出位置。
- 已有補丁時，選擇「已有 SqPack 補丁」，並指定含有 `ffxiv-patch.json` 的目錄。
- 要復原時，選擇當初的備份目錄，再按「還原原檔」。遊戲與啟動器關閉後再套用或還原。
- 「保護表與欄位」預設勾選，會略過設定中的整張表及部分欄位。取消勾選後可用自備 CSV 套用這些內容。「排除表／目錄」仍會依使用者的設定略過。
- 勾選「輸出簡體（逐字）」可將 CSV 內的繁體中文轉為簡體。只套用一字對一字的 OpenCC 字表，可辨識的 SeString 分支只轉換顯示文字，指令參數及未知指令原封保留。
- 套用時會以 SHA-256 比對遊戲檔案。偵測到已套用或中斷的補丁時會詢問是否繼續。如果新舊補丁對應同一組原檔，確認後可以用現有備份還原，再套用新補丁。

也可從終端機啟動相同視窗。

```powershell
python -B -m ffxiv_patch gui
python -B -m ffxiv_patch --log-file debug.log build --source ../data/backup-20251219 --language ja --exclude-table quest --exclude-table Addon --output ../data/text-only
python -B -m ffxiv_patch build --source ../data/backup-20251219 --font-only --font-dir resource/font --output ../data/font-only
```

桌面版將設定儲存到 `ffxiv-settings.json`。已有舊版設定時，可在首次啟動透過 `gui --java-settings` 指定 Java 的 `global.properties`。視窗顯示產包和檔案操作進度，詳細日誌保存在設定檔旁的 `debug.log`。命令列也可用 `--log-file` 保存日誌。

命令列產包及回讀簡體文本時，分別在 `build` 與 `validate` 加上 `--simplify`。

### 調整保護範圍

關閉 GUI 後可編輯 `ffxiv-settings.json`。首次儲存設定後會有以下欄位。

- `protection_enabled` 記錄「保護表與欄位」的勾選狀態。
- `protected_tables` 列出要保護的表名。子目錄中的表用完整相對路徑，例如 `quest/006/TstPln905_00659`。
- `protected_columns` 以表名對應欄號陣列。欄號用 EXH 的編號，從 0 開始。想允許替換某欄，可從對應陣列移除該欄號。

命令列的 `build` 和 `validate` 也使用預設保護。可加 `--settings ffxiv-settings.json` 沿用 GUI 的保護範圍與開關，或加 `--no-protection` 直接關閉。額外排除的表仍由 `--exclude-table` 指定。這項設定只用在 CSV 產包和驗證。

## 產生 Windows 發佈包

在 Windows 的 Git 專案副本中安裝 PyInstaller，使用未套補丁的國際服安裝目錄執行下列指令。`--baseline-manifest` 可用既有補丁清單中的原版 SHA-256 核對來源。

```powershell
python -m pip install PyInstaller==6.19.0
python -B -m scripts.create_release --source D:/FFXIV-Global-Clean --csv-dir resource/rawexd --version p0.0.1 --output ../data/release-p0.0.1
```

產出六個 ZIP。

- PYW 版使用已安裝的 Python。
- Portable EXE 版請整包解壓，保留執行檔旁的資源及執行環境。
- Java 版開啟 `FFXIVChnTextPatchGP.exe`，需要 Java 16.0.1 或以上。打包時使用固定 Java 提交的啟動器，與兩個 Python 包共用 `--csv-dir` 指定的 CSV 和字體。若是淺層複製且缺少 Java 提交，先執行 `git fetch origin java`。
- 日文、英文直替包包含指定的文本和高畫質字體。原檔還原包包含同版客戶端的六個原始檔案。

如果已有同一客戶端版本的原檔還原包，可以加上 `--skip-restore`，只重新打包另外五個 ZIP。

### 從 GitHub 建立發布草稿

在 Actions 選擇「Build release draft」，以 `main` 手動觸發。輸入補丁版本、`game/ffxivgame.ver` 的客戶端版本，以及已有原檔還原包的 Release tag。流程會核對原檔 ZIP 的雜湊，產出五個 ZIP 並附到新 Release 草稿。沿用舊 Release 原檔時，新草稿會連到原本的還原包。

遊戲換版時，先把六個原始檔案壓成 ZIP，上傳到本次的 Release 草稿。ZIP 檔名用 `FFXIVChnTextPatch-GP-<補丁版本>-<客戶端版本>-restore-originals.zip`，檔案直接放在 ZIP 根目錄。觸發時將本次補丁版本同時填為 `baseline_release`。同一草稿會保留上傳的還原包。

使用直替包或原檔還原包前，請核對檔名的客戶端版本。關閉遊戲與啟動器後，將所選 ZIP 中的六個 `.win32.*` 遊戲檔放到國際服的 `game/sqpack/ffxiv`。直替包內的 `ffxiv-patch.json` 供桌面工具驗證套用使用。

`--exclude-table quest` 會排除該目錄下所有表。`--exclude-table Addon` 只排除同名表。此選項也可用在 `validate`。文本與字庫產包仍沿用歷史補丁的 `.index` 指標和 `.dat0` 附加方式，`.index2` 原樣複製。離線讀取器另支援 `.index2`、type 3 和多 mip 紋理讀取。目前已實測的字庫產包輸入為 repo 裡的單 mip 高畫質字庫。

## 匯出與自動產包

以下範例把繁中來源客戶端的 `tc` 文本寫入國際服的 `ja` 槽。實際使用時以兩套客戶端的安裝根目錄取代範例路徑。只需要 CSV 時，可單獨執行 `export`。

```powershell
python -B -m ffxiv_patch export --source D:/FFXIV-TC --language tc --output ../data/tc-rawexd
python -B -m ffxiv_patch pipeline --translation-source D:/FFXIV-TC --translation-language tc --source D:/FFXIV-Global --language ja --font-dir resource/font --output ../data/patch-run
```

`pipeline` 自動匯出 `rawexd/`、驗證目標欄位與指令碼、產出 `patch/`，並留下 `validation.json` 和 `run.json`。後者記錄兩端版本、語言、跳過的來源表和產包統計。每次執行使用新的輸出目錄。

舊流程用 SaintCoinach 匯出後，會再執行腳本只保留 FFXIV 字串欄位。Python 在匯出時依 EXH 的字串型別（type 0）篩選，CSV 保留 row ID、字串欄位與欄位資訊。產包會保留目標 EXD 的非文字資料。Python 匯出涵蓋具指定語言的 variant 1 字串欄位。需要匯出子列、非文字欄位或關聯欄位名稱時，可用 SaintCoinach。兩套客戶端版本不同時，可從驗證報告查看未對應的列與欄位。

EXH type 0 也可存放腳本指令。匯出、審校、定稿、驗證及產包會排除根表 `Quest` 的欄位編號 50–99 及 `CustomTalk` 的 3–32。這些欄位包含 `ACTOR0` 和 `QUEST0` 等指令參數。產包會依目標 EXH 保留對應字串的原位元組。`CustomTalk` 的 `MainOption`、`SubOption` 和各任務的對話表仍依通常的文字規則處理。這些欄位編號已核對 7.15 匯出、7.4 中國服和國際服的 EXH，以及 2026.11.03 國際服的 EXH。

`Completion` 的讀音欄 `GroupTitle`（欄位 4、位移 4）也排除。新 CSV 省略整欄，產包以目標 EXH 保護該欄，讓舊 CSV 帶有讀音時也能沿用目標客戶端的原值。

文本補丁保留目標客戶端的創角名字池、地區版製作人員名單與連結（`CharamakeName`、`CreditListText`、`CreditCast`、`WebURL`），並略過未收錄的測試任務 `quest/006/tstpln905_00659`。同時保留 `Aetheryte` 和 `ClassJob` 的識別欄，以及 `Completion` 的查表引用。匯出、審校、定稿、驗證和產包都使用這些範圍規則。

`CustomTalk.MainOption` 依一般文字欄位處理。有填值的 CSV 格子會套用到選定語言槽，包括原本留空的格子。`Fate` 的簡中來源若與目標日文逐位元組相同且無歷史定稿，就沿用目標原文。

## 簡中到繁中的審校流程

範例以相鄰的 `data` 資料夾存放自己的歷史匯出、定稿及遊戲副本。

舊國服 2025.12.09.0000.0000 已用 Python 從實際資料包匯出 7,014 份簡中 CSV，另有 762 張表缺少支援的文字資料而跳過。工作區的 `../data/chs-source-2025.12.09.0000.0000` 可供比對前版簡中原文。要自動沿用前版人工定稿，需先核對所用繁中定稿對應的來源版本。


比對 7.4 繁中匯出與定稿時，需考慮國際服 row ID 對應、國際服原字串、用詞修正和空值。定稿空值會在產包時沿用目標 EXD 的原文。


```powershell
python -B -m ffxiv_patch prepare-translation --source D:/FFXIV-CHS --old-simplified ../data/last-review/source --approved ../data/last-approved --target D:/FFXIV-Global --output ../data/next-review
python -B -m ffxiv_patch finalize-translation --review-run ../data/next-review --output ../data/next-approved --target D:/FFXIV-Global
python -B -m ffxiv_patch validate --source D:/FFXIV-Global --language ja --csv-dir ../data/next-approved
python -B -m ffxiv_patch build --source D:/FFXIV-Global --language ja --csv-dir ../data/next-approved --font-dir resource/font --output ../data/next-patch
```

已有匯出的簡中 CSV 時，用 `--new-simplified` 取代 `--source`。工具保留新版簡中於 `source/`，用 `resource/nlpcn` 的字表、詞表提出繁中候選，並把差異依表放在 `review/`。同一欄位的簡中原文與欄位識別都相同時，直接沿用舊繁中定稿。缺少舊簡中快照時，有差異的舊繁中值會留給人工判斷。SeString 的 IF、SWITCH 和 IFEQ 在解析通過後會轉換可見文字分支，保留比較條件及參數，並重算封包長度。無法辨認的指令保持原樣，含指令碼的審校項目會標記。

匯出、候選比對和定稿依預設規則省略指定欄位。套用 CSV 的工具預設使用同樣的保護。若舊 CSV 仍帶有受保護欄位，產包會根據 CSV 欄號及目標 EXH 位移過濾，保留目標資料的原位元組。自備 CSV 可透過「保護表與欄位」調整套用範圍。

- `Quest` 和 `CustomTalk` 保留腳本指令參數。
- `Completion` 和 `KtgTypeWordTextData` 保留讀音等欄位，顯示文字可翻譯。
- `Aetheryte` 和 `ClassJob` 保留已確認的語言專用欄位。

提供 `--target` 時，使用未套補丁的國際服日文槽和 [Addon 標題配對表](../resource/addon-title-pairs.json) 核對兩個 row ID 的原文。核對通過後，主標題在 CSV 留空，繁中寫入副標題。日文槽會保留原本的英文主標題，英文槽會保留自己的主標題。原文未變時可把原本的單一中文定稿搬到副標題。核對失敗的配對列入 `review/Addon.json`，候選欄留空。舊版中整組都還沒有文字的配對會略過。

### 可跨日文與英文槽的定稿

- `build --language ja` 與 `build --language en` 可用同一份定稿 CSV。用乾淨的目標客戶端分別產包，並在不同輸出目錄保存成品。
- 空白欄位保留選定語言槽的原字串。定稿時提供 `--target`，可自動清掉與兩槽都逐位元組相同的欄位，以及與日文槽逐位元組相同且含假名的原文。與日文同形但在英文不同的中文字保留，例如「神羅」。
- 國服缺值、但已確認翻譯的國際服專屬文字，可記在 [目標原文回退表](../resource/target-text-fallbacks.json)。簡中空白、欄位編號及國際服參考原文的指紋都符合時才套用。例如 `MainCommand` 第 99 列的「設定分享」和功能說明。
- 換行、樣式和 SeString 指令一律以原位元組編碼檢查。已辨認的條件分支只轉換顯示文字，保留參數。無法確認等效的動態指令在定稿留空，讓實際選定語言槽保留自己的參數。

### 提供給原版 Java 工具的單槽 CSV

用同一份審校紀錄分別定稿，並把對應槽的 CSV 目錄內容交給原版 Java 工具的 `resource/rawexd`。

```powershell
python -B -m ffxiv_patch finalize-translation --review-run ../data/next-review --target D:/FFXIV-Global --language ja --output ../data/next-csv-ja
python -B -m ffxiv_patch finalize-translation --review-run ../data/next-review --target D:/FFXIV-Global --language en --output ../data/next-csv-en
```

- 保留原文用無引號的空欄表示。Java 的 CSV 路徑收到空欄的 `null` 時，會寫回該語言槽的原字串。有值的 CSV 欄位仍加引號，以保留首尾空白、換行和逗號。
- 單槽定稿會清掉與所選槽原值完全相同的內容。

### 例外處理一覽

| 範圍 | 規則 |
| --- | --- |
| 整表保留 | `CharamakeName`、`CreditListText`、`CreditCast`、`WebURL`、`quest/006/TstPln905_00659` 保留目標資料。 |
| 整欄排除 | `Quest` 的 EXH 欄 50–99、`CustomTalk` 的 3–32、`Completion` 的 2 和 4、`KtgTypeWordTextData` 的 1、`Aetheryte` 的 17、`ClassJob` 的 30。欄號從 0 開始。 |
| 執行時佔位 | 整格為 `_rsv_…` 時，簡中匯出保留原值，補丁 CSV 留空。 |
| 國服已帶日文 | `Fate` 中尚無舊定稿、又與國際服日文槽逐位元組相同的來源留空。定稿的雙槽清理也會處理其他表的已知原文。 |
| 低優先與國服專屬 | `●` 開頭先標記低優先。能確認目標是同類標記或空值時可留空；國服有值而國際服空白或實體不一致時，依審校保留目標。 |
| 欄位或列號變化 | `NpcYell` 唯一文字欄從 11 改到 13，位移仍是 0，可沿用未變定稿。新版 `Adventure` 和 `Stain` 的欄號整體加 2，審校時再比對位移和兩版國際服原文。`CompleteJournal` 的重排列號以非文字欄、舊新原文識別同一筆。 |
| 詞形和空白 | 上下文可用 `traditional.txt` 的詞條處理，例如「寄葉五三式」「魔劃圓斬·三段」「銀狼革地圖（G16）」。歷史空白審校分成四語一致的 22 格、按日文槽保留的 3 格、確認可去除首尾空白的 10 格。 |
| 個別審校紀錄 | 以表、列、位移、欄號與來源指紋限制適用範圍。可記保留目標、重轉、重轉並裁空白、整格定稿。來源改變後回到審校；新增的國服空值回退同時檢查目標原文指紋。 |
| 格式與相容性 | 匯出只收 EXH 的字串欄，略過不支援的子列及無對應語言的表。CSV 以 UTF-8（可有 BOM）讀取，空白或缺列沿用目標。CSV 歷史重複列以最後一筆為準；兩張已知重複表已修正，15 張舊檔的歷史一致性證明依原約定略過。 |

簡中來源欄位若整格是 `_rsv_` 佔位字串，原字串會留在 `source/`，候選及定稿 CSV 則留空。產包時會沿用目標 EXD 原值，讓遊戲在執行時使用該佔位符。用 7.4 的 `Action` 匯出及定稿重跑，93 格皆正確留空。

前版校正可用同版簡中、繁中匯出及實際定稿辨認，並記錄字表版本、表名、row ID、欄位與原文。繁中候選與定稿相同的校正已可由當前詞庫重現。定稿與候選有差異且新版原文未變時可沿用既有定稿，原文改動時則以舊校正供審校參考。7.4 的 `Achievement` 有 37 處「只 → 隻」已可重現，兩處「併 → 並」及一處標點差異仍需依賴定稿。

`resource/nlpcn/traditional.txt` 的「審校定稿詞形」區段存放可同時套用到簡中候選與已審定繁中的完整詞形。例「魔劃圓斬·三段」按實際技能命名保留「三段」，優先於一般的「·三 → ·參」。其餘文字與 SeString 指令保持既有審校結果。

`--reviewed-overrides` 可匯入已有定稿依據的 JSON。檔案包含 `format: 1` 與 `cells`。每筆以表、列、位移、欄位編號和簡中指紋定位。支援保留目標原文、依詞表重新轉換、去除轉換結果的首尾空白，以及有依據的整格定稿。重轉有結果指紋，也可指定同列不同原文欄位。需核對目標值的例外另保存目標指紋。SHA-256 用簡中欄位解開十六進位標記後的位元組計算。表名、列、欄位識別或原文有變時，相關資料會列為待審或未對應，既有覆寫不會自動套用。

在 `review/` 裡修改每筆的 `decision`。使用 `"candidate"` 接受轉換稿、`"keep"` 保留舊定稿，或 `{"text":"新的定稿"}` 手動輸入。每筆待審欄位都定案後，`finalize-translation` 才會產生新版最終 CSV。`removed` 內的資料供查閱，已從新版移除。下次更新時，把這次的 `source/` 和定稿 CSV 分別作為前版資料。

### 回放 7.15 到 7.4

以舊 SaintCoinach 的 7.15 簡中匯出、提交 `68398b93` 的繁中定稿和 Python 的 7.4 簡中匯出執行審校。提交 `33d255f6` 的 7.4 定稿只用於事後比對。回放時將待審項目一律選為候選稿，以量測無人工校正時的重現率。重跑以下指令時，請指定新的輸出目錄。

```powershell
python -B -m ffxiv_patch prepare-translation --new-simplified ../data/chs-source-2025.12.09.0000.0000 --old-simplified ../data/replay-715-to-740/saintcoinach-chs-715 --approved ../data/replay-715-to-740/approved-715/resource/rawexd --table Achievement --table Action --table Addon --table InstanceContentTextData --output ../data/replay-715-to-740/four-tables
```

四表產出的 CSV 在 73,919 個至少一側有值的共同欄位中，73,685 個與歷史定稿相同。234 個差異含 115 個按現行規則留空的 `_rsv_` 佔位符，另有一個格子只在產出 CSV 有值。這批 CSV 可在 2025-12-19 的國際服檔案上產包，並重讀驗證四個 EXD 頁面。

全量回放省略四個 `--table` 參數。用候選稿處理 214,339 項待審後，`finalize-translation` 產出 7,014 份 CSV。在 6,997 張可比對的表中，1,288,268／1,291,304 個至少一側有值的共同欄位相同（99.76%）。3,036 個共同欄位有差異，其中 191 個為按照新規則留空的 `_rsv_`。共同表另有 102,442 個非空欄位只在本次產出，主要來自 `Quest` 和 `CustomTalk` 中歷史定稿未收錄的指令參數欄位。15 張既有編碼例外略過一致性比對，53 張表只存在於歷史定稿，兩張表只存在於本次產出。共有 21 份 CSV 檔案逐位元組相同。

啟用指令參數篩選後，重新定稿移除了本次回放多出的 101,130 個非空指令參數欄位。用帶有這些欄位的舊 CSV 在 2025-12-19 國際服檔案產包，重讀 EXD 確認這兩表的 302,490 個指令參數欄位均維持原位元組。

排除 `Completion` 讀音欄後，原本 3,036 個共同欄位差異有 1,436 個移出比對範圍。用原先含讀音欄的 CSV 產包，重讀確認 `Completion` 的 2,940 筆讀音皆保持目標 EXD 的原位元組。

`NpcYell` 的文字欄編號從 11 改為 13，兩版位移均為 0。初次回放對欄位編號變更會建立 `schema` 待審項目。若一律採用候選稿，有 403 格與 7.4 歷史定稿不同。歷史定稿在這 403 格全數沿用 7.15 定稿，其中 399 格的簡中原文兩版也完全一致。地圖等級如「G16」則是 7.4 定稿新增的資訊，兩版簡中均無該註記。

已加入 `NpcYell` 位移 0 的欄位 11→13 對應。重跑確認 399 格未變的原文沿用舊定稿，剩下四格以 7.4 簡中原文轉換，更新目前 `resource/rawexd/NpcYell.csv` 並驗證產包的 EXD。

套用現行收錄規則與 SeString 轉換後，7.15 → 7.4 的未審草稿在排除刻意留空的佔位符後，與目前 7.4 定稿有 633 格差異。從已知 7.4 定稿匯入這 633 筆有來源指紋的審校決策後，整批產出 7,009 份 CSV，重讀驗證 7,137 個 EXD 頁面。6,994 張具有歷史比對的表中，所有非佔位符的共同欄位都與定稿相符，雙方沒有單邊多出的非空欄位。98 格 `_rsv_` 已直接對照產出 EXD，確認保留國際服原值。15 張既有例外照原約定略過一致性比對，仍納入產包。

## 套用與還原

關閉遊戲和更新程式，再以對應的遊戲根目錄執行。為每次新版本的補丁指定不同的備份目錄。同個補丁重跑時使用同一目錄。任一步驟中斷後，可重新執行該命令。

```powershell
python -B -m ffxiv_patch apply --game D:/FFXIV-Global --package ../data/patch-run/patch --backup ../data/backup-for-patch-run
python -B -m ffxiv_patch restore --game D:/FFXIV-Global --backup ../data/backup-for-patch-run
python -B -m unittest discover -s tests
```

套用前會檢查套件、目標版本和原檔雜湊，再建立備份。還原只接受該次備份對應的原檔或補丁檔雜湊。2025-12-19 歷史檔案已用於離線驗證文本和 51 個字庫資源，套用與還原已在複製的遊戲目錄驗證。繁中正式客戶端的整批匯出和遊戲內顯示仍需實機確認。

Java 的 `backup/` 沒有 Python manifest。可用 `restore --legacy-backup` 還原；工具會驗證兩份 `dat0` 的附加關係、索引結構與未修改的 `.index2`，確認同一組資料包後才還原。

## 高畫質字庫與 FontChanger

目前工作樹中的 `resource/font` 是高畫質版，共 45 個 FDT 和 6 個 TEX。從檔頭可確認遊戲內的 `font1–3.tex` 為 4096×4096，大廳的 `font_lobby1–3.tex` 為 2048×2048。兩組都是單 mip，格式碼為 `0x1450`。用 Python 單獨產包後，51 個解壓資源與 2025-12-19 歷史補丁逐位元組相符。

FontChanger 的官方流程是用 **File → Open** 載入 preset，調整字型元素與字元範圍，再匯出 TexTools ModPack。現有 Python 封裝使用已解出的 `.fdt`／`.tex`，因此可沿用同一個 `--font-dir` 驗證新成品。上游公開使用說明以桌面操作為主，尚未確認可直接呼叫的無人操作匯出介面。[FontChanger 使用說明](https://github.com/Soreepeong/FFXIV-FontChanger#usage) · [上游 preset 範例](https://github.com/Soreepeong/FFXIV-FontChanger/tree/main/Presets)


普通畫質版已從目前工作樹移除。Git 舊提交有尺寸不同的歷史成品可作格式對照，但 teemo 團隊原本的來源字型與生成設定仍未知。
