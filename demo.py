"""通过 FastAPI GET/POST 接口调用浏览器中已注册的方法或参数。"""

import json
from typing import Any

import requests

API_BASE = "http://127.0.0.1:60001"
CLIENT_PARAMS = {
    "client_id": "xiaomuge",
    "project_type": "tiktok",
}
TIMEOUT_SECONDS = 15


def get_registered_interfaces() -> dict[str, Any]:
    """读取服务端从浏览器同步到的接口目录。"""
    response = requests.get(
        f"{API_BASE}/registry",
        params=CLIENT_PARAMS,
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


def get_dynamic_parameter() -> dict[str, Any]:
    """通过 GET 实时读取浏览器中注册的动态参数。"""
    response = requests.get(
        f"{API_BASE}/encrypt_get",
        params={
            **CLIENT_PARAMS,
            "rpc_action": "get",
            "name": "innerHeight-1",
        },
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


def call_fixed_method_with_get() -> dict[str, Any]:
    """GET 调用固定参数方法；args 使用 JSON 数组编码。"""
    response = requests.get(
        f"{API_BASE}/encrypt_get",
        params={
            **CLIENT_PARAMS,
            "rpc_action": "call",
            "name": "btoa-1",
            "args": json.dumps(["hello"], ensure_ascii=False),
        },
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


def call_variadic_method_with_post() -> dict[str, Any]:
    """POST 调用可变参数方法；args 数组可包含任意数量的参数。"""
    response = requests.post(
        f"{API_BASE}/encrypt_post",
        params=CLIENT_PARAMS,
        json={
            "rpc_action": "call",
            "name": "join-many",
            "args": ["hello", "browser", "rpc"],
        },
        timeout=TIMEOUT_SECONDS,
    )
    response.raise_for_status()
    return response.json()


if __name__ == "__main__":
    print("已注册接口:", get_registered_interfaces())
    print("GET 动态参数:", get_dynamic_parameter())
    print("GET 固定参数方法:", call_fixed_method_with_get())
    print("POST 可变参数方法:", call_variadic_method_with_post())