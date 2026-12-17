"""通过 FastAPI GET/POST 接口调用浏览器中已注册的方法或参数。"""

import json
from typing import Any

import requests

API_BASE = "http://127.0.0.1:60001"
# client_id / project_type 必须与浏览器 WebSocket 连接参数一致；运行前先注册下方使用的 API。
CLIENT_PARAMS = {
    "client_id": "xiaomuge",   # 客户端ID
    "project_type": "rpc_test2"   # 项目类型（可以网站域名代替）
}
TIMEOUT_SECONDS = 15


def _read_response(response: requests.Response) -> dict[str, Any]:
    """检查 HTTP 状态及 JSON 响应中的业务状态。"""
    response.raise_for_status()
    payload = response.json()
    if not isinstance(payload, dict):
        raise TypeError("接口响应必须是 JSON 对象")
    if payload.get("status") != "ok":
        raise RuntimeError(f"接口调用失败：{payload.get('msg', '未知错误')}")
    return payload


def get_registered_interfaces() -> dict[str, Any]:
    """读取服务端从浏览器同步到的接口目录。"""
    response = requests.get(
        f"{API_BASE}/registry",
        params=CLIENT_PARAMS,
        timeout=TIMEOUT_SECONDS
    )
    return _read_response(response)


def get_dynamic_parameter() -> dict[str, Any]:
    """通过 GET 实时读取浏览器中注册的动态参数。"""
    response = requests.get(
        f"{API_BASE}/encrypt_get",
        params={
            **CLIENT_PARAMS,
            "rpc_action": "get",
            "name": "sToken"
        },
        timeout=TIMEOUT_SECONDS
    )
    return _read_response(response)


def call_fixed_method_with_get() -> dict[str, Any]:
    """GET 调用固定参数方法；args 使用 JSON 数组编码。"""
    response = requests.get(
        f"{API_BASE}/encrypt_get",
        params={
            **CLIENT_PARAMS,
            "rpc_action": "call",
            "name": "makeSKey",
            "args": json.dumps(["4"], ensure_ascii=False)
        },
        timeout=TIMEOUT_SECONDS
    )
    return _read_response(response)


def call_xor_method_with_post() -> dict[str, Any]:
    """POST 调用 xorEncrypt(text, key)；该示例方法固定接收两个参数。"""
    response = requests.post(
        f"{API_BASE}/encrypt_post",
        params=CLIENT_PARAMS,
        json={
            "rpc_action": "call",
            "name": "xorE",
            "args": ["NDA9cEVwQJ3BD8", "123456"]
        },
        timeout=TIMEOUT_SECONDS
    )
    return _read_response(response)


if __name__ == "__main__":
    print("已注册接口:", get_registered_interfaces())
    print("GET 动态参数:", get_dynamic_parameter())
    print("GET 固定参数方法:", call_fixed_method_with_get())
    print("POST 双参数 XOR 方法:", call_xor_method_with_post())