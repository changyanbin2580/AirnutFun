# 空气果 (Airnut Fun) Home Assistant 集成

基于原 [zllikey/AirnutFun](https://github.com/zllikey/AirnutFun)（及早期项目 [billhu1996/Airnut](https://github.com/billhu1996/Airnut)）进行全面重构与现代化升级的墨迹空气果本地集成，支持 **Home Assistant 网页端配置**、**免费高德天气 API**、**全异步 TCP 服务**、**设备自动发现** 与 **HACS 安装**。

---

## ✨ v3.0.5 主要更新与优化

1. **离线可用性与设备恢复优化（v3.0.5）**
   - **启动恢复历史设备**：Home Assistant 重启或重载时自动从设备注册表恢复已发现的空气果设备，设备关机期间实体会正常显示为 **不可用**，不再出现“集成不再提供此实体”告警。
   - **断电检测与断连防抖**：启用 TCP Keepalive 及时识别设备意外断电/关机；断连后提供 30 秒重连宽限期，短时重连不闪烁，确认离线后传感器与「立即检测」按钮同步变为不可用，且天气刷新跳过离线设备。
   - **读数恢复与原生删除**：传感器支持 `RestoreSensor` 恢复重连前最后数值；离线设备可在 HA 设备详情页直接点击删除。

2. **替换失效天气接口为免费高德天气 API**
   - 将原集成中已失效的天气接口替换为**高德开放平台实时天气 API**（个人开发者免费额度足够日常使用）。
   - 支持在网页端设置高德 API Key、6 位行政区划城市编码（adcode）以及天气更新间隔（默认 `600` 秒，支持 `60–86400` 秒），保存时自动校验 Key 与城市编码有效性。
   - 留空 Key 时自动禁用天气同步，不影响本地温湿度、PM2.5、电量上报与对时功能。

3. **纯网页端配置（Config Flow + Options Flow）**
   - 无需手写 `configuration.yaml`，直接在 **设置 → 设备与服务 → 添加集成** 搜索 **空气果 (Airnut Fun)** 即可完成配置。
   - 支持在集成选项中随时修改参数、预先添加/重命名或移除指定 IP 的空气果设备，保存后自动重载生效。
   - 完整中文界面与实体名称，内置墨迹空气果官方风格图标（`brand/icon.png` / `brand/icon@2x.png`）。
   - TCP 监听端口固定为固件默认的 **`10512`**，避免误改端口导致设备失联。

4. **设备自动发现与现代实体模型**
   - 空气果连入 `10512` 端口后自动按 IP 创建独立设备（`DeviceInfo`），多台设备互不干扰。
   - 每台设备自动生成 5 个标准 `SensorEntity`（温度、湿度、PM2.5、电量、天气）+ 1 个 **「立即检测」** 按钮实体（`ButtonEntity`），补全 `device_class`、`state_class` 与原生单位，支持统计图表与仪表盘一键触发采样。
   - 传感器额外属性提供 `ip`、`connected`（在线状态）与 `last_update`（最后更新时间）。

5. **全异步重构与夜间免打扰优化**
   - 使用 `asyncio.start_server` 与 HA 内置 `aiohttp` 替代旧版阻塞式 `socket + select + time.sleep(15)` 与 `requests` 多线程，消除阻塞与重启端口占用问题，移除多余第三方依赖。
   - 新增直白的 **「夜间免打扰」** 开关，并修复了同日时段（如 `01:00–06:00`）判断异常的问题，跨零点时段（如 `23:00–06:00`）与同日时段均精准生效。免打扰期间仅暂停定时 `detect` 检测（减少夜间风扇噪声与亮屏），设备心跳对时、天气同步、主动上报及手动「立即检测」均正常工作。

---

## 🌐 前置条件：DNS 劫持校时与服务域名

空气果固件默认连接官方服务器域名（TCP `10512` 端口），需在局域网路由器 / AdGuard Home / SmartDNS / OpenWrt（dnsmasq Hosts）中将以下两个域名劫持指向 **Home Assistant 所在设备的内网 IP**：

```text
192.168.1.100  apn.airnut.com
192.168.1.100  apn2.airnut.com
```

> 请将示例中的 `192.168.1.100` 替换为你自己的 Home Assistant 内网 IP。  
> 若 Home Assistant 运行在 Docker 桥接模式下，请确保映射宿主机 **`10512/tcp`** 端口（推荐使用 `host` 网络模式），并在防火墙放行 TCP `10512` 端口。

---

## 🌤️ 高德天气 API Key 与城市编码（adcode）

1. **申请免费 API Key**：登录 [高德开放平台控制台](https://console.amap.com/) → 应用管理 → 我的应用 → 创建应用 → 添加 Key，服务平台选择 **Web 服务**。
2. **获取城市编码（6 位 adcode）**：高德接口使用 **6 位行政区划编码**（不是旧版中国天气网的 9 位代码）。可在高德开放平台下载城市编码表，或搜索对应城市/区县行政区划代码：
   - 北京市：`110000`（如朝阳区：`110105`）
   - 上海市：`310000`
   - 广州市：`440100`
   - 深圳市：`440300`
   - 杭州市：`330100`
   - 成都市：`510100`

---

## 📦 安装方法

### 方式一：通过 HACS 安装（推荐）
1. 打开 **HACS → 自定义存储库**。
2. 存储库地址填写：`https://github.com/changyanbin2580/AirnutFun`，类别选择 **集成 (Integration)**。
3. 添加后搜索 **空气果 (Airnut Fun)** 下载安装，然后重启 Home Assistant。

### 方式二：手动安装
1. 下载最新的 [Release 压缩包](https://github.com/changyanbin2580/AirnutFun/releases)，或克隆本仓库。
2. 将 `custom_components/airnut` 文件夹复制到 Home Assistant 配置目录的 `custom_components/airnut` 下。
3. **重启 Home Assistant**（首次加载建议在浏览器按 `Ctrl + F5` 强刷缓存）。

---

## ⚙️ 配置步骤

1. 进入 Home Assistant **设置 → 设备与服务 → 添加集成**，搜索 **空气果 (Airnut Fun)**。
2. 按提示填写参数：
   - **检测间隔（秒）**：定时发送检测指令的间隔，默认 `600` 秒。
   - **夜间免打扰**：开启后在下方时间段内暂停自动定时检测（默认关闭）。
   - **夜间免打扰开始 / 结束时间**：默认 `23:00:00` 至 `06:00:00`。
   - **高德天气 API Key（可选）**：填写高德 Web 服务 Key，留空则不启用天气同步。
   - **城市编码（高德 adcode）**：6 位城市/区县编码，默认 `110000`。
   - **天气更新间隔（秒）**：默认 `600` 秒。
3. 空气果连入 `10512` 端口后会自动创建设备与实体；也可通过集成卡片的 **配置 → 添加或重命名设备** 为各设备 IP 绑定房间名称。

---

## 🔄 旧版 YAML 用户迁移说明

如果你之前在 `configuration.yaml` 中配置过旧版 `airnut:` 或 `sensor: - platform: airnut`，建议删除这两段旧配置后重启 Home Assistant，再通过网页端添加集成。新版已保留基础兼容处理，即使暂未删除旧 YAML 也不会导致启动报错。

---

## 🙏 致谢

- 原作者：[billhu1996/Airnut](https://github.com/billhu1996/Airnut)
- 改进原作者：[zllikey/AirnutFun](https://github.com/zllikey/AirnutFun)
