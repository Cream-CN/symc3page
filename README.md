# SymC++ 项目主页（symc3page）

本仓库是 **SymC++**（SymPy 的 C++14 非官方分叉）的项目主页源码，是从 `sympy/sympy.github.com` fork 后改造而来。

原主页中的 SymPy 介绍、多语言模板（Jinja2 + gettext）、SymPy 捐赠页、Google 站点验证文件以及指向 `www.sympy.org` 的 `CNAME` 均已移除。现在仓库根目录直接存放纯静态 HTML 和一份 `site.css`，不需要 Python 或模板引擎即可预览。

## 页面文件

- `index.html`：主页（项目说明、目标与接口草案）
- `features.html`：功能与逐模块移植状态
- `download.html`：构建环境、预定构建命令与上游 SymPy 获取方式
- `docs.html`：文档规划与阅读上游文档的注意事项
- `roadmap.html`：开发阶段与顺序
- `development.html`：贡献约定、对照测试方法与本站维护说明
- `site.css`：沿用原 SymPy 配色（深绿 `#3B5526`、浅绿 `#81B953`、灰底白卡片）的纯 CSS 样式
- `404.html`：站点 404 页

## 本地预览

直接用浏览器打开根目录的 `index.html` 即可，所有资源都使用相对路径，部署在 GitHub Pages 的子路径下（如 `https://cream-cn.github.io/symc3page/`）也不会丢样式。

## 部署

`.github/workflows/build.yml` 使用 GitHub 官方 Pages Actions 将仓库根目录作为静态站点发布（分支为 `sources`）。首次使用需在仓库 Settings → Pages 中将 Source 设为 **GitHub Actions**。
