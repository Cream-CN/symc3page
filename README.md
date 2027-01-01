# SymC++ 项目主页（symc3page）

本仓库是 **SymC++**（SymPy 的 C++14 非官方分叉）的项目主页源码，是从 `sympy/sympy.github.com` fork 后改造而来。主代码仓库为 [Cream-CN/symcpp](https://github.com/Cream-CN/symcpp)。

原主页中的 SymPy 介绍、SymPy 捐赠页、Google 站点验证文件以及指向 `www.sympy.org` 的 `CNAME` 均已移除。现在的页面是**生成出来的静态 HTML**：中文页面在仓库根目录，英文页面在 `en/` 目录，公共样式是根目录的 `site.css`。生成的 HTML 也一并提交，因此克隆后直接双击 `index.html` 就能预览，不需要装任何东西。

## 目录结构

- `index.html`、`features.html`、`download.html`、`docs.html`、`roadmap.html`、`progress.html`、`development.html`、`function-dag.html`：中文页面（仓库根目录，构建产物）
- `en/`：英文页面（构建产物）
- `404.html`：双语 404 页（构建产物）
- `content/zh-CN/`、`content/en/`：各页正文片段（要改页面文字就改这里）
- `i18n/zh-CN.json`、`i18n/en.json`：导航、标题、侧栏、页脚等公共文字，以及接口进度页的说明文字
- `progress/interfaces.json`：接口进度数据源：每个接口的上游对照路径、C++ 实现路径、状态（`todo` / `active` / `done`）和依赖列表；`progress.html` 的依赖图与接口列表由它生成，列表按依赖 DAG 自动拓扑排序（从上到下）
- `progress/function_dag.json`：函数粒度 DAG 数据源，由 `tools/gen_function_dag.py` 静态扫描 `../symcpp` 的 `include/` 与 `src/` 中的函数/方法定义生成；节点带所在接口、状态、文件位置和分层，边为函数调用依赖（被调用函数 → 调用者），互相递归的强连通组内边被省略以保证无环
- `function-dag.js`、`function-dag-data.js`、`function-dag.css`：函数粒度 DAG 的渲染器（手写静态脚本）、数据构建产物（由 `tools/build.py` 从 `progress/function_dag.json` 写入）与独立页面样式；`progress.html` 原 DAG 下方的“加载函数粒度DAG”按钮在新标签页打开 `function-dag.html`（英文页为 `en/function-dag.html`），该页面不带站点页眉、导航、侧栏或站点页脚，只保留精简工具栏和按自然尺寸双向滚动的整页画布，并提供缩放按钮与 Ctrl+滚轮缩放
- `tools/build.py`：静态站点生成脚本（只用 Python 3 标准库）
- `tools/gen_function_dag.py`：生成 `progress/function_dag.json` 的函数依赖扫描脚本（`python3 tools/gen_function_dag.py --symcpp ../symcpp`）
- `site.css`：沿用原 SymPy 配色（深绿 `#3B5526`、浅绿 `#81B953`、灰底白卡片）的纯 CSS 样式

## 本地预览与重新生成

直接用浏览器打开根目录的 `index.html` 即可，所有资源都使用相对路径，部署在 GitHub Pages 的子路径下（如 `https://cream-cn.github.io/symc3page/`）也不会丢样式。

改动 `content/`、`i18n/`、`progress/` 或 `site.css` 后重新生成：

```
python3 tools/build.py
```

## 增加语言

1. 复制 `i18n/zh-CN.json` 为目标语言并翻译；
2. 复制 `content/zh-CN/` 到 `content/<语言代码>/` 并翻译各页片段；
3. 在 `tools/build.py` 的 `LANGS` 表里加一行 `{"code": "<语言代码>", "out": "<语言代码>", "root": "../"}`；
4. 运行 `python3 tools/build.py`。

`progress/interfaces.json` 里各接口的 `name` 和 `summary` 按语言代码存放（如 `zh-CN`、`en`）；英文输出里若仍有中文，构建脚本会给出提示并返回非零退出码。

**维护约定：**每次更新 SymC++ 代码（开始或完成一个接口）时，都要同步修改 `progress/interfaces.json` 中的 `status`，再运行 `python3 tools/build.py` 重新生成页面；同时运行 `python3 tools/gen_function_dag.py --symcpp ../symcpp` 更新函数粒度 DAG 数据后再运行 `python3 tools/build.py`。不要写具体日期，进度只以接口状态为准。

## 部署

`.github/workflows/build.yml` 使用 GitHub 官方 Pages Actions 将仓库根目录作为静态站点发布（分支为 `sources`）。首次使用需在仓库 Settings → Pages 中将 Source 设为 **GitHub Actions**。