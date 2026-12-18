# 攻城牆輔助器 · 使用說明 / Wall-Attacking Assistant Bot · User Guide

> 中文說明在前，English below. 開發紀錄（架構、怎麼量的、驗證）在 [DEVELOPMENT.md](DEVELOPMENT.md)。

### ⬇️ 下載 / Download

兩個版本功能一樣，只差介面語言（程式裡也可以切換）。 / Both versions are identical apart from the default interface language (you can switch inside the app too).

| 檔案 / File | 說明 / Notes |
|---|---|
| [**WallAttackingAssistant_Chinese.zip**](https://github.com/bigshop127/wall-attacking-assistant-bot/releases/latest/download/WallAttackingAssistant_Chinese.zip) | 中文介面，免安裝 Python |
| [**WallAttackingAssistant_English.zip**](https://github.com/bigshop127/wall-attacking-assistant-bot/releases/latest/download/WallAttackingAssistant_English.zip) | English interface, no Python needed |

> ⚠️ **在 BlueStacks 5（1280×720、1600×900）上測試過；雷電模擬器（LDPlayer 14）測過連線、截圖與觸控格式。 / Tested on BlueStacks 5 at 1280×720 and 1600×900; LDPlayer 14 tested for connection, screenshots and the touch format.**

---

## 中文

### 這是什麼
**Infinity Kingdom** 攻城戰用的小工具：自動反覆派隊伍去打城堡的**城牆**（第一階段）。

- 自動找到**你的主城**，再用內建的極北之地地圖算出**離主城最近的城堡**、打它外圈 12 格裡**離主城最近的那一格**（被擋住就換下一近的）
- **🗺 地圖選目標（v1.2.0）**：也可以打開極北之地全圖，**自己點要打哪一座城市或哪一個關口**（城市 80、關口 76，兩個圖層、兩個分頁，可搜尋）
- **自己聯盟的城會跳過**（面板上是「駐守／捐獻」），不會傻等
- 畫面被移走也沒關係：每次出兵前都看上方座標，不對就用遊戲的「座標跳轉」跳回去
- 只派你勾選的隊伍，而且**輪流派**（1→2→3→4→1…，損兵平均分攤）；隊伍**駐防中／待命中**就派，**行軍中**就跳過、輪到下一隊
- 每一下都先看畫面確認：一定要是城堡面板（有「城牆耐久度／Wall Durability」）才會按 Attack，**不會誤打別人的主城**
- **城牆耐久度變 0（第二階段，城裡冒出旗子和數字）就停手**，等下一輪；保護期也一樣等，有人宣戰、新的一輪開始就自動繼續
- **背景操控**：透過模擬器的 ADB 操作，不搶你的滑鼠；模擬器被蓋住、縮到最小都照跑
- 看不懂的畫面就停下來、存一張截圖到 `debug` 資料夾，不亂點

不會做的事：不幫你宣戰、不補兵（遊戲內建一鍵補兵）、不打第二階段、不會自己傳送到別座城。

### 需要什麼
- Windows 10／11
- **BlueStacks 5** 或**雷電模擬器**（LDPlayer 9／14），解析度 **1280×720**（1600×900 也測過）
- 遊戲語言：**繁體中文或英文**
- 地圖選目標目前只有**極北之地（Frozen Realm）**這張地圖

### 第一次：在 BlueStacks 打開 ADB（只要做一次）
1. 打開 BlueStacks，點右側工具列的**齒輪「設定」**。
2. 左邊選 **「進階」**，打開 **「Android 偵錯橋（ADB）」**。下面會顯示位址，例如 `127.0.0.1:5555`。
3. 按 **「儲存變更」**，照提示重新啟動 BlueStacks。
4. 多開時每個實例有自己的位址（`5555`、`5565`…），**要玩的那個**要打開。

不用另外安裝 adb：輔助器會自動使用 BlueStacks 附的 `HD-Adb.exe`。
也可以讓輔助器幫你開：在面板「選模擬器」選那一台，按 **「開啟 ADB」**（會先關掉再重開模擬器，**模擬器裡正在玩的東西會被關掉**；改設定前自動備份）。

### 用雷電模擬器（LDPlayer 9／14）
雷電也可以用，ADB 的開法跟 BlueStacks 不一樣，二選一：
- **按面板的「開啟 ADB」**（先在「選模擬器」選雷電那台）：輔助器會關掉那台雷電 → 把 `vms\config\leidian<編號>.config` 裡的 `basicSettings.adbDebug` 改成 `1`（改之前自動備份成 `.bak-時間`）→ 重新開啟。**那台雷電裡正在玩的東西會被關掉**，其他雷電多開不受影響。
- **自己開**：雷電右邊工具列 **⚙ 設定 → 其他設定 → ADB 調試**，選 **「開啟本地連接」** → 儲存 → 重開雷電。

位址：第 1 台是 **`127.0.0.2:5555`**（多開的第 2 台 `127.0.0.2:5557`、第 3 台 `5559`…）。故意用 `127.0.0.2`，是為了跟 BlueStacks「1」的 `127.0.0.1:5555` 錯開——兩個模擬器同時開也不會連錯台；只開雷電時，預設的 `127.0.0.1:5555` 也連得到它。解析度用 16:9（1280×720 或 1600×900）。沒裝 Platform-Tools／BlueStacks 也不用另外裝 adb，會用雷電附的 `adb.exe`。
> 雷電 14 上已實測：打開 ADB、連線、截圖、觸控格式。雷電打開「本地連接」後 ADB 埠會開在整台電腦上，在公共 Wi-Fi 等不信任的網路上，用完可以把 ADB 調試關掉。

### 沒有 ADB 的模擬器：圈選畫面模式（v1.10.0）
用 MuMu、夜神、Google Play Games、手機投屏（scrcpy）等**沒有 ADB 的**畫面時，面板「模擬器」框上方切到 **「圈選畫面（其他模擬器）」**：
1. 第一次切換會請你**重開輔助器一次**（為了讓螢幕縮放對位準確）。
2. 按 **「圈選遊戲畫面」**，整個桌面會變暗，拖曳框出**遊戲畫面本身**（不含模擬器工具列、邊框，最好是 16:9 橫版、1280×720 以上），確認預覽、按「確定」。
3. 按「測試畫面」確認看得到，再照平常按「開始」。
注意：這個模式是**用真滑鼠點**的——遊戲視窗不能被別的視窗蓋住、不能縮到最小，執行時你的滑鼠會被占用（**F8 緊急停止**）。輔助器認得到那個視窗的話會鎖定它，之後把視窗搬到別處也會跟著走；改視窗大小要重新圈選。
**錄製／重播腳本在圈選模式用不了**（那靠 ADB 低階觸控），只能用自動攻城牆。

### 安裝與啟動
- **免安裝版（建議）**：下載 zip、整個解壓縮到一個資料夾，雙擊 `攻城牆輔助器.exe`。
  Windows 跳出「Windows 已保護您的電腦」時，按「其他資訊」→「仍要執行」（程式沒有數位簽章才會這樣）。
  **exe 要跟 `templates`、`data` 兩個資料夾放在一起**，設定與記錄也存在這個資料夾。
- **Python 版**：裝 Python 3.10 以上，在資料夾裡執行 `pip install -r requirements.txt`，再執行 `python app.py`。

### 怎麼用
1. 在 BlueStacks 打開遊戲，停在**世界地圖**（城外）。不用先把畫面移到城堡。
2. 打開輔助器，按 **「測試連線」**，應該會顯示「連上 127.0.0.1:5555（1280×720）」和目前鏡頭座標。
3. **勾選要派的隊伍**（第 1～4 隊）。
4. **選目標**（可以不選）：
   - 不選＝**自動**：打離主城最近的城堡（自己聯盟的城會跳過，最多試最近的 3 座）。
   - 按 **「🗺 選擇目標…」** 打開地圖：城市是圓點、關口是菱形，顏色看等級（綠 15、藍 16、紫 17、紅 18），★ 是你的主城。
     上面可以分別關掉「城市」「關口」圖層；右邊「城市」「關口」兩個分頁可以搜尋（中文、英文名或座標）、看離主城幾格。
     點一下選取（橘色圈）→ 按「確定」。要改回自動就按「清除」。
   - **城堡示意圖**（v1.3.0；v1.7.0 起預設收起，按「▶ 城堡示意圖」展開）：中間 4×4 是城堡（外圈 12 格城牆、中間 4 格守軍），外面一圈是 12 個 2×2 領地。
     點你主城所在的領地＝自動改打離它最近的城牆格；也可以直接點城牆格指定。點過之後按開始就直接打，不會再回主城定位。
5. 按 **「▶ 開始」**。它會：按左下主城鈕找主城座標 → 一格一格試目標的城牆格，近的先試（通常 10～30 秒）→ 開始打。
6. 隨時要停：在任何程式裡按 **F8**，或按「■ 停止」。

### 錄製／重播腳本（v1.6.0，v1.7.0 改良）
不想讓它自己找目標，也可以把你自己的操作錄下來反覆重播：
1. 按 **「● 開始錄製」**，到模擬器裡照平常打一輪（點城堡／關口 → 攻擊 → 進攻…），再按 **「■ 停止錄製」**。
2. 按 **「▶ 重播腳本」**。可以選照錄的節奏（幾倍速）或固定間隔、每輪播完等幾秒、播幾輪／幾分鐘。
- 重播**只點你錄的位置**，不會自己去點別的地方。錄的時候是在面板／進攻視窗上點的那幾下，重播會等畫面出現才點，等不到就跳過那一下。
- 面板上只點紅色「攻擊」：宣戰、取消宣戰、駐守、別人主城的攻擊都不點；有「加速」的小視窗或戰鬥信件開著時，會點到它的那幾下跳過（開太久就暫停）。
- 每次要按攻擊前會讀耐久度，到上面設定的 **「耐久度剩多少就停手」**（或 0）就自動暫停。
- v1.6.0 錄的舊腳本沒有記畫面，建議重錄一份。
- BlueStacks 和雷電的觸控格式不一樣，兩邊錄的腳本都認得（v1.9.0）；在 BlueStacks 錄的腳本拿到雷電播（或反過來）會自動換算座標，但兩邊解析度要一樣是 16:9、遊戲畫面要一樣才點得準。

### 設定說明
| 項目 | 說明 |
|---|---|
| ADB 位址 | 預設 `127.0.0.1:5555`（BlueStacks「1」）；雷電是 `127.0.0.2:5555`。也可以從「選模擬器」選。連不上會自動找開著 ADB 的那一台 |
| 要派哪幾隊 | 只派勾選的，照編號輪流派。進攻視窗預選的不是輪到的那隊，它會自己點那隊的卡片 |
| 要打／選擇目標 | 地圖上選的城市或關口；沒選＝自動找離主城最近的城堡 |
| 每次開始都重新找主城… | 勾著：每次開始都重新找主城、確認目標格（主城搬家也找得到）。不勾而且沒選目標：直接打下面填的目標格 |
| 目標格座標 | 自動找到會填在這裡；也可以自己填（例如 `864,119`） |
| 等下一輪時每幾秒看一次 | 第二階段／保護期時，每隔幾秒點一次目標格看新的一輪開始了沒（預設 20 秒） |
| 打完幾輪就停 | 0＝一直打下去 |
| 耐久度剩多少就停手 | 例如「2億」「5000萬」：城牆／關口耐久度降到這個數字（含）以下就停手；0＝打到破為止 |

### 它怎麼判斷
| 看到 | 做什麼 |
|---|---|
| 城堡面板：紅色 **Attack／攻擊**、城牆耐久度大於 0 | 按 Attack → 進攻視窗選隊伍 → 按 Attack／進攻 |
| 城牆耐久度 **0**（連續看到兩次） | 第一階段結束，等下一輪 |
| 黃色 **Declare war／宣戰**（保護期） | 等，有人宣戰後自動繼續 |
| **駐守＋捐獻**兩顆黃鈕（自己聯盟的城） | 自動模式：換下一座城；選了這座城：停下來告訴你 |
| 關口面板（「耐久度」＋守軍數量）有紅色攻擊 | 跟城牆一樣打；耐久度 0（連兩次）＝**關口已破**，停止 |
| 關口面板沒有攻擊按鈕（「只有指定陣營的聯盟可攻打」） | 停下來、存截圖 |
| 目標格點不到（面板開不了、進攻視窗出不來） | 換這座城離主城次近的城牆格繼續打（等下一輪的空檔會把外圈 12 格都點一遍記起來） |
| 勾選的隊伍都在行軍 | 等隊伍回來 |
| 別人或自己的主城面板、空地 | 只點面板外面關掉，不按任何按鈕 |
| 看不懂的畫面 | 停下來，截圖存到 `debug\`，跳視窗告訴你 |

### 更新
按面板上的 **「檢查更新」**：有新版會列出更新內容，按「是」就自動下載、安裝並重新開啟。你的設定（`config.json`）、錄好的腳本（`macros\`）和紀錄都會保留；新版開好後，舊版（被換掉的舊檔、新版已經不用的檔）會自動刪除；萬一更新沒做完，舊檔會留在 `backup\update_…\` 裡不刪。輔助器執行中不能更新，要先停止。
- 用 `git clone` 下載的：用 git 更新到 GitHub 最新版（本機改過程式檔就不會自動更新，會告訴你原因）
- 用 **Download ZIP** 下載的：GitHub 上版本號比較新時，下載最新的原始碼蓋過去
- **免安裝版（exe）**：有新的 Release 時，下載同語言的 zip 換上新版（v1.8.0 以後的 exe 才有這個按鈕；更早的 exe 要先手動下載一次）
- 需要網路連到 GitHub。

### 常見問題
- **「連不到模擬器」**：模擬器沒開、或 ADB 沒打開（見上面「第一次」）。多開時確認位址對不對。
- **「讀不到上方座標」**：遊戲要停在世界地圖上（不是城內、不是開著其他視窗）。
- **一直「點目標格打不開城堡面板」**：可能目標格被別的東西擋住。清掉「目標格座標」、勾「自動找」再開始。
- **解析度**：1280×720 和 1600×900 測過。其他 16:9 解析度會自動縮放，但沒有測試過。
- **地圖上的區域名稱是中文**：底圖是中文版遊戲的區域地圖截圖，英文介面的名稱看右邊清單。
- **關口**：關口能打的時候攻擊按鈕長怎樣還沒實際看過；認得出紅色攻擊才會按，認不出就停下來存截圖。
- **其他模擬器**：雷電可以（見上面）；MuMu、夜神等理論上只要有 ADB 就能用，但沒有測試過。

### 免責聲明
這是個人寫的非官方小工具，跟遊戲公司無關。使用自動化工具可能違反遊戲服務條款，請自行評估風險。

---

## English

### What it does
A helper for **Infinity Kingdom** sieges: it keeps sending your teams to attack a castle's **wall** (stage 1).

- Finds **your city**, uses the built-in Frozen Realm map to work out the **castle nearest to you**, and attacks the outer wall tile (of its 12 outer tiles) **nearest to your city** – if that one is blocked it uses the next nearest
- **🗺 Choose the target on a map (v1.2.0)**: or open the whole Frozen Realm map and **pick the city or checkpoint yourself** (80 cities, 76 checkpoints, separate layers and tabs, searchable)
- **Your own alliance's castles are skipped** (their panel shows Garrison/Donate), so it doesn't wait there forever
- If the camera moves, it notices from the map coordinates and jumps back with the game's coordinate search
- Sends only the teams you tick, **in rotation** (1→2→3→4→1…, so troop losses are shared); **Garrisoning/Standby** teams are sent, a **Marching** team is skipped until it's back
- It checks the screen before every tap: it only presses Attack on a castle panel (one showing **Wall Durability**), so it **never attacks another player's city**
- **When Wall Durability reaches 0 (stage 2: flags with numbers appear inside the castle) it stops attacking** and waits for the next round; same during the protection barrier. When someone declares war and a new round starts, it carries on
- **Runs in the background** through the emulator's ADB – your mouse stays free and the emulator can be covered or minimised
- On a screen it doesn't recognise it stops and saves a screenshot in the `debug` folder instead of tapping around

It does not: declare war, refill troops (use the game's Refill), attack stage 2, or teleport to another castle.

### Requirements
- Windows 10/11
- **BlueStacks 5** or **LDPlayer** (9 / 14) at **1280×720** (1600×900 tested too)
- Game language: **English or Traditional Chinese**
- Map targeting currently covers the **Frozen Realm** map only

### First time: turn on ADB in BlueStacks (once)
1. Open BlueStacks and click the **gear (Settings)** on the right toolbar.
2. Choose **Advanced** and turn on **Android Debug Bridge (ADB)**. It shows an address such as `127.0.0.1:5555`.
3. Click **Save changes** and restart BlueStacks when asked.
4. With several instances, each has its own address (`5555`, `5565`, …); turn it on in the one you play.

No separate adb install is needed: the app uses BlueStacks' own `HD-Adb.exe`.
Or let the app do it: pick the instance in “Pick emulator” and press **“Turn on ADB”** (it closes and restarts the emulator – **whatever is running in it will be closed**; settings are backed up first).

### Using LDPlayer (LDPlayer 9 / 14)
LDPlayer works too. Its ADB switch is different from BlueStacks'; pick one:
- **Press “Turn on ADB” on the panel** (pick the LDPlayer instance in “Pick emulator” first): the app closes that LDPlayer instance → sets `basicSettings.adbDebug` to `1` in `vms\config\leidian<number>.config` (backed up first as `.bak-<time>`) → starts it again. **Whatever is running in that instance will be closed**; other LDPlayer instances are not touched.
- **Do it yourself**: LDPlayer right toolbar **⚙ Settings → Other settings → ADB debugging**, choose **“Open local connection”** → save → restart LDPlayer.

Address: the first instance is **`127.0.0.2:5555`** (second `127.0.0.2:5557`, third `5559`, …). `127.0.0.2` is used on purpose so it never collides with BlueStacks “1” at `127.0.0.1:5555` – both emulators can run at the same time; with only LDPlayer running, the default `127.0.0.1:5555` reaches it too. Use a 16:9 resolution (1280×720 or 1600×900). No separate adb install needed: without Platform-Tools/BlueStacks it uses LDPlayer's own `adb.exe`.
> Tested on LDPlayer 14: turning ADB on, connecting, screenshots and the touch format. With “local connection” on, LDPlayer opens its ADB port on the whole PC; on untrusted networks (public Wi-Fi) you can turn ADB debugging off when you're done.

### Emulators without ADB: select-screen-area mode (v1.10.0)
For MuMu, Nox, Google Play Games, phone mirroring (scrcpy) and anything else **without ADB**, switch the “Emulator” box at the top to **“Select screen area (other emulators)”**:
1. The first time you switch, the app asks you to **restart it once** (so display scaling lines up exactly).
2. Press **“Select game area”**: the desktop dims; drag a box around **the game picture itself** (no emulator toolbar or border; ideally 16:9 landscape, 1280×720 or larger), check the preview and press OK.
3. Press “Test capture” to check it sees the game, then press Start as usual.
Note: this mode **clicks with the real mouse** – the game window must not be covered or minimised, and your mouse is busy while it runs (**F8 stops it**). If the app can identify the window it locks onto it and follows it when you move it; if you resize it, select the area again.
**Record/play scripts are not available in this mode** (they need ADB low-level touch); only the automatic wall attack works.

### Install and start
- **No-install version (recommended)**: download the zip, extract it to a folder and double-click `WallAttackingAssistant.exe`.
  If Windows shows "Windows protected your PC", click "More info" → "Run anyway" (the app isn't code-signed).
  **Keep the exe together with the `templates` and `data` folders**; settings and logs are saved in that folder too.
- **Python version**: install Python 3.10+, run `pip install -r requirements.txt` in the folder, then `python app.py`.

### How to use
1. Open the game in BlueStacks and stay on the **world map** (outside your city). You don't need to move the camera to the castle.
2. Open the app and click **Test connection**. It should say "Connected to 127.0.0.1:5555 (1280x720)" and the camera position.
3. **Tick the teams** to use (Team 1–4).
4. **Choose a target** (optional):
   - Nothing chosen = **automatic**: the castle nearest your city (your alliance's castles are skipped; up to the 3 nearest are tried).
   - Click **🗺 Choose target…** to open the map: cities are dots, checkpoints are diamonds, colour = level (green 15, blue 16, purple 17, red 18), ★ = your city.
     Turn the "cities" and "checkpoints" layers on/off at the top; the "Cities" and "Checkpoints" tabs on the right are searchable (English/Chinese name or coordinates) and show the distance from your city.
     Click one (orange ring) → **OK**. **Clear** switches back to automatic.
   - **Castle layout** (v1.3.0; collapsed since v1.7.0, click "▶ Castle layout" to show it): the 4x4 in the middle is the castle (12 wall tiles, 4 garrison tiles); around it are 12 2x2 territory slots.
     Click the slot your city is in to attack the nearest wall tile, or click a wall tile directly. After that, Start attacks straight away without re-locating your city.
5. Click **▶ Start**. It taps the city button to read your city's position, tries the target's wall tiles nearest-first (usually 10–30 seconds), then starts attacking.
6. To stop at any time press **F8** in any program, or click **■ Stop**.

### Record / replay a script (v1.6.0, improved in v1.7.0)
Instead of letting it find the target, you can record your own taps and replay them:
1. Click **● Record**, do one round in the emulator as usual (tap the castle/checkpoint → Attack → Attack…), then click **■ Stop recording**.
2. Click **▶ Play script**. Choose the recorded timing (with a speed factor) or a fixed interval, a wait after each round, and a number of rounds/minutes.
- Playback **only taps where you tapped**, never anywhere else. Taps you made on a panel or the attack window wait for that screen to appear, and are skipped if it doesn't.
- On the panel only the red Attack is tapped: Declare war, Cancel declaration, Garrison and other players' Attack are never tapped. Taps that would hit a Speed Up popup or a battle report are skipped (playback pauses if it stays open).
- Durability is read before every Attack; playback pauses at **Stop when durability is at or below** (or 0).
- Scripts recorded with v1.6.0 have no screen info; re-record them.
- BlueStacks and LDPlayer use different touch formats; scripts from either are understood (v1.9.0). A script recorded on BlueStacks plays on LDPlayer (and the other way round) with coordinates converted automatically, as long as both are 16:9 and the game screen looks the same.

### Settings
| Setting | Meaning |
|---|---|
| ADB address | Default `127.0.0.1:5555` (BlueStacks instance "1"); LDPlayer is `127.0.0.2:5555`. You can also pick it in “Pick emulator”. If it can't connect it looks for any emulator with ADB on |
| Teams to use | Only ticked teams are sent, taking turns by number. If the attack window pre-selects a different team, it taps the card of the team whose turn it is |
| Attack / Choose target | The city or checkpoint picked on the map; none = the castle nearest your city |
| Re-locate your city… | Ticked: every start re-reads your city and re-checks the target (works after you relocate). Unticked and no target chosen: attacks the tile typed below |
| Target tile X,Y | Filled in automatically; you can also type one (e.g. `864,119`) |
| While waiting, check every (seconds) | During stage 2 / protection it taps the target every N seconds to see if a new round has started (default 20) |
| Stop when durability is at or below | e.g. "200M" or "1.5B": stop once the wall / checkpoint durability drops to this or lower; 0 = until it breaks |

### How it decides
| It sees | It does |
|---|---|
| Castle panel with a red **Attack** and Wall Durability above 0 | Attack → pick the team in the attack window → Attack |
| Wall Durability **0** (seen twice in a row) | Stage 1 is over, wait for the next round |
| Yellow **Declare war** (protection barrier) | Wait; carry on after someone declares war |
| Two yellow buttons **Garrison + Donate** (your alliance's castle) | Automatic: try the next castle. Chosen on the map: stop and tell you |
| Checkpoint panel ("Durability" + garrison) with a red Attack | Attack like a wall; durability 0 (twice) = **checkpoint down**, stop |
| Checkpoint panel without an attack button ("only alliances of the designated faction…") | Stop and save a screenshot |
| The target tile can't be reached (panel or attack window won't open) | Switch to the castle's next-nearest wall tile (while waiting for the next round it records all 12 outer tiles) |
| All ticked teams marching | Wait for one to come back |
| Another player's city, your own city, empty land | Close it by tapping outside; never presses its buttons |
| Anything it doesn't recognise | Stops, saves a screenshot in `debug\` and tells you |

### Updating
Press **“Check for updates”** on the panel. If there is a new version it shows what's new; answer Yes and it downloads, installs and restarts by itself. Your settings (`config.json`), recorded scripts (`macros\`) and logs are kept; Once the new version is running, the old version (replaced files and files the new version no longer uses) is deleted automatically; if an update doesn't finish, the old files stay in `backup\update_…\`. Stop the assistant before updating.
- Downloaded with `git clone`: updates with git to the latest GitHub version (if you changed program files it won't, and tells you why)
- Downloaded with **Download ZIP**: when GitHub has a newer version number, it downloads the latest source over it
- **No-install version (exe)**: when there is a new Release, it downloads the zip in the same language (exe builds from v1.8.0 on have the button; older ones need one manual download)
- Needs an internet connection to GitHub.

### FAQ
- **"Can't reach the emulator"**: the emulator isn't running or ADB is off (see "First time"). With several instances, check the address.
- **"Can't read the map coordinates"**: leave the game on the world map (not inside your city, no other window open).
- **"Tapping the target tile keeps failing…"**: the tile may be covered by something. Clear "Target tile", tick automatic finding and start again.
- **Resolution**: 1280×720 and 1600×900 are tested. Other 16:9 resolutions are scaled automatically but untested.
- **Region names on the map are in Chinese**: the background is a screenshot of the Chinese client's region map; use the list on the right for English names.
- **Checkpoints**: what the attack button looks like once a checkpoint can be attacked hasn't been seen yet, and the English checkpoint label is a guess. It only presses a red attack button it recognises; otherwise it stops with a screenshot.
- **Other emulators**: LDPlayer works (see above); MuMu, Nox and others should work in theory with ADB, but are untested.

### Disclaimer
This is an unofficial personal tool, not affiliated with the game's publisher. Automation tools may break the game's terms of service; use at your own risk.
