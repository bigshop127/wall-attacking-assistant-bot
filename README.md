# 攻城牆輔助器 · 使用說明 / Wall-Attacking Assistant Bot · User Guide

> 中文說明在前，English below. 開發紀錄（架構、怎麼量的、驗證）在 [DEVELOPMENT.md](DEVELOPMENT.md)。

### ⬇️ 下載 / Download

兩個版本功能一樣，只差介面語言（程式裡也可以切換）。 / Both versions are identical apart from the default interface language (you can switch inside the app too).

| 檔案 / File | 說明 / Notes |
|---|---|
| [**WallAttackingAssistant_Chinese.zip**](https://github.com/bigshop127/wall-attacking-assistant-bot/releases/latest/download/WallAttackingAssistant_Chinese.zip) | 中文介面，免安裝 Python |
| [**WallAttackingAssistant_English.zip**](https://github.com/bigshop127/wall-attacking-assistant-bot/releases/latest/download/WallAttackingAssistant_English.zip) | English interface, no Python needed |

> ⚠️ **目前只在 BlueStacks 5（1280×720）上測試過。 / Only tested on BlueStacks 5 at 1280×720 so far.**

---

## 中文

### 這是什麼
**Infinity Kingdom** 攻城戰用的小工具：自動反覆派隊伍去打城堡的**城牆**（第一階段）。

- 自動找到**你的主城**，再找出城堡外圈 12 格裡**離主城最近的那一格**（被擋住就換下一近的），之後一直打這一格
- 畫面被移走也沒關係：每次出兵前都看上方座標，不對就用遊戲的「座標跳轉」跳回去
- 只派你勾選的隊伍，而且**輪流派**（1→2→3→4→1…，損兵平均分攤）；隊伍**駐防中／待命中**就派，**行軍中**就跳過、輪到下一隊
- 每一下都先看畫面確認：一定要是城堡面板（有「城牆耐久度／Wall Durability」）才會按 Attack，**不會誤打別人的主城**
- **城牆耐久度變 0（第二階段，城裡冒出旗子和數字）就停手**，等下一輪；保護期也一樣等，有人宣戰、新的一輪開始就自動繼續
- **背景操控**：透過模擬器的 ADB 操作，不搶你的滑鼠；模擬器被蓋住、縮到最小都照跑
- 看不懂的畫面就停下來、存一張截圖到 `debug` 資料夾，不亂點

不會做的事：不幫你宣戰、不補兵（遊戲內建一鍵補兵）、不打第二階段、不會自己傳送到別座城。

### 需要什麼
- Windows 10／11
- **BlueStacks 5**，解析度 **1280×720**（設定 → 顯示）
- 遊戲語言：**繁體中文或英文**

### 第一次：在 BlueStacks 打開 ADB（只要做一次）
1. 打開 BlueStacks，點右側工具列的**齒輪「設定」**。
2. 左邊選 **「進階」**，打開 **「Android 偵錯橋（ADB）」**。下面會顯示位址，例如 `127.0.0.1:5555`。
3. 按 **「儲存變更」**，照提示重新啟動 BlueStacks。
4. 多開時每個實例有自己的位址（`5555`、`5565`…），**要玩的那個**要打開。

不用另外安裝 adb：輔助器會自動使用 BlueStacks 附的 `HD-Adb.exe`。

### 安裝與啟動
- **免安裝版（建議）**：下載 zip、整個解壓縮到一個資料夾，雙擊 `攻城牆輔助器.exe`。
  Windows 跳出「Windows 已保護您的電腦」時，按「其他資訊」→「仍要執行」（程式沒有數位簽章才會這樣）。
  **exe 要跟 `templates` 資料夾放在一起**，設定與記錄也存在這個資料夾。
- **Python 版**：裝 Python 3.10 以上，在資料夾裡執行 `pip install -r requirements.txt`，再執行 `python app.py`。

### 怎麼用
1. 在 BlueStacks 打開遊戲，停在**世界地圖**（城外）。不用先把畫面移到城堡。
2. 打開輔助器，按 **「測試連線」**，應該會顯示「連上 127.0.0.1:5555（1280×720）」和目前鏡頭座標。
3. **勾選要派的隊伍**（第 1～4 隊）。
4. 按 **「▶ 開始」**。第一次它會：按左下主城鈕找主城座標 → 從主城往外一格一格看，找到最近的城牆格（這段約 10～60 秒）→ 開始打。
5. 隨時要停：在任何程式裡按 **F8**，或按「■ 停止」。

### 設定說明
| 項目 | 說明 |
|---|---|
| ADB 位址 | 預設 `127.0.0.1:5555`（BlueStacks「1」）。連不上會自動找開著 ADB 的那一台 |
| 要派哪幾隊 | 只派勾選的，照編號輪流派。進攻視窗預選的不是輪到的那隊，它會自己點那隊的卡片 |
| 每次開始都自動找… | 勾著：每次開始都重新找主城、確認目標格（主城搬家也找得到）。不勾：直接打下面填的目標格 |
| 目標格座標 | 自動找到會填在這裡；也可以自己填（例如 `864,119`） |
| 等下一輪時每幾秒看一次 | 第二階段／保護期時，每隔幾秒點一次目標格看新的一輪開始了沒（預設 20 秒） |
| 打完幾輪就停 | 0＝一直打下去 |

### 它怎麼判斷
| 看到 | 做什麼 |
|---|---|
| 城堡面板：紅色 **Attack／攻擊**、城牆耐久度大於 0 | 按 Attack → 進攻視窗選隊伍 → 按 Attack／進攻 |
| 城牆耐久度 **0**（連續看到兩次） | 第一階段結束，等下一輪 |
| 黃色 **Declare war／宣戰**（保護期） | 等，有人宣戰後自動繼續 |
| 勾選的隊伍都在行軍 | 等隊伍回來 |
| 別人或自己的主城面板、空地 | 只點面板外面關掉，不按任何按鈕 |
| 看不懂的畫面 | 停下來，截圖存到 `debug\`，跳視窗告訴你 |

### 常見問題
- **「連不到模擬器」**：BlueStacks 沒開、或 ADB 沒打開（見上面「第一次」）。多開時確認位址對不對。
- **「讀不到上方座標」**：遊戲要停在世界地圖上（不是城內、不是開著其他視窗）。
- **一直「點目標格打不開城堡面板」**：可能目標格被別的東西擋住。清掉「目標格座標」、勾「自動找」再開始。
- **解析度**：請用 1280×720。其他 16:9 解析度會自動縮放，但沒有測試過。
- **其他模擬器**：理論上只要有 ADB 就能用，但沒有測試過。

### 免責聲明
這是個人寫的非官方小工具，跟遊戲公司無關。使用自動化工具可能違反遊戲服務條款，請自行評估風險。

---

## English

### What it does
A helper for **Infinity Kingdom** sieges: it keeps sending your teams to attack a castle's **wall** (stage 1).

- Finds **your city**, then the outer wall tile (of the castle's 12 outer tiles) **nearest to your city** – if that one is blocked it uses the next nearest – and keeps attacking it
- If the camera moves, it notices from the map coordinates and jumps back with the game's coordinate search
- Sends only the teams you tick, **in rotation** (1→2→3→4→1…, so troop losses are shared); **Garrisoning/Standby** teams are sent, a **Marching** team is skipped until it's back
- It checks the screen before every tap: it only presses Attack on a castle panel (one showing **Wall Durability**), so it **never attacks another player's city**
- **When Wall Durability reaches 0 (stage 2: flags with numbers appear inside the castle) it stops attacking** and waits for the next round; same during the protection barrier. When someone declares war and a new round starts, it carries on
- **Runs in the background** through the emulator's ADB – your mouse stays free and the emulator can be covered or minimised
- On a screen it doesn't recognise it stops and saves a screenshot in the `debug` folder instead of tapping around

It does not: declare war, refill troops (use the game's Refill), attack stage 2, or teleport to another castle.

### Requirements
- Windows 10/11
- **BlueStacks 5** at **1280×720** (Settings → Display)
- Game language: **English or Traditional Chinese**

### First time: turn on ADB in BlueStacks (once)
1. Open BlueStacks and click the **gear (Settings)** on the right toolbar.
2. Choose **Advanced** and turn on **Android Debug Bridge (ADB)**. It shows an address such as `127.0.0.1:5555`.
3. Click **Save changes** and restart BlueStacks when asked.
4. With several instances, each has its own address (`5555`, `5565`, …); turn it on in the one you play.

No separate adb install is needed: the app uses BlueStacks' own `HD-Adb.exe`.

### Install and start
- **No-install version (recommended)**: download the zip, extract it to a folder and double-click `WallAttackingAssistant.exe`.
  If Windows shows "Windows protected your PC", click "More info" → "Run anyway" (the app isn't code-signed).
  **Keep the exe together with the `templates` folder**; settings and logs are saved in that folder too.
- **Python version**: install Python 3.10+, run `pip install -r requirements.txt` in the folder, then `python app.py`.

### How to use
1. Open the game in BlueStacks and stay on the **world map** (outside your city). You don't need to move the camera to the castle.
2. Open the app and click **Test connection**. It should say "Connected to 127.0.0.1:5555 (1280x720)" and the camera position.
3. **Tick the teams** to use (Team 1–4).
4. Click **▶ Start**. The first time it taps the city button to read your city's position, then checks tiles outward from your city until it finds the nearest wall tile (10–60 seconds), then starts attacking.
5. To stop at any time press **F8** in any program, or click **■ Stop**.

### Settings
| Setting | Meaning |
|---|---|
| ADB address | Default `127.0.0.1:5555` (BlueStacks instance "1"). If it can't connect it looks for any emulator with ADB on |
| Teams to use | Only ticked teams are sent, taking turns by number. If the attack window pre-selects a different team, it taps the card of the team whose turn it is |
| Find the wall tile nearest… | Ticked: every start re-reads your city and re-checks the target (works after you relocate). Unticked: attacks the tile typed below |
| Target tile X,Y | Filled in automatically; you can also type one (e.g. `864,119`) |
| While waiting, check every (seconds) | During stage 2 / protection it taps the target every N seconds to see if a new round has started (default 20) |
| Stop after N rounds | 0 = keep going |

### How it decides
| It sees | It does |
|---|---|
| Castle panel with a red **Attack** and Wall Durability above 0 | Attack → pick the team in the attack window → Attack |
| Wall Durability **0** (seen twice in a row) | Stage 1 is over, wait for the next round |
| Yellow **Declare war** (protection barrier) | Wait; carry on after someone declares war |
| All ticked teams marching | Wait for one to come back |
| Another player's city, your own city, empty land | Close it by tapping outside; never presses its buttons |
| Anything it doesn't recognise | Stops, saves a screenshot in `debug\` and tells you |

### FAQ
- **"Can't reach the emulator"**: BlueStacks isn't running or ADB is off (see "First time"). With several instances, check the address.
- **"Can't read the map coordinates"**: leave the game on the world map (not inside your city, no other window open).
- **"Tapping the target tile keeps failing…"**: the tile may be covered by something. Clear "Target tile", tick automatic finding and start again.
- **Resolution**: use 1280×720. Other 16:9 resolutions are scaled automatically but untested.
- **Other emulators**: anything with ADB should work in theory, but only BlueStacks 5 has been tested.

### Disclaimer
This is an unofficial personal tool, not affiliated with the game's publisher. Automation tools may break the game's terms of service; use at your own risk.
