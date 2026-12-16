import asyncio
import json
import uuid
from http import HTTPStatus
from urllib.parse import parse_qs, urlsplit

import websockets
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware

app = FastAPI()

# 允许浏览器跨域连接；生产环境请将来源限制为可信页面。
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


class WSManager:
    """维护浏览器 WebSocket 连接、接口目录与待处理 RPC 任务。"""

    def __init__(self):
        self.server_task = None
        self.port = 8765
        self.connections = {}
        self.registrations = {}
        self.tasks = {}

    @staticmethod
    def _request_identity(path):
        """从 WebSocket 握手 URL 中提取客户端和项目标识。"""
        query = parse_qs(urlsplit(path).query)
        client_id = query.get("client_id", [None])[0]
        project_type = query.get("project_type", [None])[0]
        return client_id, project_type

    async def process_request(self, connection, request):
        """校验握手参数；websockets 15 使用 connection/request 回调签名。"""
        client_id, project_type = self._request_identity(request.path)
        if not client_id or not project_type:
            return connection.respond(
                HTTPStatus.BAD_REQUEST,
                "Missing required parameters: client_id and project_type\n",
            )
        return None

    @staticmethod
    def _remove_project(container, client_id, project_type):
        """删除指定项目记录，并清理空的客户端项。"""
        projects = container.get(client_id)
        if not projects:
            return
        projects.pop(project_type, None)
        if not projects:
            container.pop(client_id, None)

    @staticmethod
    def _normalize_registry(entries):
        """只保存接口名称和类型，不保存也不传输浏览器函数本身。"""
        if not isinstance(entries, list):
            return []

        normalized = []
        seen = set()
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            name = entry.get("name")
            kind = entry.get("kind")
            if (
                not isinstance(name, str)
                or not name
                or not isinstance(kind, str)
                or kind not in {"method", "parameter"}
            ):
                continue
            if name in seen:
                continue
            seen.add(name)
            normalized.append({"name": name, "kind": kind})
        return normalized

    async def echo(self, websocket):
        """处理浏览器心跳、接口目录同步以及 RPC 结果回传。"""
        client_id, project_type = self._request_identity(websocket.request.path)
        self.connections.setdefault(client_id, {})[project_type] = websocket
        self.registrations.setdefault(client_id, {})[project_type] = []
        print(f"浏览器客户端已连接: client_id={client_id}, project_type={project_type}")

        try:
            async for message in websocket:
                if message == "hi":
                    await websocket.send("hi")
                    continue

                try:
                    data = json.loads(message)
                except json.JSONDecodeError:
                    print(f"忽略非 JSON 消息: {message!r}")
                    continue
                if not isinstance(data, dict):
                    continue

                if data.get("rpc_action") == "registry_sync":
                    registry = self._normalize_registry(data.get("registry"))
                    self.registrations.setdefault(client_id, {})[project_type] = registry
                    await websocket.send(json.dumps({
                        "rpc_action": "registry_synced",
                        "count": len(registry),
                    }))
                    print(f"已同步接口目录: {client_id}/{project_type}, 数量={len(registry)}")
                    continue

                task_id = data.get("task_id")
                if not isinstance(task_id, str):
                    continue
                future = self.tasks.get(task_id)
                if future is None or future.done():
                    continue

                if "error" in data:
                    future.set_result({"__rpc_error__": data["error"]})
                else:
                    future.set_result(data.get("result"))
        except websockets.ConnectionClosed:
            print(f"浏览器客户端断开: {client_id}/{project_type}")
        finally:
            # 避免旧连接关闭时误删同一标识下已经建立的新连接。
            if self.connections.get(client_id, {}).get(project_type) is websocket:
                self._remove_project(self.connections, client_id, project_type)
                self._remove_project(self.registrations, client_id, project_type)

    async def send_task(self, websocket, data):
        """向浏览器发送一个任务并等待结果，结束后清理 Future。"""
        task_id = str(uuid.uuid4())
        future = asyncio.get_running_loop().create_future()
        self.tasks[task_id] = future
        payload = {**data, "task_id": task_id} if isinstance(data, dict) else {
            "task_id": task_id,
            "data": data,
        }

        try:
            await websocket.send(json.dumps(payload, ensure_ascii=False))
            return await asyncio.wait_for(future, timeout=10)
        except asyncio.TimeoutError:
            return "浏览器处理超时"
        except Exception as error:
            return f"WebSocket 异常: {error}"
        finally:
            self.tasks.pop(task_id, None)

    def validate_rpc_task(self, client_id, project_type, data):
        """根据浏览器同步的接口目录校验新式 call/get 请求。"""
        action = data.get("rpc_action")
        if action is None:
            return None
        if not isinstance(action, str) or action not in {"call", "get"}:
            return "不支持的 rpc_action，只支持 call/get"

        name = data.get("name")
        if not isinstance(name, str) or not name:
            return "RPC 请求缺少有效的 name"

        registry = self.registrations.get(client_id, {}).get(project_type, [])
        api = next((entry for entry in registry if entry["name"] == name), None)
        if api is None:
            return f"浏览器尚未注册接口：{name}"

        expected_kind = "method" if action == "call" else "parameter"
        if api["kind"] != expected_kind:
            label = "方法" if expected_kind == "method" else "参数"
            return f"接口「{name}」不是已注册的{label}"

        if action == "call" and not isinstance(data.get("args", []), list):
            return "方法参数 args 必须是 JSON 数组"
        return None

    async def dispatch_task(self, client_id, project_type, data):
        """校验并转发任务，供 GET 和 POST 接口共用。"""
        client_projects = self.connections.get(client_id)
        if not client_projects:
            return {"status": "error", "msg": f"该用户不存在或未连接：{client_id}"}

        websocket = client_projects.get(project_type)
        if websocket is None:
            return {"status": "error", "msg": f"该用户未连接此项目：{project_type}"}

        validation_error = self.validate_rpc_task(client_id, project_type, data)
        if validation_error:
            return {"status": "error", "msg": validation_error}

        result = await self.send_task(websocket, data)
        if isinstance(result, dict) and "__rpc_error__" in result:
            return {"status": "error", "msg": result["__rpc_error__"]}
        return {"status": "ok", "msg": result}

    async def run_server(self):
        async with websockets.serve(
            self.echo,
            "0.0.0.0",
            self.port,
            process_request=self.process_request,
        ):
            print(f"WebSocket 服务已启动: ws://localhost:{self.port}")
            await asyncio.Future()

    async def start_background_server(self):
        """在 FastAPI 启动时后台启动 WebSocket 服务。"""
        if self.server_task is None:
            self.server_task = asyncio.create_task(self.run_server())


manager = WSManager()


@app.on_event("startup")
async def on_startup():
    """FastAPI 启动时同时启动 WebSocket 服务。"""
    await manager.start_background_server()


@app.get("/registry")
async def get_registry(client_id: str, project_type: str):
    """查询指定浏览器项目当前同步的接口名称及类型。"""
    if project_type not in manager.registrations.get(client_id, {}):
        return {"status": "error", "msg": "浏览器接口目录尚未同步或客户端未连接"}
    return {
        "status": "ok",
        "msg": manager.registrations[client_id][project_type],
    }


@app.get("/encrypt_get")
async def encrypt_get(request: Request, client_id: str, project_type: str):
    """GET 方式转发任务；RPC 调用的 args 使用 JSON 数组字符串。"""
    data = dict(request.query_params)
    data.pop("client_id", None)
    data.pop("project_type", None)

    if data.get("rpc_action") == "call" and isinstance(data.get("args"), str):
        try:
            data["args"] = json.loads(data["args"])
        except json.JSONDecodeError:
            return {"status": "error", "msg": "GET 参数 args 必须是 JSON 数组字符串"}

    return await manager.dispatch_task(client_id, project_type, data)


@app.post("/encrypt_post")
async def encrypt_post(request: Request, client_id: str, project_type: str):
    """POST 方式转发任务；业务参数放在 JSON 对象中。"""
    try:
        data = await request.json()
    except (json.JSONDecodeError, ValueError):
        return {"status": "error", "msg": "请求体必须是 application/json 类型"}

    if not isinstance(data, dict):
        return {"status": "error", "msg": "JSON 请求体必须是对象"}
    return await manager.dispatch_task(client_id, project_type, data)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("server_interface:app", host="0.0.0.0", port=60001)