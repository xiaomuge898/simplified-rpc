const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const source = fs.readFileSync(
    path.join(__dirname, "..", "WebSocketClient.js"),
    "utf8",
);
const htmlSource = fs.readFileSync(
    path.join(__dirname, "..", "demos", "rpc_test.html"),
    "utf8",
);

function createClientHarness() {
    const sockets = [];

    class FakeWebSocket {
        static OPEN = 1;
        static CLOSING = 2;

        constructor(url) {
            this.url = url;
            this.readyState = 0;
            this.sent = [];
            sockets.push(this);
        }

        send(message) {
            this.sent.push(message === "hi" ? message : JSON.parse(message));
        }

        close() {
            this.readyState = FakeWebSocket.CLOSING;
            this.onclose?.({ code: 1000 });
        }
    }

    const context = {
        WebSocket: FakeWebSocket,
        console: { info() {}, warn() {}, error() {} },
        setInterval: () => 1,
        clearInterval() {},
        setTimeout: () => 2,
        clearTimeout() {},
    };
    context.window = {};
    vm.createContext(context);
    vm.runInContext(source, context);

    const client = new context.window.WebSocketClient("ws://localhost:8765");
    const socket = sockets[0];
    socket.readyState = FakeWebSocket.OPEN;
    socket.onopen();

    return { client, context, socket };
}

test("可调用通过 register 暴露的固定参数方法", async () => {
    const { client, context, socket } = createClientHarness();
    context.window.register("fixed", (value) => `结果:${value}`);

    await client.onmessageCallback({
        data: JSON.stringify({ task_id: "fixed-1", rpc_action: "call", name: "fixed", args: ["ok"] }),
    }, socket);

    assert.deepEqual(socket.sent.at(-1), { task_id: "fixed-1", result: "结果:ok" });
});

test("可用 args 数组调用任意数量参数的可变参数方法", async () => {
    const { client, context, socket } = createClientHarness();
    context.window.register("join", (...parts) => parts.join("|"), "method");

    await client.onmessageCallback({
        data: JSON.stringify({ task_id: "rest-1", rpc_action: "call", name: "join", args: ["a", "b", "c"] }),
    }, socket);

    assert.deepEqual(socket.sent.at(-1), { task_id: "rest-1", result: "a|b|c" });
});

test("闭包方法保留引用并能读取闭包中的最新状态", async () => {
    const { client, context, socket } = createClientHarness();
    let prefix = "before";
    context.window.register("closure-method", (value) => `${prefix}:${value}`);

    const call = async (taskId) => {
        await client.onmessageCallback({
            data: JSON.stringify({ task_id: taskId, rpc_action: "call", name: "closure-method", args: ["value"] }),
        }, socket);
        return socket.sent.at(-1).result;
    };

    assert.equal(await call("closure-1"), "before:value");
    prefix = "after";
    assert.equal(await call("closure-2"), "after:value");
});

test("全局方法表达式会在每次调用时重新解析", async () => {
    const { client, context, socket } = createClientHarness();
    context.window.dynamicMethod = (value) => `first:${value}`;
    context.window.register("dynamic-method", "window.dynamicMethod", "method");

    const call = async (taskId) => {
        await client.onmessageCallback({
            data: JSON.stringify({ task_id: taskId, rpc_action: "call", name: "dynamic-method", args: ["value"] }),
        }, socket);
        return socket.sent.at(-1).result;
    };

    assert.equal(await call("dynamic-1"), "first:value");
    context.window.dynamicMethod = (value) => `second:${value}`;
    assert.equal(await call("dynamic-2"), "second:value");
});

test("字符串参数表达式会在每次读取时重新求值", async () => {
    const { client, context, socket } = createClientHarness();
    context.window.innerHeight = 700;
    context.window.register("height", "window.innerHeight");

    const read = async (taskId) => {
        await client.onmessageCallback({
            data: JSON.stringify({ task_id: taskId, rpc_action: "get", name: "height" }),
        }, socket);
        return socket.sent.at(-1).result;
    };

    assert.equal(await read("height-1"), 700);
    context.window.innerHeight = 900;
    assert.equal(await read("height-2"), 900);
});

test("闭包参数 getter 会在每次读取时获取最新值", async () => {
    const { client, context, socket } = createClientHarness();
    let token = "before";
    context.window.register("token", () => token, "parameter");

    const read = async () => {
        await client.onmessageCallback({
            data: JSON.stringify({ task_id: "token-1", rpc_action: "get", name: "token" }),
        }, socket);
        return socket.sent.at(-1).result;
    };

    assert.equal(await read(), "before");
    token = "after";
    assert.equal(await read(), "after");
});

test("接口目录同步只发送名称和类型", () => {
    const { context, socket } = createClientHarness();
    context.window.register("btoa-1", (value) => value, "method");
    const sync = socket.sent.filter((message) => message.rpc_action === "registry_sync").at(-1);

    assert.deepEqual(sync.registry, [{ name: "btoa-1", kind: "method" }]);
});

test("单文件测试页内嵌客户端与正式客户端保持一致", () => {
    const match = htmlSource.match(
        /<!-- BEGIN EMBEDDED WebSocketClient.js -->\s*<script\b[^>]*id="embeddedClientSource"[^>]*>\s*([\s\S]*?)\s*<\/script>\s*<!-- END EMBEDDED WebSocketClient.js -->/,
    );

    assert.ok(match, "HTML 测试页应内嵌 WebSocketClient.js");
    assert.equal(match[1].trim(), source.trim());
});

test("注入测试页支持本地脚本、注册、闭包和加解密，不再提供接口调用", () => {
    assert.match(htmlSource, /id="scriptFiles"/);
    assert.match(htmlSource, /id="registerExpressionButton"/);
    assert.match(htmlSource, /id="injectClosureButton"/);
    assert.match(htmlSource, /id="encryptButton"/);
    assert.match(htmlSource, /id="decryptButton"/);
    assert.match(htmlSource, /executeRegisteredApi/);
    assert.doesNotMatch(htmlSource, /\bfetch\s*\(/);
    assert.doesNotMatch(htmlSource, /apiBase|connectButton|catalogButton|encrypt_get|encrypt_post/);
});
