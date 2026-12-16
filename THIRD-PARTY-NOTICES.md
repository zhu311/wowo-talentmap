# 第三方组件声明

本项目分发时包含以下第三方软件。它们的许可证与版权归原作者所有，
在此一并保留声明，以符合各自许可证的要求。

## 随仓库分发的组件

### MindElixir

- 用途：Mapping 页面的组织架构脑图
- 文件：`static/mind-elixir.js`、`static/mind-elixir.css`
- 许可证：MIT
- 项目主页：https://github.com/SSShooter/mind-elixir-core
- 版权：Copyright (c) MindElixir contributors

> 说明：`static/mind-elixir.js` 是经过打包压缩的产物，压缩过程中原始
> 许可证头被构建工具移除。MIT 许可证要求在副本中保留版权声明，
> 因此在此单独声明。若你重新构建或升级该文件，请一并更新本节。

### viselect

- 用途：MindElixir 的依赖，用于框选节点
- 文件：已被打包进 `static/mind-elixir.js`
- 许可证：MIT
- 项目主页：https://github.com/Simonwep/selection
- 版权：Copyright (c) Simon Reinisch

## 运行时依赖（不随仓库分发，需自行安装）

| 组件 | 许可证 | 说明 |
|---|---|---|
| Python 3.10+ | PSF License | 解释器 |
| PostgreSQL 12+ | PostgreSQL License | 数据库 |
| psycopg2 | LGPL with exceptions | PostgreSQL 驱动 |
| Jinja2 | BSD-3-Clause | 模板引擎 |
| cryptography | Apache-2.0 / BSD-3-Clause | Fernet 加密 |

安装这些依赖时请遵守各自的许可证条款。
