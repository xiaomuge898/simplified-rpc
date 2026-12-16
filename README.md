# 远程调用（RPC）浏览器方法，免去抠代码补环境

## 项目介绍

本项目把浏览器页面中的方法和动态参数临时暴露为本机或局域网可调用的 RPC 接口。浏览器端注入 `WebSocketClient.js`，通过 WebSocket 连接 `server_interface.py`；服务端维护连接与接口目录，并通过 FastAPI 的 GET/POST 接口把 Python 请求转发到浏览器执行。

方法函数和闭包只保存在浏览器内存中，**不会传到服务端**。服务端仅保存已暴露 API 的名称与类型，用于目录查询和请求校验。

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
& "D:\codex_data\venv\Scripts\Activate.ps1"
python -m pip install -r requirements.txt
python server_interface.py
```

默认服务地址：

- FastAPI：`http://127.0.0.1:60001`
- WebSocket：`ws://127.0.0.1:8765`

## 浏览器 register 与连接

先将 `WebSocketClient.js` 注入目标页面。全局 API 为 `register(name, value, kind?)`。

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

可运行 Python 调用示例见 `demo.py`。浏览器注入与注册测试台见 `demos/rpc_test.html`。打开该 HTML 文件后，页面会在本地测试 iframe 中加载内嵌的 `WebSocketClient.js`，支持注入本地 `.js` 文件、调用 `register` 注册全局方法/参数、验证闭包 getter 与闭包方法，并直接本地执行已注册 API 进行加解密测试。该测试台不连接 WebSocket、不调用 FastAPI，也无需启动 HTML 服务。

## 兼容性

旧版自定义任务仍可通过 `types` 字段进入 `WebSocketClient.js` 的兼容逻辑，例如 `X-Bogus`、`X-Gnarly` 和 `sign`。新的 API 调用机制建议使用 `rpc_action`、`name` 和 `args`，新旧请求可以逐步迁移。

## 项目结构

```text
simplified-rpc/
├── WebSocketClient.js   # 浏览器端 register API、WebSocket 通信和任务分发
├── server_interface.py  # WebSocket 服务、接口目录与 FastAPI GET/POST
├── demo.py              # Python GET/POST 调用示例
├── .gitignore           # 忽略 Python 缓存和本地虚拟环境
├── demos/
│   └── rpc_test.html       # 本地 JS 注入、register、闭包与加解密测试台
├── tests/
│   ├── test_server_interface.py  # 服务端接口与路由测试
│   └── websocket_client.test.js  # 浏览器 register 与调用测试
├── requirements.txt     # Python 依赖
└── README.md            # 使用说明、协议和项目结构
```

## 测试

```powershell
node --test tests/websocket_client.test.js
& "D:\codex_data\venv\Scripts\python.exe" -m unittest discover -s tests -v
```

## 安全与限制

- 当前 FastAPI 和 WebSocket 服务没有鉴权；不要直接暴露到不可信网络。
- 字符串表达式通过动态代码执行实现；若页面 CSP 禁止 `unsafe-eval`，通过表达式调用 register 可能不可用，此时可传入函数引用/getter。请只在 register 中使用可信表达式，不要让不可信调用方控制 register 内容。
- 闭包函数和 getter 依赖调用 register 时的浏览器 JavaScript 执行上下文；刷新页面后需要重新注入、调用 register 并连接。`demos/rpc_test.html` 中注入的脚本运行于同源 iframe，并非安全沙箱，只应注入可信代码。
- 服务端 API 目录只包含名称和类型元数据，不包含函数实现、闭包变量或参数签名。
- WebSocket 任务默认等待浏览器响应最多 10 秒。
