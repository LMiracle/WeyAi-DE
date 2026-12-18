# DE v2.0 候选启动与授权边界

本目录用于预发布演练，不指向线上环境。默认项目 `weyai20rc`，Web 18772、管理 18771，模型 18773 预留。启动脚本只消费本机已有镜像，独立凭据在 `.de16/weyai20rc`。首次运行不自动创建管理员密码。保管完整凭据和原卷，缺失时不得重建密钥覆盖已有员工。

## 隔离启动（仓库根目录，Docker Desktop desktop-linux）

```text
py -3 -IB deploy/enterprise20/candidate.py up
py -3 -IB deploy/enterprise20/candidate.py verify
py -3 -IB deploy/enterprise20/candidate.py stop
```

仅当上述项目已停止并准备好新镜像时使用 `upgrade`。停止不删卷。默认回调模式 `unregistered`，SSO 启动返回 409，这是拒绝误跳转的本地检查，不是可登录的远程环境。旧预览的端口 18671、18672 和 18673 不应被本脚本接管。

## 分离客户端与企业网关

- 企业 IM 地址是用户端实际可达的 HTTPS 源，不是 `api.weytoken.com` 模型或身份服务。构建注入的 Origin、`DE_IM_NATIVE_ORIGIN`、`DE_IM_WEB_ORIGIN`、MaaS 端 `WEYAI_IM_WEB_ORIGIN` 需核对一致。远端网关设 `DE_IM_CALLBACK_MODE=remote`。需要受信证书、同源 Web 静态资源、WebSocket Upgrade 和 HTTPS 反代；只公开成员业务入口，不对外开放 Runtime、内部 IM 端口或数据库。禁止记录 OAuth 回调参数、WebSocket 票据、POST 正文和认证头。
- Web 走已登记的企业 `/sso/callback`。桌面以 `weyai-im-desktop` 发起，客户端仅临时监听 `127.0.0.1:18672/sso/desktop`。浏览器返回的 code/state 由主进程与当前发起方 nonce 一起通过 HTTPS POST `/sso/complete`，企业网关持有 PKCE verifier。该流程不向页面返回 verifier 或模型密钥。监听失败时应先报端口冲突，不能改用旧预览或改端口绕过登记。
- 旧版预览已占用此端口的电脑只能验证冲突拒绝；请使用未占用该回环端口的独立客户机做正向验证，不要为测试停止其他服务。客户端无需部署 Python 或 Docker。
- `https://im.qa.invalid` 是隔离负例构建地址，不能用于正式登录。`DE_IM_REMOTE=1` 的本地桥测试使用独立网络命名空间、临时测试证书及测试身份，不等于客户现场实测。
