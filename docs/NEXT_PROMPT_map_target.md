# 下一段工作提示詞：攻城牆輔助器 v1.2.0「地圖選目標」

> ✅ **已完成（2026-12-02，`4355395`，Release v1.2.0）**。下面保留當時的提示詞做紀錄；實際做法見 DEVELOPMENT.md「找主城與目標（v1.2.0）」。

> 開新對話時把下面整段貼給 Claude。

---

繼續做 `C:\Wall-Attacking-Assistant-Bot`（攻城牆輔助器，公開 repo `bigshop127/wall-attacking-assistant-bot`，main；commit 後直接 push＋發 Release 免問）。先讀 `DEVELOPMENT.md`、`places.py`、`data/frozen_realm.json`、記憶 `wall-attacking-bot-project.md`。

## 使用者要的（12/02 定案）
把極北之地完整地圖加進輔助器：介面上開一個**跟遊戲區域地圖一樣的地圖視窗**，玩家**手動點選現在要攻打哪一個**；**城市和關口要分開**（地圖上兩個圖層可各自開關、右邊清單分「城市 80」「關口 76」兩個分頁，可搜尋）。選好之後輔助器自己找那個地點離主城最近的城牆格去打。

## 已經做好的（commit 在 main）
- `data/frozen_realm.json`：156 個地點（name／name_zh／type city|checkpoint／level／x／y），`map` 區塊＝底圖 `data/frozen_realm_map.jpg`（913×900，遊戲最小縮放截圖）＋`affine`（`[x, y, 1] @ affine` → 底圖像素，對準等級徽章中心，誤差約 3 px）。
- `places.py`：`load_realm()`、`Realm.find(cfg)`／`to_pixel()`、`Place.describe()`／`to_config()`、`wall_candidates(place, home)`（城市＝兩種可能 4×4 位置的外圈格聯集、離主城近的先；關口＝錨點先、再旁邊一圈）。
- `templates/label_gate_zh.png`（「耐久度」）、`label_gate_en.png`（「Durability」）：從城牆標籤裁出來的。zh 版在真的關口面板上 NCC 0.93；**英文關口面板沒看過，en 樣板是推測的**。
- `dev_samples/`（gitignore，本機用）：第 2 台模擬器 1600×900 截圖（關口面板、上方座標已知數值的幾張）、區域地圖原圖、對位檢查圖、第 1 台的城堡面板。

## 還要做的
1. **vision.py**
   - `find_castle_panel` 也認關口：先找城牆標籤，找不到才找 `label_gate_*`（「城牆耐久度」裡也含「耐久度」，所以城牆優先）。`CastlePanel` 加 `kind="wall"|"gate"`（預設 wall，舊測試不用改）。
   - 關口面板版面：「耐久度」標籤左緣 x≈851、y≈145，數值右緣＝標籤左緣＋267（跟城牆一樣用 `read_durability`）；同時有「守軍數量 770/770」「歸屬」。現在沒開打時下面只有一行字「只有指定陣營的聯盟可攻打！」、沒有按鈕。**可攻打時的按鈕位置沒看過**：按鈕搜尋範圍對關口改成標籤下方 +240～+430。
   - **上方座標讀錯（既有 bug）**：模擬器不是 1280×720（第 2 台是 1600×900）時縮小後字變糊，8 被讀成 3（809,85 讀成 809,35；330,72 讀成 380,72）。`DigitReader` 改成可載多個樣板（`8.png`、`8_s1.png`…），從 `dev_samples/emu2_*` 已知數值的截圖切字補樣板；不夠的數字（1、4）到第 2 台跳幾個含 1、4 的座標截圖補。加迴歸測試。
2. **bot.py**：`Settings` 加 `place`（Place 或 None）。`prepare()`：有選地點→`detect_home()`→若目前 target 屬於這個地點且 `verify_target` 通過就沿用，否則依 `wall_candidates(place, home)` 逐格 `probe`（城牆面板或關口面板、紅／黃按鈕都算找到）。沒選地點＝舊行為（離主城最近）。記錄寫地點名稱（中英）。關口打到耐久度 0（連 2 次）就停，訊息改成「關口已破」。
3. **app.py**（tkinter）：
   - 「目標」區塊加「🗺 選擇目標…」按鈕＋目前目標文字（`Place.describe()`，沒選＝「自動：離主城最近的城堡」）＋「清除」。設定存 `config.json` 的 `place`（`to_config()`），啟動時用 `Realm.find` 找回。
   - 地圖視窗（Toplevel）：左邊 Canvas 放底圖（Pillow ImageTk，縮到約 700 高），城市畫圓點、關口畫菱形（顏色依等級 15–18），勾選框「顯示城市」「顯示關口」各自開關；滑過顯示名稱等級座標；點一下選取（橘色大圈）。主城位置（config 的 home）畫星星。右邊 Notebook 兩個分頁「城市」「關口」：Treeview（名稱、等級、座標、離主城距離），搜尋框（中英名都能搜），點清單會在地圖上標出來。下方「確定」「取消」。中英介面都走 `tr()`。
4. **測試**：places（Svol 的候選格包含 864,118～864,121 之類、Draupnir 找到 967,137 等；關口錨點第一個）、vision 關口面板（用 `dev_samples` 那張做 fixture，**聊天框和玩家名字要塗黑**，存成 webp）、bot 選了地點時只試該地點的格子、不碰別人主城；上方座標 1600×900 讀數。
5. **打包**：`tools/build_exe.ps1` 的 `Copy-Item` 要加 `data`；`requirements.txt` 不用改（Pillow 已有 ImageTk）。版本 `VERSION = "1.2.0"`，README 中英說明加「地圖選目標」，`DEVELOPMENT.md` 補關口面板與 1600×900 讀數。打包、發 Release v1.2.0（中／英 zip）。
6. **實機驗證只用第 2 台模擬器**（BlueStacks「2」，`127.0.0.1:5565`，另一個帳號，使用者授權自由操控）：只跑 `prepare()`（找主城＋找目標格，**不要出兵**），例如選羅尼 335,73（第 2 台主城在 380,72 附近）。**第 1 台（5555）是使用者正在用的、可能在跑輔助器，不要碰**。開地圖視窗前先看使用者有沒有在玩遊戲（League of Legends.exe／witcher3），有就延後並說明。
7. 做完更新記憶 `wall-attacking-bot-project.md` 和 Obsidian 該專案「目前進度」頁（若有）。

## 已知的坑
- 遊戲有時按下就反應、放開時點到下一個畫面（返回後跳 Lord Info 等）；第 2 台底部的綠色「任務完成」條會被點到而領獎。
- 區域地圖點空地會出「區域／Area」面板＋空地座標，不是城市座標。
- 第 2 台上方座標列樣式是「X :809」（字較擠），縮放後辨識才會錯。
- 關口面板寫「只有指定陣營的聯盟可攻打」：關口能不能打、按鈕長怎樣要等實際開打時再確認，先做成「認得出才按，認不出就停下來存截圖」。
