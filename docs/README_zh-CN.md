<p align="center">
  <img src="images/tapmap-logo.svg" alt="TapMap 标志" width="100">
</p>

<div align="center">

# TapMap

[![最新版本](https://img.shields.io/github/v/release/olalie/tapmap)](https://github.com/olalie/tapmap/releases) [![支持的平台](https://img.shields.io/badge/platforms-Windows%20%7C%20Linux%20%7C%20macOS-blue)](https://github.com/olalie/tapmap/releases) [![下载量](https://img.shields.io/github/downloads/olalie/tapmap/total?color=blue)](https://github.com/olalie/tapmap/releases/latest) [![Docker 镜像拉取量](https://img.shields.io/docker/pulls/olalie/tapmap)](https://hub.docker.com/r/olalie/tapmap) [![许可证](https://img.shields.io/github/license/olalie/tapmap?cacheSeconds=0)](https://github.com/olalie/tapmap/blob/main/LICENSE)

**在实时世界地图上，看清电脑上哪些应用正在联网，以及它们连接到了哪里。**

[下载](#平台与下载) · [功能](#tapmap-可以显示什么) · [文档](#文档) · [官方网站](https://tip.no/tapmap)

<details>
<summary>🌐 简体中文</summary>

[English](../README.md) · [Español](README_es.md) · **简体中文**

</details>

[![TapMap 演示](images/tapmap_teaser.webp)](https://youtu.be/uNmgKK6XRPY)

[观看完整演示（2 分 22 秒）](https://youtu.be/uNmgKK6XRPY)

媒体报道：[How-To Geek](https://www.howtogeek.com/this-self-hosted-global-map-revealed-how-my-network-connects-to-the-outside-world/) • [MakeUseOf](https://www.makeuseof.com/i-put-my-computers-internet-traffic-on-map-didnt-expect-what-found/) • [Help Net Security](https://www.helpnetsecurity.com/2026/11/18/tapmap-network-map-open-source/) • [kode24](https://www.kode24.no/artikkel/da-pc-en-min-begynte-a-tegne-linjer-til-kina/263807) • [AI Heartland](https://ai-heartland.com/tool/tapmap-network-visualizer/)

</div>

许多应用会在后台与互联网服务通信，而你可能并未察觉。有些连接在意料之中，有些则可能让你感到意外。

TapMap 显示哪些应用正在建立连接，以及这些应用的发布者和验证状态（在相关信息可用时），同时展示远程 IP 地址、网络运营商和大致地理位置。

除了实时地图，TapMap 还会持续记录最近 30 天的活动历史，帮助你了解电脑日常的网络活动，并在出现新的重要连接时发出通知。

免费且开源。本地运行。无遥测。无需账号。支持 Windows、macOS 和 Linux，并支持在 Linux 上使用 Docker。

TapMap 是一款帮助你了解网络活动的工具，而不是防火墙或完整的安全套件。它让网络活动直观可见，便于探索。

想表示感谢？请点击页面顶部的 ⭐。

---

## 快速开始

#### 桌面版

请根据你的平台选择安装方式。

**Windows**

使用 WinGet 安装：

    winget install --id TipTeknologiiPraksisAS.TapMap -e

或者，从[最新版本](https://github.com/olalie/tapmap/releases/latest)页面下载并运行 Windows 安装程序。

升级前，请通过系统托盘图标退出 TapMap。

**macOS**

使用 Homebrew 安装：

    brew install --cask tapmap

或者，从[最新版本](https://github.com/olalie/tapmap/releases/latest)页面下载适合你电脑的 `.dmg` 镜像，打开后将 **TapMap** 拖入 **应用程序（Applications）** 文件夹。

**Linux**

从[最新版本](https://github.com/olalie/tapmap/releases/latest)页面下载并安装 `.deb` 软件包。

#### Docker（仅限 Linux 宿主机）

    docker run --rm \
    --network host \
    -v ~/tapmap-data:/data \
    -e TAPMAP_IN_DOCKER=1 \
    olalie/tapmap:latest

默认情况下，Docker 中无法获取应用名称。

有关 Docker 配置、更新、进程可见性以及 Docker Compose 的使用方法，请参阅 [Docker 文档](https://olalie.github.io/tapmap/docker/)。

---

## TapMap 可以显示什么

- **实时世界地图：** 查看电脑连接的服务，以及这些服务的大致地理位置。距离较近的位置以黄色高亮显示。
- **应用信息：** 查看哪些应用使用各个网络运营商的网络，以及应用的发布者和操作系统对应用的验证状态（在相关信息可用时）。
- **活动历史与洞察：** 查看最常出现的应用、网络运营商、国家和端口，以及每项对应的 30 天历史记录。每日活动报告（Daily Activity Report）还提供应用活动模式、网络提供商分析和活动时间线。
- **重要连接与通知：** 查看新出现的应用、国家、网络运营商和端口，以及验证失败的历史记录。通过桌面通知或 MQTT 获知新的重要连接（Significant Connections）事件。
- **网络详情：** 查看本地开放端口（TCP LISTEN 和 UDP bound）、已建立连接的 LAN 和 LOCAL 服务，以及缺少地理位置数据的公网服务。

所有受监测的网络连接数据均在你的电脑上本地采集。

---

## 使用方法

- 将鼠标悬停在地图标记上，查看该位置的连接摘要
- 点击地图标记，查看详细的应用信息
- 在菜单中启用 **Technical details (T)**（技术详情），显示可执行文件路径、进程、PID、签名及其他技术信息
- 打开左上角的菜单，访问 Insights（活动洞察）和网络工具
- 按 **D** 打开每日活动报告（Daily Activity Report）
- 按 **S** 打开重要连接（Significant Connections）
- 点击 Insights 中的条目，查看其 30 天历史记录。点击国家条目还会将地图缩放至相应国家

---

## 活动洞察（Insights）与每日活动报告（Daily Activity Report）

TapMap 持续记录最近 30 天的网络活动历史，帮助你了解哪些活动是日常的、新出现的、反复出现的或不寻常的。

Insights 面板显示最常出现的应用、网络运营商（ASN）、国家和端口（Top 5+，包含并列项）。

- 点击条目，查看其 30 天历史记录：最近出现时间、最早的活动记录和活跃天数
- 点击国家，打开其历史记录并将地图缩放至该国家。再次点击已选中的国家，即可取消选择

每日活动报告提供近期活动的更全面概览：

- 应用重复出现的规律（仅出现一次、偶尔出现、反复出现和稳定出现）
- 网络提供商集中度分析
- 各国活动的可视化展示
- 生成包含详细时间线的活动日志

地图显示自 TapMap 启动或上次清空缓存以来所观测到的连接。缓存保留期限可能会限制这一时间范围。Insights 和每日活动报告使用最近 30 天采集的活动数据。

为了建立完整的活动历史，请在使用电脑时保持 TapMap 运行。建议在系统启动时自动运行。

---

## 重要连接（Significant Connections）与通知

Significant Connections 记录新出现的应用、国家、网络运营商、远程端口，以及应用验证失败的情况。

从 **INSIGHTS** 菜单打开 **Significant Connections**，或按 **S**，即可查看最多 500 条近期事件。

Windows、Linux 和 macOS 默认启用桌面通知。通过 **INSIGHTS** 菜单中的 **Notifications (N)** 开启或关闭通知。默认情况下，Insights 中累计有 7 天活动记录后，才会开始发送通知。在这一学习期间，Significant Connections 事件仍会被记录。在 Docker 中，通知则会写入容器日志。

TapMap 可以将新的 Significant Connections 事件发布到 MQTT Broker（消息服务器）。运行配置向导来设置连接：

    tapmap --configure-mqtt

详情请参阅 [MQTT](https://olalie.github.io/tapmap/mqtt/) 文档。

---

## 工作原理

TapMap 的实时地图采用简单的本地处理流程：

    扫描套接字 → 提取 IP 地址 → GeoIP 查询 → 渲染地图

使用的技术包括：

- `psutil`（Windows 和 Linux）或 `lsof`（macOS），用于读取活动的网络连接
- 操作系统提供的元数据和验证机制，用于识别和验证应用
- GeoIP 数据库，用于 IP 地址地理定位
- Dash 和 Plotly，用于渲染交互式世界地图

---

## 运行方式

TapMap 作为本地 Web 服务器运行，并打开你的浏览器：

http://127.0.0.1:8050/

如果浏览器未自动打开，请手动输入该地址。

关闭浏览器标签页或窗口后，TapMap 仍会继续运行。通过系统托盘图标（macOS 上为菜单栏图标）打开或退出 TapMap。

**Run TapMap automatically**（自动运行 TapMap）会在登录系统时启动 TapMap。全新安装后默认启用此选项，可通过 **TOOLS** 菜单进行修改。自动启动时，TapMap 会在后台运行，不会打开浏览器。

系统托盘和自动启动功能适用于桌面版，不适用于 Docker。

TapMap 无需额外配置即可运行。

如需自定义设置，请参阅[环境变量](https://olalie.github.io/tapmap/environment-variables/)文档，其中包括[持久化环境变量](https://olalie.github.io/tapmap/environment-variables/#persistent-environment-variables)。

从源代码运行 TapMap 的用户也可以在 `config.py` 中调整设置。

---

## GeoIP 数据库

TapMap 使用 GeoIP 数据库在地图上显示地理位置。

如果启动时未找到一对有效的 GeoIP 数据库，TapMap 会自动安装 DB-IP Lite。此外，还支持 MaxMind GeoLite2 作为备选数据库提供商。

有关安装、更新、切换提供商和手动安装的说明，请参阅 [GeoIP Database Management（GeoIP 数据库管理）](https://olalie.github.io/tapmap/geodb-management/)。

---

## 文档

更多文档（英文）：

- [应用信息](https://olalie.github.io/tapmap/application-information/)
- [GeoIP 数据库管理](https://olalie.github.io/tapmap/geodb-management/)
- [环境变量](https://olalie.github.io/tapmap/environment-variables/)
- [桌面通知](https://olalie.github.io/tapmap/desktop-notifications/)
- [MQTT](https://olalie.github.io/tapmap/mqtt/)
- [Docker](https://olalie.github.io/tapmap/docker/)
- [构建指南](https://olalie.github.io/tapmap/build/)
- [后端测试](https://olalie.github.io/tapmap/backend-testing/)
- [隐私政策](https://olalie.github.io/tapmap/privacy/)

---

## 界面

#### 主界面

交互式世界地图展示实时连接、应用信息、操作系统对应用的验证状态和 Insights，并提供主要功能的快捷入口。

![主界面](images/menu_and_insights.png)

#### 应用信息

将鼠标悬停在地图标记上，查看该位置的连接摘要。点击标记可查看更多应用详情，也可以启用 **Technical details (T)**，显示可执行文件路径、进程、PID、签名及其他技术信息。该设置适用于地图悬停提示、地图详情窗口和 Unmapped public services（未显示在地图上的公网服务）。

![应用信息](images/application_info.png)

#### 每日活动报告（Daily Activity Report）
对最近 30 天观测到的应用、网络提供商、国家和活动模式进行历史分析。

![每日活动报告](images/daily_activity_report.png)

#### GeoIP 数据库管理（GeoIP Database Management）

<details>
<summary>显示截图</summary>

安装和更新 GeoIP 数据库、切换数据库提供商并检查数据库状态。

![GeoIP 数据库管理](images/geoip_db_mgt.png)

</details>

#### 开放端口（Open ports）

<details>
<summary>显示截图</summary>

查看本地处于监听状态的 TCP 端口和已绑定的 UDP 端口，包括相关进程和服务。

![开放端口](images/open-ports.png)

</details>

#### 未显示在地图上的服务（Unmapped public services）

<details>
<summary>显示截图</summary>

查看无法进行地理定位、因此未显示在地图上的连接。

![未显示在地图上的服务](images/unmapped-services.png)

</details>

---

## 键盘快捷键

<details>
<summary>显示键盘快捷键</summary>

| 按键 | 操作 |
|-----|--------|
| D   | 每日活动报告（Daily Activity Report） |
| I   | 显示或隐藏 Insights 面板 |
| S   | 重要连接（Significant Connections） |
| N   | 开启或关闭通知（Notifications，菜单打开时） |
| U   | 未显示在地图上的公网服务（Unmapped public services） |
| L   | 已建立连接的 LAN/LOCAL 服务（LAN/LOCAL services） |
| O   | 开放端口（Open ports） |
| G   | GeoIP 数据库管理（GeoIP Database Management） |
| R   | 自动运行 TapMap（Run TapMap automatically，菜单打开时） |
| E   | 导出缓存（Export cache） |
| C   | 清空缓存（Clear cache） |
| H   | 帮助（Help） |
| A   | 关于（About） |
| Z   | 调整地图视野以容纳所有连接（Fit connections） |
| T   | 切换技术详情（Technical details） |
| X   | 退出（Exit） |
| ESC | 关闭窗口 |

</details>

---

## 隐私

TapMap 在你的电脑上本地处理所监测的网络连接数据，并使用本地 GeoIP 数据库进行地理定位。TapMap 不会发送遥测数据或统计分析数据，也无需账号。

如果你配置了 MQTT 通知，TapMap 会将新的 Significant Connections 事件发布到你选择的 MQTT Broker。

部分功能默认会访问互联网：

- **你的位置：** TapMap 通过公网 IP 查询服务估算你在地图上的位置。如需避免此查询，可以[手动设置你的位置](https://olalie.github.io/tapmap/environment-variables/)。
- **GeoIP 数据库：** 如果启动时未找到一对有效的数据库，TapMap 会下载 DB-IP Lite。
- **地图数据：** 浏览器会从 Plotly 的内容分发网络（`cdn.plot.ly`）下载通用世界地图。该请求不包含受监测的网络连接数据，但会暴露常规 Web 请求元数据，包括你的 IP 地址。

详情请参阅 [PRIVACY.md](../PRIVACY.md)。

---

## 平台与下载

下载[最新版本](https://github.com/olalie/tapmap/releases/latest)。

可供下载的安装包和镜像：

- Windows 安装程序（x64）
- Linux（.deb，amd64）
- macOS（Apple Silicon）
- macOS（Intel）
- Docker 镜像（linux/amd64 和 linux/arm64），通过 [Docker Hub](https://hub.docker.com/r/olalie/tapmap) 获取

Windows 和 macOS 版本均由 TIP Teknologi i Praksis AS 进行数字签名。macOS 版本还经过 Apple 公证（notarization）。

已测试的平台：

- Windows 11
- Ubuntu
- macOS（Apple Silicon）

社区测试已确认 TapMap 还支持其他平台和架构。

命令行选项：

    tapmap --help

    tapmap --version
    tapmap -v

    tapmap --no-browser

    tapmap --configure-mqtt

---

## Windows SmartScreen

Windows 安装程序带有数字签名。不过，在某些情况下（例如版本刚发布时），Microsoft Defender SmartScreen 仍可能显示警告。

如果运行安装程序时 Windows 显示 SmartScreen 警告：

1. 点击 **更多信息（More info）**。
2. 确认发布者为 TIP TEKNOLOGI I PRAKSIS AS。
3. 点击 **仍要运行（Run anyway）**。

---

## 从源代码运行

<details>
<summary>显示操作说明</summary>

环境要求：

- Python 3.13+

在 Ubuntu/Debian 上，安装 PyGObject 和系统托盘所需的系统依赖：

    sudo apt install pkg-config libcairo2-dev libgirepository-2.0-dev gcc python3-dev gir1.2-ayatanaappindicator3-0.1 gir1.2-notify-0.7

创建虚拟环境：

    python -m venv .venv

在 Linux 或 macOS 上激活虚拟环境：

    source .venv/bin/activate

在 Windows（PowerShell）上激活虚拟环境：

    .venv\Scripts\Activate.ps1

安装依赖：

    pip install -r requirements.txt
    pip install -e .

在 Linux 上，还需安装系统托盘相关的依赖：

    pip install -r requirements-linux-desktop.txt

运行：

    python -m tapmap

有关测试、构建、打包、签名和发布工作流，请参阅[构建指南](https://olalie.github.io/tapmap/build/)。

</details>

---

## 项目

[TapMap](https://tip.no/tapmap) 由 [TIP Teknologi i Praksis AS](https://tip.no) 的 Ola Lie 开发。

---

## 许可证

MIT 许可证

---


## 致谢

衷心感谢所有报告问题、测试预发布版本并提出改进建议的社区成员。

- 感谢 @zero77 报告 Debian Forky 上的启动崩溃问题，并全面测试诊断版本、系统托盘行为及最终修复方案。
- 感谢 @Phil353556 报告 Ubuntu 24.04 上的启动失败问题、测试修复方案、在 Raspberry Pi 上测试 Docker，并就改进 Docker 日志和文档提出建议。
- 感谢 @dylanpulver 对 Linux 构建兼容性和库冲突进行详细分析。

- 感谢 @sersora0986 报告 Dash 渲染器的性能问题，并测试诊断版本以帮助查明原因。
- 感谢 @faxotherapy 报告 macOS 兼容性问题并测试 Intel 版本。
- 感谢 @nafarinha 确认架构支持情况并验证 macOS 上的运行行为。

- 感谢 @TechStud 报告 Docker 镜像中的安全漏洞，以及缺少私密漏洞报告渠道的问题。
- 感谢 @totti4ever 报告 Docker 多架构支持中的问题，并在 arm64 上确认修复效果。
- 感谢 @khadanja 提出基于 Docker 的变通方案。

- 感谢 @TechnVision 提出可配置端口的使用需求。
- 感谢 @desrod 提出支持端口配置的解决方案。
- 感谢 @hugalafutro 建议为 Linux 上的进程可见性提供可选的 SYS_PTRACE 支持。

- 感谢 @mad-tunes 建议在将 TapMap 作为服务运行时提供可选的浏览器启动控制，并建议允许配置缓存保留期限，以减少繁忙系统中地图上的信息堆积。

- 感谢 @forthrin 提供详尽的首次使用反馈和改进建议，帮助改善地图导航及整体易用性；同时报告了 TapMap 已在运行时不会打开浏览器标签页的问题，促使我们加入浏览器启动失败日志记录功能。

- 感谢 @Zigul1 报告 GeoIP Database Management 中失效的 MaxMind 链接。

- 感谢 @JustinWebDev 报告窗口中的加载指示器问题，并提供反馈，帮助我们进一步明确 Open ports 中的绑定范围以及 Technical details 选项的含义。
