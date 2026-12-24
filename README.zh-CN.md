<div align="center">

# Mac Remote Pad

**专为 iPhone + Tailscale 打造的轻量、零依赖 macOS 手机竖屏遥控伴侣——让你在外出时丝滑操控桌面端 AI 应用（Antigravity、Codex / ChatGPT、Chrome）。**

[![Platform](https://img.shields.io/badge/macOS-Apple_Silicon_%7C_Intel-111111?logo=apple&logoColor=white)](#环境要求)
[![Python](https://img.shields.io/badge/Python-3.11%2B_纯标准库-3776AB?logo=python&logoColor=white)](#快速开始)
[![Dependencies](https://img.shields.io/badge/第三方依赖-零依赖-10A37F)](#项目结构)
[![Network](https://img.shields.io/badge/Tailscale-仅内网放行-4A90E2)](#安全机制)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](./LICENSE)

[English](./README.md) | **简体中文**

<br/>

<table>
  <tr>
    <td align="center" width="33%">
      <img src="./docs/images/chat-mode.png" alt="原生 Markdown 对话阅读模式" width="240" /><br/>
      <sub><b>对话模式</b> — SSE 实时推送、工具执行状态与代码块一键复制</sub>
    </td>
    <td align="center" width="33%">
      <img src="./docs/images/screen-mode.png" alt="低流量画面操控模式" width="240" /><br/>
      <sub><b>画面模式</b> — 清晰/流畅档切换、毛玻璃工具栏与点击穿透</sub>
    </td>
    <td align="center" width="33%">
      <img src="./docs/images/conversation-drawer.png" alt="按项目切换与新建对话" width="240" /><br/>
      <sub><b>对话切换抽屉</b> — 按 Project 分组瞬切与一键新建对话</sub>
    </td>
  </tr>
</table>

</div>

---

## 为什么做 Mac Remote Pad？

外出时想在 6.1 寸 iPhone 上通过 Tailscale 远程监督 Mac 上的 AI Agent 任务，现有工具往往存在明显断层：

| 工具类型 | 擅长场景 | 手机日常 AI 对话痛点 |
| :--- | :--- | :--- |
| **传统远程桌面**（RustDesk、VNC、Moonlight） | 流畅全桌面操作、**远程解锁锁屏**、精细拖拽窗口。 | 把大屏桌面缩进小手机，按钮和侧边栏极难点击；弹出 iOS 键盘会直接遮住底部聊天框；中文输入法和语音听写容易丢字错乱。 |
| **SSH / 终端客户端**（Termius、Blink + tmux） | 命令行体验极佳、原生输入丝滑。 | 无法操控 **Antigravity**、**Codex（ChatGPT 桌面端）**、**Chrome** 等图形桌面软件。 |
| **Mac Remote Pad** | **手机竖屏高频 AI 交互**：原生输入法/语音听写、一键切 App 与对话、发送自动聚焦聊天框、超低流量快照预览。 | 与 **RustDesk** 形成互补搭档——RustDesk 负责锁屏解锁与重度桌面救急，日常 90% 的对话查看都在这里一屏完成。 |

**Mac Remote Pad** 完全基于 **Python 标准库** 与 macOS 原生框架（`CoreGraphics`、`ApplicationServices` 辅助功能、`screencapture`、`pbcopy`、`osascript`），无需安装任何 pip 包或前端构建工具。

---

## 核心特性

- **顶部一键切 App**：固定置顶 **Antigravity**、**ChatGPT（Codex）**、**Chrome** 大按钮并高亮当前前台应用，右侧 `…` 菜单支持切换其他所有已打开的桌面应用。
- **一键切对话 & 按 Project 新建对话** *(支持 Antigravity 与 Codex / ChatGPT)*：
  - 通过 macOS 辅助功能直接读取应用侧边栏（包括滚出屏幕外的历史对话与 Project 分组）。
  - 在手机原生暗色抽屉里点一下即可瞬切对话，或点击每个 Project 右侧的 **`+ 新建`** 直接在该项目下开启新对话（底层直接调用 `AXPress`，全程无需放大屏幕手戳侧边栏）。
- **发送/粘贴自动聚焦聊天输入框**：
  - 当 **Antigravity** 或 **Codex（ChatGPT）** 处于前台时，点击 **发送** 或 **仅粘贴** 前会自动定位并点击聊天输入框，彻底告别切完 App 或切完对话后 `Cmd + V` 粘空的问题。
  - 自动聚焦**不会覆盖**你上次点击的滚屏坐标，刷聊天记录与发消息互不干扰。
- **100% 原生 iOS 键盘与语音听写**：
  - 底部固定多行输入框，适配 `100dvh`、刘海安全区与 `visualViewport`（弹出软键盘自动收紧上方布局不遮挡），完美支持中文输入法、框内换行与语音转文字。
  - 提供 **发送**（写入剪贴板 → 物理键码 `key code 9` 兼容中文输入法粘贴 → 自动回车）、**仅粘贴**、**回车**、**Esc**。
- **原生 Markdown「对话阅读模式」（`画面 | 对话` 一键切换）** *(支持 Antigravity 与 Codex / ChatGPT)*：
  - 切到 **对话** 模式后，直接从 Antigravity 本地日志或 Codex 的 `state_5.sqlite` + rollout 记录读取当前对话，渲染成手机原生暗色聊天流（支持标题、加粗、列表、引用块、分割线、行内代码、代码块横向滚动与**一键复制**（内置 HTTP 内网兼容回退），彻底告别翻画面缩放）。
  - 通过 **SSE 实时推送（`/api/transcript/stream`）** 搭配日志文件增量续读与短时会话缓存，新内容毫秒级推送并亮起实时同步绿点（断连自动回退定时拉取、切后台自动断开零消耗）；模型思考或调用工具时实时显示脉冲状态胶囊（如读取文件、修改代码、运行命令）；刷新按钮收纳为右下角毛玻璃悬浮胶囊，多释放一整行阅读空间。
- **低流量高速截屏预览**：
  - 全面升级 **HTTP/1.1 长连接** + **Gzip 压缩** + **`ETag` / `304` 未变更跳过重传**，大幅降低跨公网 / Tailscale 中转延迟。
  - 截屏自动调用 macOS 原生 `sips` 缩放压缩，并在毛玻璃底部工具栏提供 **`清晰 / 流畅`** 一键画质切换（`清晰` 档 `1440px` / 质量 `60`，`流畅` 档 `960px` / 质量 `45`，单张可压至约 `60 KB`）。
  - 支持双指捏合缩放、单指拖动、紧凑 `1x / 2x` 切换、**仅看**防误触开关、点击屏幕穿透（带涟漪反馈并自动刷新）、自适应自动刷新（画面变动时 `1` 秒一帧、静止时逐步退避到 `2.5` 秒并跳过相同帧），以及作用于最近点击位置的 `↑ / ↓` 定向滚屏。
- **原生级 iPhone PWA 体验**：
  - 内置专属暗夜薄荷绿桌面图标（`icon.svg` + `180×180` `icon.png`）与 `manifest.json`，Safari「添加到主屏幕」后拥有完整独立的暗色 App 图标与全屏体验。
- **严格内网边界**：
  - 仅放行本机回环（`127.0.0.0/8`、`::1`）与 Tailscale 网段（`100.64.0.0/10`、`fd7a:115c:a1e0::/48`），其余来源一律返回 `403`；首次自动生成 6 位数字 `.pin`，`HttpOnly; SameSite=Strict` Cookie 记住登录 30 天。

---

## 手机竖屏布局

```text
┌────────────────────────────────────┐
│ [Antigravity] [ChatGPT] [Chrome] … │  顶部：一键切 App，高亮当前前台
├────────────────────────────────────┤
│ [💬 当前对话名 ▾]    [仅看] [1x|2x] │  点胶囊打开按 Project 分组的对话/新建抽屉
│                                    │
│        Mac 屏幕快照（带指针）        │  双指缩放拖动；轻点画面 = 真实点击 Mac
│         每次操作后自动刷新           │
│                                    │
│     [刷新] [自动] [清晰]  [↑] [↓]  │  滚屏自动作用于最近一次点击的位置
├────────────────────────────────────┤
│ [ iOS 原生输入框（键盘 / 语音听写）] │  弹键盘自动上顶收紧布局，绝不遮挡
│ [仅粘贴] [回车] [Esc]      [发送 ↑] │  AGY & Codex 自动聚焦输入框后粘贴发送
└────────────────────────────────────┘
```

---

## 环境要求

- **macOS** + Python 3.11 及以上（已在 Apple Silicon + Python 3.13 实机验证）
- Mac 与 iPhone 均已安装并连接 **Tailscale**（也可先在 Mac 本机 `127.0.0.1` 试用）
- *建议搭配* **RustDesk** 或 macOS「屏幕共享」，用于在 Mac 触发锁屏后远程输入开机密码解锁

---

## 快速开始

### 1. 在 Mac 上克隆并启动

```bash
git clone https://github.com/Sh1njuuovo/mac-remote-pad.git
cd mac-remote-pad
./start.sh
```

首次运行会自动生成 6 位口令保存在 `.pin`（权限 `0600`）并打印访问地址：

```text
本机       http://127.0.0.1:8799
Tailscale  http://100.x.y.z:8799
PIN        123456
```

### 2. 一次性授予 macOS 权限

打开 Mac **系统设置 → 隐私与安全性**，为运行 `start.sh` 的终端（如 **iTerm** 或 **终端**）开启：

1. **录屏与系统录音（屏幕录制）**（用于截屏预览）—— 勾选后请 **`Cmd + Q` 彻底退出并重开终端** 才会生效。
2. **辅助功能**（用于点按、滚屏、自动聚焦与读取对话列表）。
3. **自动化 → System Events**（首次点击发送/粘贴时按系统弹窗点「允许」即可）。

### 3. 在 iPhone 上打开

1. 打开 iPhone 的 **Tailscale** 开关。
2. Safari 访问终端打印的 `http://<你的Mac-Tailscale-IP>:8799`，输入 6 位口令登录（30 天有效，重启 Mac 服务无需重登）。
3. 推荐点击 Safari 底部 **分享 → 添加到主屏幕**，之后像原生 App 一样全屏打开。

---

## 环境变量配置

| 变量名 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `REMOTE_PAD_HOST` | `0.0.0.0` | 监听地址（仍受严格的本机与 Tailscale IP 白名单保护）。 |
| `REMOTE_PAD_PORT` | `8799` | HTTP 服务端口。 |
| `REMOTE_PAD_PIN` | *(自动生成 `.pin`)* | 自定义登录口令（设置后优先于 `.pin` 文件）。 |
| `REMOTE_PAD_MAX_PX` | `1440` | `sips` 截屏压缩的最大边像素值。 |
| `REMOTE_PAD_JPEG_QUALITY` | `60` | `sips` 截屏压缩的 JPEG 画质（`0` 到 `100`）。 |

---

## 安全机制

- **IP 白名单拦截**：每个请求均校验来源地址，仅放行 `127.0.0.0/8`、`::1/128`、`100.64.0.0/10`（Tailscale IPv4）与 `fd7a:115c:a1e0::/48`（Tailscale IPv6，兼容 IPv4-mapped IPv6），其他来源直接返回 `HTTP 403`。
- **口令与持久会话**：自动生成的 6 位 `.pin` 权限为 `0600` 且已加入 `.gitignore`；登录使用常量时间比对并签发 `HttpOnly; SameSite=Strict` Cookie。
- **尊重系统锁屏**：通过 `CGSessionCopyCurrentDictionary` 检测锁屏状态，锁屏期间拒绝截屏与模拟操作并给出明确提示（可先用 RustDesk 解锁后再使用）。

---

## 项目结构

```text
mac-remote-pad/
├── server.py            # Python 标准库 HTTP/1.1 服务 + CoreGraphics / AXUIElement / SSE / screencapture
├── start.sh             # 启动脚本（打印本机与 Tailscale 地址及 PIN）
├── static/
│   ├── index.html       # 手机竖屏 PWA 结构与对话切换抽屉
│   ├── styles.css       # 极简暗夜精工风样式 + 毛玻璃悬浮栏 + 键盘弹出紧凑适配
│   ├── app.js           # 缩放平移点击映射、SSE 实时阅读器、代码块复制与抽屉逻辑
│   ├── icon.svg         # 极简暗夜薄荷绿矢量图标
│   ├── icon.png         # 180×180 iOS 主屏幕专用 PNG 图标
│   └── manifest.json    # PWA 独立全屏启动配置
├── docs/images/         # 脱敏高清手机端展示截图
└── tests/
    └── test_server.py   # 35 项标准库单元测试（HTTP/1.1、Gzip、ETag/304、SSE 推送、PWA 资源、自动聚焦与对话切换）
```

---

## 日常挂机与省电建议

- **息屏与锁屏**：Mac 插电源（避免休眠）、不合盖、终端挂着 `start.sh` 即可，无需一直亮屏；若息屏后触发了系统锁屏，先用 RustDesk 输一次开机密码解锁即可继续使用。
- **流量与电量**：日常建议保持「自动」刷新关闭（每次点按、切 App/对话、发消息本身都会自动刷一次，单次查看约 `1 MB` 流量），仅需盯实时生成动态时临时打开；用完关闭 iPhone 的 Tailscale 开关最省电。

---

## 运行测试

```bash
python3 -m py_compile server.py
python3 -m unittest discover -s tests -v
```

---

## 开源协议

[MIT](./LICENSE)
