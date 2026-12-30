# OpenPdfPad

一个开源、无授权弹窗、不绑订阅的轻量 PDF 编辑器，**同时适配 Windows 11 与 macOS**。

起因很简单：不想再被商业 PDF 软件的授权校验、功能阉割和涨价牵着走。

## 当前版本（v0.5.4）

- **「编辑 PDF」模式（仿 Adobe）**：自动把可修改文字区域渲染成编辑框；单击选中（蓝色边框 + 8 控制点），**拖动框体移动位置**（按住 `Shift` 锁定水平/垂直方向并显示 **Acrobat 式智能对齐参考线**：按其他框边缘/中心吸附 + 绿色贯穿线、端点菱形与间距数值标注），**拖动 8 个控制点可调整编辑框大小**；再次单击编辑框即可多行原位修改文字（`Enter` 换行、`Ctrl+Enter` 提交），按框宽/单元格宽度**自动换行不溢出相邻列**，自动匹配同源完整字体、字号/基线/颜色，保留下划线与表格线，也支持清空为空白
- **任意 PDF 都能直接填**：自动识别 AcroForm 表单字段与「标签：____」下划线填空位并蓝色高亮，点击就地输入；普通无表单 PDF 也可在空白处直接打字，`Enter` 确认
- 右侧「编辑属性」面板：字号、文字颜色、左/中/右对齐、显示/隐藏文本框外框
- 打开 / 拖放 PDF，缩略图导航，缩放（Ctrl + 滚轮、适应宽度）、页面旋转、插入/删除页
- **添加文字**（自动识别中文内置字体）、**高亮**、**自由画笔**、**覆盖替换已有文字**
- 状态栏显示当前工具操作提示
- 撤销 / 重做（最多 10 步，表单填写同样支持）
- 保存默认走「另存为」，**绝不修改用户打开的原文件**；默认建议文件名带「-已编辑」后缀，保存完成后显示中文淡入提示条
- Windows 11 适配：Follow System 深浅色主题、深色原生标题栏、Mica 云母背景、Per-Monitor V2 高 DPI、原生文件对话框
- macOS 适配：跟随系统深浅色主题、Qt 原生 Retina 高分屏、`.icns` 多尺寸图标、`.app`/`.pkg`/`.dmg` 分发包、`Info.plist` 声明 `com.adobe.pdf` 打开方式（Finder「打开方式」与双击 PDF 可用）、跨平台原字体匹配（安装 `msyh.ttc` / `simsun.ttc` 等原字体时可与 Windows 版一致，否则回退 STHeiti / Songti / Arial 等系统字体）

## 快速开始

需要 Python 3.10+（已在 Windows 11 + Python 3.13、macOS + Python 3.11/3.12 验证）：

Windows 11：

```bash
python -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
python scripts/make_icon.py
python main.py
```

macOS：

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --only-binary=:all: -r requirements.txt
python scripts/make_icns.py
python main.py
```

> 仓库只保存矢量源 `assets/app_icon.svg`；首次从源码运行或打包前，请先按平台执行
> `scripts/make_icon.py`（Windows 生成 `.ico`）或 `scripts/make_icns.py`（macOS 生成 `.icns`）。
> 样例表单可用 `python scripts/make_sample.py` 重新生成。

直接打开指定文件：

```bash
python main.py "C:\path\to\form.pdf"      # Windows
python main.py "/Users/you/form.pdf"      # macOS
```

打包为独立可执行文件（Windows 11）：

```bash
python -m pip install -r requirements-dev.txt
python scripts/build_windows.py
```

产物位于 `dist\OpenPdfPad.exe`。

构建 Windows 安装程序（含右键菜单集成与卸载程序）：

```bash
python scripts/build_installer.py
```

产物位于 `dist\OpenPdfPad-Setup.exe`。安装到当前用户目录 `%LOCALAPPDATA%\Programs\OpenPdfPad`，**无需管理员权限**；自动识别 OneDrive 等重定向后的真实桌面并创建快捷方式，注册 `HKCU` 右键菜单以及「打开方式」列表（`Applications\OpenPdfPad.exe` + `OpenWithList` + `OpenPdfPad.pdf` ProgID）。若某台机器的 Explorer 隐藏了每用户静态右键项，可在安装向导勾选「以管理员身份注册到系统右键菜单」（UAC 确认后写入 `HKLM`）。控制面板「应用与功能」中可卸载。

打包 macOS 安装包（`.app`、`.pkg` 与 `.dmg`）：

```bash
python scripts/build_macos.py
```

产物位于 `dist/OpenPdfPad.app`、`dist/OpenPdfPad.pkg` 与 `dist/OpenPdfPad.dmg`。**推荐直接双击 `OpenPdfPad.pkg`**，按中文提示点击「继续」「安装」即可自动安装到「应用程序」，无需拖拽；`OpenPdfPad.dmg` 内也附带同一个 `.pkg`、`.app` 以及指向「应用程序」的 `Applications` 快捷方式，同样支持拖拽安装。脚本会自动生成 `.icns`、补丁 `Info.plist`（声明 PDF 文档类型与 `com.adobe.pdf` UTI）、打包 Qt 中文翻译、签名、通过 `lsregister` 刷新 Finder「打开方式」，并在安装器与 DMG 中提供中文指引。若双击 pkg 提示「无法验证开发者」，按住 Control 键点按 pkg →「打开」→「仍要打开」；若首次运行提示「来自身份不明的开发者」，在「终端」执行 `xattr -dr com.apple.quarantine /Applications/OpenPdfPad.app` 即可。配置了 `OPPDF_MACOS_SIGN_IDENTITY` / `OPPDF_APPLE_ID` / `OPPDF_APPLE_TEAM_ID` / `OPPDF_APPLE_APP_PASSWORD` 后会自动 Developer ID 签名并公证，下载后可直接双击打开。

## 多平台迭代与发布

Windows 与 macOS 可以**单独迭代**，也可以**同时迭代打包**；所有版本号统一由 `app/__init__.py` 与 `installer/win_install.py` 管理。

```bash
# 1) 升级版本号（两端同步）
python scripts/release.py bump 0.5.0

# 2) 本地构建当前系统对应的安装包（自动跑测试，产物带 sha256 清单）
python scripts/release.py build --platform macos      # 在 Mac 上
python scripts/release.py build --platform windows    # 在 Windows 上

# 3) 发布：只迭代某端时，自动复用远端上一次 Release 中另一端已验证的安装包
python scripts/release.py publish --platform macos    # 只发 macOS，保留 Windows 安装包
python scripts/release.py publish --platform windows  # 只发 Windows，保留 macOS 安装包
python scripts/release.py publish --platform all      # 确保 Release 同时带双平台安装包

# 4) 查看当前版本、本地构建与远端 Release 资产
python scripts/release.py status
```

`publish` 需要 GitHub 写权限：可通过环境变量 `GITHUB_TOKEN`（fine-grained PAT，需 `Contents: Read and write`）或先 `git push` 让本机凭据助手缓存凭据。

**云端同时打包双平台（无需两台机器）**：推送 `vX.Y.Z` 标签即触发 `.github/workflows/build-release.yml`，在 `windows-latest` 与 `macos-latest` 并行构建、跑测试，并合并到同一个 Release。也可在 GitHub Actions 页面手动运行，选择 `platform = windows / macos / all` 实现单平台云端迭代（未构建的平台自动复用上一 Release 资产）。

## 快捷键

| 快捷键 | 功能 |
| --- | --- |
| `Ctrl+N` / `Ctrl+O` | 新建空白 PDF / 打开 PDF |
| `Ctrl+S` / `Ctrl+Shift+S` | 保存 / 另存为 |
| `Ctrl+Z` / `Ctrl+Y` | 撤销 / 重做 |
| `Ctrl+=` / `Ctrl+-` / `Ctrl+0` | 放大 / 缩小 / 适应宽度 |
| `Ctrl+R` | 顺时针旋转当前页 |
| `Ctrl+Insert` / `Ctrl+Delete` | 插入空白页 / 删除当前页 |
| 编辑框内 `Enter` / `Esc` | 确认填写 / 取消 |
| 「添加文字」内 `Shift+Enter` / `Esc` | 换行 / 取消 |

## 技术栈

| 组件 | 选型 | 协议 |
| --- | --- | --- |
| GUI | PySide6 (Qt for Python) | LGPL-3.0 |
| PDF 引擎 | PyMuPDF (fitz) | AGPL-3.0 |
| 本项目 | OpenPdfPad | **AGPL-3.0-or-later** |

> 由于 PyMuPDF 采用 AGPL-3.0，本项目同样以 AGPL-3.0 开源；若后续需要商业授权，可替换 PDF 引擎或向 Artifex 购买商业许可。

## 目录结构

```
main.py                  程序入口
app/
  constants.py           常量与工具枚举
  theme.py               跨平台主题、DPI 与 Windows DWM 效果
  resources.py           资源路径（兼容打包）
  i18n.py                Qt 中文翻译加载
  pdf_document.py        纯 PDF 核心层（加载/编辑/撤销/保存）
  canvas.py              页面画布与鼠标交互
  main_window.py         主窗口与工具栏
installer/
  win_install.py         注册表右键菜单、打开方式、快捷方式、卸载项
  setup.py               安装向导
  uninstall.py           卸载程序
  admin_register.py      可选的管理员系统右键菜单注册助手
assets/
  app_icon.svg / .ico / .icns  应用图标（矢量源与平台图标）
tests/
  test_pdf_document.py   核心层单元测试
  test_canvas.py         编辑框交互与回归测试
  fixtures/              脱敏行程单测试夹具（测试时按需生成，不入库）
scripts/
  make_icon.py           生成多尺寸 ICO（Windows）
  make_icns.py           生成多尺寸 ICNS（macOS）
  build_windows.py       PyInstaller 打包脚本（Windows）
  build_installer.py     安装程序构建脚本（Windows）
  build_macos.py         .app / .pkg / .dmg 打包脚本（macOS）
  release.py             多平台版本升级、构建与发布编排
.github/workflows/
  build-release.yml      云端双平台并行构建与 Release 合并
```

## 路线图

- [x] v0.1.0：Windows 11 基础适配 + 表单填写 + 文字/高亮/画笔/替换 + 撤销重做
- [x] v0.2.0：表单就地编辑与中文外观流修复、字号/颜色工具栏、紧凑工具栏与操作提示
- [x] v0.3.0：Adobe 式「编辑 PDF」直接修改任意文字、下划线填空识别、右侧格式面板
- [x] v0.3.1：修复 Windows 150% 缩放下鼠标坐标错位与内联编辑框未显示的问题，默认最大化窗口、默认仅在悬停时显示文字框
- [x] v0.4.0：修复原位保存、界面样式与高 DPI 清晰度，重构为 Adobe 式简洁界面
- [x] v0.4.1：修复编辑时间行误删相邻星期、设计应用图标与任务栏展示、提供 Windows 安装程序与 PDF 右键菜单集成
- [x] v0.4.2：按原字体精确重绘修改文字（消除字体不一致）、修复 OneDrive 重定向桌面图标与「打开方式」注册、可选管理员系统右键菜单
- [x] v0.4.3：修复保存字体子集化后再次编辑新汉字出现方框缺字的问题
- [x] v0.4.4：Adobe 式可拖拽编辑框（选中/8 控制点/拖动移动/Shift 水平垂直对齐参考线/双击编辑），修复再次编辑已有文字时字体被覆盖与下划线填写重叠
- [x] v0.4.5：严格字符行擦除 + 完整性校验（杜绝误删其他区域与编辑框拆分）、支持清空内容为空白、Acrobat 式智能对齐吸附与间距标注、渲染缓存与 QPixmap 绘制优化（消除卡顿与重复整页重渲染）
- [x] v0.4.6：逐字符原生行定位擦除 + 目标行残留/非目标行丢失双重回滚校验（彻底修复编辑一栏时其他栏变空）、未压缩撤销快照使单次编辑从约 880ms 降至约 66ms
- [x] v0.4.7：修复 Windows 高 DPI 下叠加绘制大量半透明虚线框导致页面文字变空白（改为离屏 QImage 合成）、支持拖拽 8 控制点调整编辑框大小、多行自动换行与单元格边界约束
- [x] v0.4.8：彻底修复选中/拖拽编辑框后其他编辑栏变空白（控制点白色画刷污染后续描边矩形）、内联编辑器按换行自动增高、长文本限制在表格单元格内
- [x] v0.4.9：macOS 适配（跨平台字体匹配与主题/Retina、ICNS 图标、.app/.dmg 打包与 PDF 打开方式关联、脱敏跨平台测试夹具、拖拽对齐后编辑换行回退）
- [x] v0.5.0：macOS 体验修复（保存默认另存为且原文件不变 + 淡入提示、优先复用原 PDF 嵌入字体与简体中文字面、Qt 中文翻译打包与文件对话框汉化、缓存底图分离叠加层优化流畅度并加入输入框淡入动画、DMG 附中文安装说明并支持 Developer ID 公证）
- [x] v0.5.1：新增 macOS 正式 `.pkg` 安装包（双击自动安装到「应用程序」，中文欢迎页与 Gatekeeper 指引）、DMG 补齐 `Applications` 快捷方式与内置 `.pkg`，彻底解决拖拽安装困难
- [x] v0.5.2：修复 `.pkg` 安装后生成无 `.app` 后缀的 `OpenPdfPad` 文件夹导致 Launchpad 看不到应用的问题，确保安装路径为 `/Applications/OpenPdfPad.app`
- [x] v0.5.3：修复 macOS Installer 的 bundle relocation 把 `.pkg` 安装重定向到构建目录 / 挂载 DMG 导致「安装完成却找不到应用」的问题；构建脚本不再注册 `dist/` 下的临时副本，并在 `.pkg` 中加入 `postinstall` 兜底纠正到 `/Applications/OpenPdfPad.app`
- [x] v0.5.4：修复 Retina 下叠加层重复乘 DPR 造成框线放大错位、布满页面的问题；默认仅在悬停/选中显示编辑框；工具栏与内联编辑框改为 macOS 原生风格（系统强调色、圆角、蓝底白字选中），并按整行文字宽度自适应编辑框消除右侧残字
- [ ] v0.6.0：多选文本高亮、批量页操作、自动更新检查
- [ ] v1.0.0：插件机制 + 多语言（中/英）

## 已知限制

- 「替换文字」采用 redaction（覆盖擦除）+ 重绘的方式，对复杂排版、带底纹或旋转文字的 PDF 可能需要手动微调。
- 添加文字使用 PyMuPDF 内置 CJK 字体（`china-s`）与西文字体（`helv`），暂不支持自定义字体嵌入。
- 不处理加密/受密码保护 PDF（v0.3.0 计划支持）。

## 参与贡献

欢迎提 Issue 和 PR。提交前请运行：

```bash
python -m pytest -q
```

## 许可证

见 [LICENSE](LICENSE)（AGPL-3.0）。
