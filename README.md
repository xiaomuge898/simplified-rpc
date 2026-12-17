# 远程调用（RPC）浏览器方法/参数

![Python](https://img.shields.io/badge/Python-3.12%20%7C%203.13%20%7C%203.14%20%7C%203.15-3776AB?logo=python&logoColor=white)

## 项目介绍

本项目把浏览器页面中的方法和动态参数临时暴露为本机或局域网可调用的 RPC 接口。浏览器端注入 `WebSocketClient.js`，通过 WebSocket 连接 `server_interface.py`；服务端维护连接与接口目录，并通过 FastAPI 的 GET/POST 接口把 Python 请求转发到浏览器执行。

方法函数和闭包只保存在浏览器内存中，**不会传到服务端**。服务端仅保存已暴露 API 的名称与类型，用于目录查询和请求校验。

浏览器通过 `WebSocketClient.js` 与 `server_interface.py` 通信；注册后，Python 可通过服务端接口读取参数或调用方法。`/registry` 只返回已注册接口的名称和类型，不会返回参数值、函数实现或参数签名。`server_interface.py` 负责在 Python 客户端与浏览器之间转发请求。

## 通信流程

```text
浏览器注入 WebSocketClient.js
  ├─ 调用 register 暴露方法/参数（包含可动态读取的表达式或闭包 getter）
  └─ WebSocket 同步接口名称与类型 ──> server_interface.py

Python demo.py
  └─ FastAPI GET/POST ──> server_interface.py
       └─ WebSocket RPC 任务 ──> 浏览器执行已暴露方法/读取参数
            └─ task_id + result/error ──> FastAPI 响应 ──> demo.py
```

## 环境与启动

项目默认使用 Python 3.12。建议在虚拟环境中安装依赖并启动：

```powershell
python -m pip install -r requirements.txt
python server_interface.py
```

默认服务地址：

- FastAPI：`http://127.0.0.1:60001`
- WebSocket：`ws://127.0.0.1:8765`

> [!TIP]
> 本地调试时，若浏览器请求受到 CORS 跨域限制，可使用 Chrome 启动参数 `--disable-web-security` 临时不强制执行同源策略；此参数需同时指定独立用户数据目录，例如：
> `chrome.exe --disable-web-security --user-data-dir="D:\chrome-cors-test-profile"`
> 该参数会降低浏览器安全性，仅用于可信的本地测试页面；不要用该配置进行日常浏览或访问不可信网站。正式修复应优先正确配置服务端 CORS。

> [!TIP]
> 若目标页面的内容安全策略（CSP）阻止了调试所需脚本，可在 Chrome 中安装并临时启用以下任一扩展：[CSP Unblock](https://chromewebstore.google.com/detail/csp-unblock/lkbelpgpclajeekijigjffllhigbhobd) 或 [Allow CSP](https://chromewebstore.google.com/detail/allow-csp-content-securit/hnojoemndpdjofcdaonbefcfecpjfflh)。CSP 绕过会削弱页面安全防护；请仅对可信测试页面使用，并在独立浏览器配置中启用，调试后关闭或移除扩展。若只是动态表达式被 `unsafe-eval` 禁止，也可改用函数引用/getter，详见“安全与限制”。

## 浏览器 register 与连接

先将 `WebSocketClient.js` 注入目标页面。全局 API 为 `register(name, value, kind?)`。

调用 `register` 进行注册：`name` 是注册名称，`value` 是方法或参数，`kind` 是类型标记 `method` 或 `parameter`。

```js
// WebSocketClient.js 注入到页面后，需要用ws建立链接
// client_id=xiaomuge       # 客户端ID
// project_type=rpc_test    # 项目类型（可以网站域名代替）
$s_ws = new WebSocketClient(
  "ws://localhost:8765?client_id=xiaomuge&project_type=rpc_test"
);
```

注意：`client_id` 和 `project_type` 必须与浏览器 WebSocket URL 以及 Python 请求中的值完全一致。下方示例中的 `rpc_test`、`tiktok` 等是示例标识；`demo.py` 当前默认使用 `rpc_test`，实际运行时请按浏览器连接参数统一修改。

### register getter 参数注册导出（全局/闭包参数）
适用于将 getter 注册为 parameter；每次通过接口读取时才会执行 getter 并取得最新值，不会主动推送变化。闭包变量必须在能够访问该变量的暂停调用帧中执行 register；全局环境也可以使用。
```js
// 注册一个参数，并命名为 sToken，parameter 代表当前注册的是参数值，仅读取。
// () => sessionToken，用接口访问时会执行此方法并返回值
register("sToken", () => sessionToken, "parameter");
```
```python
# 用 python 调用接口实现访问浏览器内的 sessionToken 值
API_BASE = "http://127.0.0.1:60001"
CLIENT_PARAMS = {
    # 客户端ID
    "client_id": "xiaomuge",
    # 项目类型（可以网站域名代替）
    "project_type": "rpc_test"
}
response = requests.get(
    f"{API_BASE}/encrypt_get",
    params={
        **CLIENT_PARAMS,
        # 使用 GET 接口读取 parameter 类型的注册值
        "rpc_action": "get",
        # 访问注册的参数名称
        "name": "sToken"
    }
)
print(response.json())
# 返回结果：{'status': 'ok', 'msg': 'tk-0172-a13f'}
```

### register 动态参数值注册导出（全局参数）
适用于在全局作用域中读取一个值；表达式会在每次接口读取时重新求值。如果引用的全局变量不存在或表达式执行失败，接口会返回 `status: error`，而不是空值；此方式不能读取闭包局部变量。
```js
// 注册一个参数，并命名为 innerH，parameter 代表当前注册的是参数值，仅读取。
// "window.innerHeight"，用接口访问时会动态在全局环境内执行此方法并返回值
register("innerH", "window.innerHeight", "parameter");
```
```python
# 用 python 调用接口实现访问浏览器内的 window.innerHeight 值
API_BASE = "http://127.0.0.1:60001"
response = requests.get(
    f"{API_BASE}/encrypt_get",
    params={
        **CLIENT_PARAMS,
        # 使用 GET 接口读取 parameter 类型的注册值
        "rpc_action": "get",
        # 访问注册的参数名称
        "name": "innerH"
    }
)
print(response.json())
# 返回结果：{'status': 'ok', 'msg': 799}
```


### register 函数引用方式注册方法（全局/闭包方法）
```js
// 注册一个方法，并命名为 makeSKey，method 代表当前注册的是方法，支持传参执行。
// 靶场中的 makeSessionKey 是闭包方法；需在能够访问它的暂停调用帧中执行此注册语句。
register("makeSKey", makeSessionKey, "method");
```
```python
# 用 python 调用接口实现访问浏览器内的 makeSessionKey 函数方法
API_BASE = "http://127.0.0.1:60001"
CLIENT_PARAMS = {
    "client_id": "xiaomuge",  # 客户端ID
    "project_type": "rpc_test",  # 项目类型（可以网站域名代替）
}
response = requests.post(
    f"{API_BASE}/encrypt_post",
    params=CLIENT_PARAMS,
    json={
        "rpc_action": "call",
        # method 类型都可以通过 GET 或 POST 调用；参数较多时建议使用 POST
        "name": "makeSKey",
        # 对注册的方法进行传参调用（支持多参数）
        "args": [4]
    }
)
print(response.json())
# 返回结果：{'status': 'ok', 'msg': 'sk-v004-7c29'}
```


### register 动态方法注册导出（全局方法）
```js
// 注册一个方法，并命名为 xorE，method 代表当前注册的是方法，支持传参执行。
// "window.xorEncrypt"，用接口访问时会动态解析并执行此全局方法
register("xorE", "window.xorEncrypt", "method");
```
```python
# 用 python 调用接口实现访问浏览器内的 window.xorEncrypt 函数方法
API_BASE = "http://127.0.0.1:60001"
CLIENT_PARAMS = {
    # 客户端ID
    "client_id": "xiaomuge",
     # 项目类型（可以网站域名代替）
    "project_type": "rpc_test"
}
response = requests.post(
    f"{API_BASE}/encrypt_post",
    params=CLIENT_PARAMS,
    json={
        "rpc_action": "call",
        # method 类型都可以通过 GET 或 POST 调用；参数较多时建议使用 POST
        "name": "xorE",
        # 对注册的方法进行传参调用（支持多参数）
        "args": ["NDA9cEVwQJ3BD8", "123456"]
    }
)
print(response.json())
# 返回结果：{'status': 'ok', 'msg': 'f3dwDlJ2YUJqdwx/eQc='}
```


### 访问已注册的接口
```python
# 用 python 调用接口
API_BASE = "http://127.0.0.1:60001"
CLIENT_PARAMS = {
    # 客户端ID
    "client_id": "xiaomuge",
     # 项目类型（可以网站域名代替）
    "project_type": "rpc_test"
}
response = requests.get(
    f"{API_BASE}/registry",
    params=CLIENT_PARAMS
)
print(response.json())
# 返回结果：{'status': 'ok', 'msg': [{'name': 'b', 'kind': 'parameter'}, {'name': 'sToken', 'kind': 'parameter'}, {'name': 'makeSKey', 'kind': 'method'}, {'name': 'innerHeight-1', 'kind': 'parameter'}, {'name': 'req', 'kind': 'parameter'}, {'name': 'innerH', 'kind': 'parameter'}, {'name': 'xorE', 'kind': 'method'}]}
```

### register 全局方法

```js
register("btoa-1", btoa);
```

方法按数组参数调用，因而固定参数和可变参数都可以使用：

```js
// 固定两个参数
register("format-2", (left, right) => `${left}:${right}`, "method");

// 可变参数：调用时传入的 args 数量不受限制
register("join-many", (...parts) => parts.join("|"), "method");
```

全局方法也可以用表达式动态解析；表达式在每次 RPC 调用时重新求值，因此全局函数被替换后会调用当前版本。需要指定接收者的对象方法请先使用 `bind` 绑定：

```js
register("btoa-live", "window.btoa", "method");
```

### register 动态参数

字符串表达式在每次读取时重新求值：

```js
register("innerHeight-1", "window.innerHeight");
```

也可以显式标注类型：

```js
register("innerHeight-1", "window.innerHeight", "parameter");
```

### register 断点作用域中的闭包

暂停在目标函数断点时，在 DevTools Console 当前调用帧中调用 `register`。闭包方法传函数引用；闭包参数传 getter，后续每次读取都会重新访问变量，而不是读取创建 getter 时的快照：

```js
register("closure-method", localMethod, "method");
register("closure-token", () => token, "parameter");
```

确认 register 执行完成后放行断点。普通字符串表达式在页面全局作用域求值，无法访问闭包局部变量；读取闭包值必须使用当前暂停调用帧中创建的 getter。

### 连接 WebSocket

```js
$s_ws = new WebSocketClient(
  "ws://localhost:8765?client_id=xiaomuge&project_type=tiktok"
);
```

register 可以在建立连接前或连接后调用。新连接会同步完整 API 目录；连接后新增或覆盖 API 也会重新同步。服务端可通过下面的 GET 接口查看已同步目录：

```text
GET http://127.0.0.1:60001/registry?client_id=xiaomuge&project_type=tiktok
```

## FastAPI 调用方式

所有方法参数都通过 `args` 数组传递，服务端不依赖函数声明参数个数，支持固定参数、默认参数及 `...rest` 可变参数。

### GET：读取动态参数

```text
GET /encrypt_get?client_id=xiaomuge&project_type=tiktok&rpc_action=get&name=innerHeight-1
```

### GET：调用方法

GET 的 `args` 是 JSON 数组字符串：

```text
GET /encrypt_get?client_id=xiaomuge&project_type=tiktok&rpc_action=call&name=btoa-1&args=[%22hello%22]
```

### POST：调用固定参数或可变参数方法

```http
POST /encrypt_post?client_id=xiaomuge&project_type=tiktok
Content-Type: application/json
```

```json
{
  "rpc_action": "call",
  "name": "join-many",
  "args": ["hello", "browser", "rpc"]
}
```

可运行 Python 调用示例见 `demo.py`。登录场景靶场见 `demos/rpc_test.html`：页面模拟普通账号登录流程，提供 UTF-8 Base64、循环异或、带盐可逆变换等对称加解密方法，并包含全局方法与闭包方法、每次轮换的 token/nonce、每三次轮换的密钥及固定 clientId。页面自身不包含项目通信客户端、注册器或后端接口逻辑；开发者可在浏览器 DevTools 中手动注入待测脚本。所有处理均在本地完成，不会发送网络请求；页面内注释和场景速查表列出了方法签名、作用域及参数轮换规则。


## 项目结构

```text
simplified-rpc/
├── WebSocketClient.js   # 浏览器端 register API、WebSocket 通信和任务分发
├── server_interface.py  # WebSocket 服务、接口目录与 FastAPI GET/POST
├── demo.py              # Python GET/POST 调用示例
├── .gitignore           # 忽略 Python 缓存和本地虚拟环境
├── demos/
│   └── rpc_test.html       # 登录场景靶场：全局/闭包加解密与轮换参数
├── tests/
│   ├── test_server_interface.py  # 服务端接口与路由测试
│   ├── websocket_client.test.js  # 浏览器客户端功能测试
│   └── target_login_page.test.js # 登录靶场加解密与闭包场景测试
├── requirements.txt     # Python 依赖
└── README.md            # 使用说明、协议和项目结构
```

## 测试

```powershell
node --test tests/websocket_client.test.js tests/target_login_page.test.js
& "D:\codex_data\venv\Scripts\python.exe" -m unittest discover -s tests -v
```

## 安全与限制

- 当前 FastAPI 和 WebSocket 服务没有鉴权；不要直接暴露到不可信网络。
- 字符串表达式通过动态代码执行实现；若页面 CSP 禁止 `unsafe-eval`，通过表达式调用 register 可能不可用，此时可传入函数引用/getter。请只在 register 中使用可信表达式，不要让不可信调用方控制 register 内容。
- 闭包函数和 getter 依赖调用 register 时的浏览器 JavaScript 执行上下文；刷新页面后需要重新注入、调用 register 并连接。`demos/rpc_test.html` 是普通页面场景，不是安全沙箱；其中的可逆算法仅供验证逻辑，禁止用作真实账号保护或生产加密。请只手动注入可信脚本。
- 服务端 API 目录只包含名称和类型元数据，不包含函数实现、闭包变量或参数签名。
- WebSocket 任务默认等待浏览器响应最多 10 秒。
