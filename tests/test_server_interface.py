import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from types import SimpleNamespace
from starlette.requests import Request

from server_interface import WSManager, encrypt_get, encrypt_post, manager as app_manager


class FakeConnection:
    """模拟 websockets 的握手连接对象。"""

    def respond(self, status, body):
        return status, body


class FakeWebSocket:
    """模拟浏览器收到任务后立即返回结果的 WebSocket。"""

    def __init__(self, manager, result):
        self.manager = manager
        self.result = result
        self.last_payload = None

    async def send(self, message):
        self.last_payload = json.loads(message)
        future = self.manager.tasks[self.last_payload["task_id"]]
        future.set_result(self.result)


class IncomingWebSocket:
    """用于测试服务端接收 API 目录同步消息。"""

    def __init__(self, manager, messages):
        self.manager = manager
        self.request = SimpleNamespace(path="/?client_id=browser&project_type=demo")
        self.messages = iter(messages)
        self.sent = []
        self.registry_when_acknowledged = None

    def __aiter__(self):
        async def messages():
            for message in self.messages:
                yield message
        return messages()

    async def send(self, message):
        self.sent.append(json.loads(message))
        if self.sent[-1].get("rpc_action") == "registry_synced":
            self.registry_when_acknowledged = self.manager.registrations["browser"]["demo"]


class WSManagerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.manager = WSManager()

    async def test_echo_stores_browser_registry_metadata(self):
        websocket = IncomingWebSocket(self.manager, [
            json.dumps({
                "rpc_action": "registry_sync",
                "registry": [
                    {"name": "btoa-1", "kind": "method"},
                    {"name": "height", "kind": "parameter"},
                ],
            }),
        ])

        with redirect_stdout(StringIO()):
            await self.manager.echo(websocket)

        self.assertEqual(websocket.sent, [{"rpc_action": "registry_synced", "count": 2}])
        self.assertEqual(
            websocket.registry_when_acknowledged,
            [
                {"name": "btoa-1", "kind": "method"},
                {"name": "height", "kind": "parameter"},
            ],
        )

    async def test_handshake_requires_client_and_project(self):
        connection = FakeConnection()
        request = SimpleNamespace(path="/rpc?client_id=browser&project_type=demo")

        self.assertIsNone(await self.manager.process_request(connection, request))
        response = await self.manager.process_request(
            connection,
            SimpleNamespace(path="/rpc?client_id=browser"),
        )
        self.assertEqual(response[0], 400)

    async def test_method_dispatch_passes_fixed_or_variable_arguments(self):
        websocket = FakeWebSocket(self.manager, "called")
        self.manager.connections = {"browser": {"demo": websocket}}
        self.manager.registrations = {
            "browser": {"demo": [{"name": "join", "kind": "method"}]},
        }

        result = await self.manager.dispatch_task(
            "browser",
            "demo",
            {"rpc_action": "call", "name": "join", "args": ["a", "b", "c"]},
        )

        self.assertEqual(result, {"status": "ok", "msg": "called"})
        self.assertEqual(websocket.last_payload["args"], ["a", "b", "c"])
        self.assertIn("task_id", websocket.last_payload)

    async def test_dispatch_rejects_unknown_or_wrong_kind_api(self):
        websocket = FakeWebSocket(self.manager, "should not run")
        self.manager.connections = {"browser": {"demo": websocket}}
        self.manager.registrations = {
            "browser": {"demo": [{"name": "height", "kind": "parameter"}]},
        }

        unknown = await self.manager.dispatch_task(
            "browser",
            "demo",
            {"rpc_action": "call", "name": "missing", "args": []},
        )
        wrong_kind = await self.manager.dispatch_task(
            "browser",
            "demo",
            {"rpc_action": "call", "name": "height", "args": []},
        )

        self.assertEqual(unknown["status"], "error")
        self.assertEqual(wrong_kind["status"], "error")
        self.assertIsNone(websocket.last_payload)

    def test_registry_normalization_ignores_invalid_entries(self):
        registry = self.manager._normalize_registry([
            {"name": "method", "kind": "method"},
            {"name": "method", "kind": "parameter"},
            {"name": "invalid-kind", "kind": []},
            "not-an-object",
        ])

        self.assertEqual(registry, [{"name": "method", "kind": "method"}])


if __name__ == "__main__":
    unittest.main()

class FastApiRouteTests(unittest.IsolatedAsyncioTestCase):
    @staticmethod
    def make_request(method, query_string=b"", body=b""):
        async def receive():
            return {"type": "http.request", "body": body, "more_body": False}

        return Request({
            "type": "http",
            "method": method,
            "path": "/test",
            "query_string": query_string,
            "headers": [],
        }, receive)

    async def test_get_and_post_routes_forward_rpc_tasks(self):
        websocket = FakeWebSocket(app_manager, "browser-result")
        old_connections = app_manager.connections
        old_registrations = app_manager.registrations
        app_manager.connections = {"browser": {"demo": websocket}}
        app_manager.registrations = {
            "browser": {
                "demo": [
                    {"name": "height", "kind": "parameter"},
                    {"name": "join", "kind": "method"},
                ],
            },
        }

        try:
            get_response = await encrypt_get(
                self.make_request(
                    "GET",
                    b"client_id=browser&project_type=demo&rpc_action=get&name=height",
                ),
                client_id="browser",
                project_type="demo",
            )
            post_response = await encrypt_post(
                self.make_request(
                    "POST",
                    body=json.dumps({
                        "rpc_action": "call",
                        "name": "join",
                        "args": ["a", "b"],
                    }).encode("utf-8"),
                ),
                client_id="browser",
                project_type="demo",
            )

            self.assertEqual(get_response, {"status": "ok", "msg": "browser-result"})
            self.assertEqual(post_response, {"status": "ok", "msg": "browser-result"})
            self.assertEqual(websocket.last_payload["args"], ["a", "b"])
        finally:
            app_manager.connections = old_connections
            app_manager.registrations = old_registrations
