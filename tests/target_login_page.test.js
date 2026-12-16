const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");

const htmlSource = fs.readFileSync(
    path.join(__dirname, "..", "demos", "rpc_test.html"),
    "utf8",
);
const inlineScript = htmlSource.match(/<script>\s*([\s\S]*?)\s*<\/script>/i)?.[1];
assert.ok(inlineScript, "靶场页面必须包含内联脚本");

class FakeElement {
    constructor(value = "") {
        this.value = value;
        this.textContent = "";
        this.listeners = new Map();
    }

    addEventListener(type, callback) {
        const callbacks = this.listeners.get(type) ?? [];
        callbacks.push(callback);
        this.listeners.set(type, callbacks);
    }

    dispatch(type) {
        const event = { preventDefault() {} };
        for (const callback of this.listeners.get(type) ?? []) callback(event);
    }
}

function createPageHarness() {
    const elements = new Map([
        ["loginForm", new FakeElement()],
        ["username", new FakeElement("demo.user")],
        ["password", new FakeElement("测试🙂Password")],
        ["cryptoMode", new FakeElement("session")],
        ["loginStatus", new FakeElement()],
        ["cipherOutput", new FakeElement()],
        ["roundTripOutput", new FakeElement()],
        ["proofOutput", new FakeElement()],
        ["stateOutput", new FakeElement()],
        ["attemptCounter", new FakeElement()],
    ]);
    let readyCallback;
    const document = {
        addEventListener(type, callback) {
            if (type === "DOMContentLoaded") readyCallback = callback;
        },
        getElementById(id) {
            const element = elements.get(id);
            assert.ok(element, `找不到页面元素：${id}`);
            return element;
        },
    };
    const context = {
        document,
        TextEncoder,
        TextDecoder,
        Uint8Array,
        console,
    };
    context.window = context;
    context.window.btoa = (binary) => Buffer.from(binary, "binary").toString("base64");
    context.window.atob = (encoded) => Buffer.from(encoded, "base64").toString("binary");
    vm.createContext(context);
    vm.runInContext(inlineScript, context, { filename: "rpc_test.html" });
    assert.equal(typeof readyCallback, "function", "页面应在 DOM 就绪后初始化登录场景");
    readyCallback();
    return { context, elements };
}

test("靶场页面不包含通信客户端、注册器或接口调用逻辑", () => {
    assert.doesNotMatch(htmlSource, /\brpc\b|register|websocket|fastapi|XMLHttpRequest|\bfetch\s*\(/i);
    assert.match(htmlSource, /登录工作空间/);
    assert.match(htmlSource, /不会发送网络请求/);
});

test("全局加解密方法具有不同参数数量并能对 UTF-8 文本对称还原", () => {
    const { context } = createPageHarness();
    const { base64Encode, base64Decode, xorEncrypt, xorDecrypt, saltEncrypt, saltDecrypt } = context.window;

    assert.equal(base64Encode.length, 1);
    assert.equal(base64Decode.length, 1);
    assert.equal(xorEncrypt.length, 2);
    assert.equal(xorDecrypt.length, 2);
    assert.equal(saltEncrypt.length, 3);
    assert.equal(saltDecrypt.length, 3);

    const plainText = "账号🙂 / 中文 / 123";
    assert.equal(base64Decode(base64Encode(plainText)), plainText);
    assert.equal(xorDecrypt(xorEncrypt(plainText, "key-密钥"), "key-密钥"), plainText);
    assert.equal(saltDecrypt(saltEncrypt(plainText, "key-密钥", "salt-盐"), "key-密钥", "salt-盐"), plainText);
    assert.throws(() => xorEncrypt(plainText, ""), /key 不能为空/);
    assert.throws(() => saltEncrypt(plainText, "key", ""), /salt 不能为空/);
});

test("闭包方法和高价值参数不挂载到 window", () => {
    const { context } = createPageHarness();
    for (const name of ["encryptSessionSecret", "decryptSessionSecret", "createLoginProof", "submitLogin", "sessionToken", "sessionKey", "requestNonce", "clientId"]) {
        assert.equal(Object.hasOwn(context.window, name), false, `${name} 不应成为全局属性`);
    }
});

test("登录场景的闭包参数按规则轮换且加解密往返一致", () => {
    const { elements } = createPageHarness();
    const snapshots = [];

    for (let attempt = 0; attempt < 4; attempt += 1) {
        elements.get("loginForm").dispatch("submit");
        snapshots.push(elements.get("stateOutput").textContent);
        assert.equal(elements.get("roundTripOutput").textContent, "一致：加密后再解密与原文相同");
        assert.notEqual(elements.get("proofOutput").textContent, "凭据校验失败");
    }

    assert.match(snapshots[0], /token 第 0 代 · key v001 · nonce 第 0 代 · clientId 固定/);
    assert.match(snapshots[1], /token 第 1 代 · key v001 · nonce 第 1 代 · clientId 固定/);
    assert.match(snapshots[2], /token 第 2 代 · key v001 · nonce 第 2 代 · clientId 固定/);
    assert.match(snapshots[3], /token 第 3 代 · key v002 · nonce 第 3 代 · clientId 固定/);
    assert.equal(elements.get("attemptCounter").textContent, "已处理 4 次");
});

test("登录流程中的四种加密模式都能完成加解密对照", () => {
    const { elements } = createPageHarness();
    for (const mode of ["base64", "xor", "salted", "session"]) {
        elements.get("cryptoMode").value = mode;
        elements.get("loginForm").dispatch("submit");
        assert.equal(elements.get("roundTripOutput").textContent, "一致：加密后再解密与原文相同", mode);
    }
});