# SimpleTaskSystem Angular 工作区

使用 Node.js `22.22.0` 与 Yarn Classic `1.22.22`。工作区使用 Angular CLI、Angular `19.2.1`、`abp-ng2-module 12.1.0` 和 `abp-web-resources 6.1.0`，依赖从 `yarn.lock` 冻结还原。

在本目录执行以下命令。

```sh
yarn install --frozen-lockfile
yarn start
```

开发服务默认监听 `http://localhost:4200`。依照 [SimpleTaskSystem 维护入口](../README.md#angular-19-维护入口) 运行 SQL Server 迁移和 Web.Host 后，在浏览器登录并进入 **Tasks**。

```sh
yarn build
yarn test --watch=false --browsers=ChromeHeadless
```

生产前端输出到 `dist/`。其中 `assets/appconfig.production.json` 保存生产构建的运行时地址。本地开发使用 `src/assets/appconfig.json`。直接打开 `/app/tasks` 等客户端路由时，静态服务器应将前端路由回退到 `index.html`。Karma 无头测试需要本机 Chrome 或通过 `CHROME_BIN` 指定 Chrome 可执行文件。

## 启用 Identity 会话续期

默认的 `identitySessionRefreshEnabled` 为 `false`。按 [Host 设置](../README.md#登录与续期) 启用续期后，把 Angular 运行时配置中的此项设为 `true`，`appBaseUrl` 和 `remoteServiceBaseUrl` 均使用同站点的 HTTPS 地址。若在本机开发，可在安装好开发证书后使用 `yarn start --ssl`。

登录仍使用样例服务代理。续期及退出由 Angular 通过专用 `HttpBackend` 发送到 `/api/TokenAuth/Session/Refresh` 和 `/api/TokenAuth/Session/Logout`，携带浏览器会话和 `X-SimpleTaskSystem-Identity-Session` 请求头。续期响应更新访问令牌及 SignalR 凭据。固定包的 `RefreshTokenService` 处理收到 401 的任务查询。

任务页重载时，Angular 先读取 Host 返回的用户配置。若 Host 将请求识别为匿名且 Identity 会话仍有效，Angular 使用续期得到的新令牌重新获取用户配置，即使旧访问令牌仍在浏览器会话 cookie 中也能恢复。普通登录的两份客户端令牌仍随浏览器会话保存。

退出接口返回 HTTP 204 后，Angular 清除客户端凭据。Host 已关闭会话接口而返回 HTTP 404 时，Angular 完成仅本地退出，并在日志中记录状态。网络或其他服务错误保留本地凭据并提示退出失败。

样例续期服务向适配器交付 `true` 或 `false`。网络错误、HTTP 意外状态和浏览器保存凭据的异常会记下错误类型、状态码或失败阶段。日志不写入请求、响应、异常原文或凭据。
