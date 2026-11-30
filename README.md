# FFXIV Translation Patch Tool
FFXIV 文本與字體替換工具。可使用隨附的繁體中文資料，也可指定自備的 CSV。更多資訊可參考[Wiki頁面](https://github.com/GpointChen/FFXIVChnTextPatch-GP/wiki)。

English description can be found in [Wiki pages](https://github.com/GpointChen/FFXIVChnTextPatch-GP/wiki).

## 開始使用

1. 安裝 Python 3.11 或更新版本，並保留 Windows 安裝程式的 Tcl/Tk 選項。
2. 雙擊 [FFXIVPatchTool.pyw](FFXIVPatchTool.pyw)。
3. 選擇遊戲安裝目錄、備份位置、語言槽和 CSV。可選用隨附的 `resource/rawexd` 或其他相容的 CSV 目錄。
4. 關閉遊戲和啟動器，再按「備份並套用」。需要復原時選擇同一個備份目錄，按「還原原檔」。

文字匯出、簡繁轉換、審校、驗證與命令列操作見 [Python 使用說明](docs/PYTHON.md)。

## 更新註記
詳參本專案的[Wiki](https://github.com/GpointChen/FFXIVChnTextPatch-GP/wiki/1.-%E9%A6%96%E9%A0%81)。

原版實作與歷史使用說明保存在 [Java 分支](https://github.com/GpointChen/FFXIVChnTextPatch-GP/tree/java)。


## 原項目說明

项目说明：

	此工具作用于：
	对国际服客户端(SE版)进行中文资源注入

	此程序
	默认只对国际服客户端打中文字库补丁
	不包含任何中文内容

	此项目于 2019-09-01 完全开源

使用方法：

	1.下载编译项目，或者直接下载release发布包
	2.解压运行项目
	3.选择FFXIV游戏根目录
	4.点击汉化按钮 等待
	5.Enjoy

	如果需要中文内容替换
	请自行将中文客户端的
	>最终幻想XIV/game/sqpack/ffxiv
	文件夹下的三个文件
	0a0000.win32.dat0
	0a0000.win32.index
	0a0000.win32.index2
	复制到汉化工具的
	>resource/text
	文件夹下重新运行程序即会自动读取

	PS:这次的补丁包含了字库内容
	所以不需要重新再打字库补丁
	PS2:每次汉化流程都会备份当前文件
	所以避免在已经汉化的文件上进行二度汉化
	这样会备份已汉化文件导致还原回滚失效
	PS3:因为不确定更新是否会覆盖文件
	所以在每次更新前尽量还原文件以免游戏导致不测

	注意:
	繁體中文/正體中文 版本
	可能因为翻译原因有部分的BUG存在
	请慎用使用

	特别注意：
	本程式采取修改客户端的形式进行中文资源的加载
	使用本程式表示你已经知晓这是违反官方规则的操作
	并且确认自行承担使用程式带来的任何后果

免责声明：

	1.此项目仅供学习技术以及技术交流使用
	2.严禁使用于任何商业用途
	3.请下载后24小时内删除
