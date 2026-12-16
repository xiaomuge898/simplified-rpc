/*
 * 浏览器页面 RPC 客户端。
 * register 的方法实现只保留在浏览器中；服务端只保存 API 名称和类型。
 */
const registeredApis = new Map();
const activeClients = new Set();

/** 统一 API 类型标记。 */
function normalizeRegistrationKind(kind, value) {
    if (kind === undefined || kind === null || kind === "") {
        return typeof value === "function" ? "method" : "parameter";
    }
    if (kind === "method") return "method";
    if (kind === "parameter" || kind === "param") return "parameter";
    throw new TypeError("API kind must be method or parameter");
}

/**
 * 将表达式编译为惰性读取器；每次 RPC 请求时都会重新计算。
 * 注意：表达式以页面全局作用域执行，不适用于读取闭包局部变量。
 */
function createExpressionReader(expression) {
    try {
        return new Function(`return (${expression});`);
    } catch (error) {
        throw new TypeError(`Invalid API expression "${expression}": ${error.message}`);
    }
}

/** 添加一个方法或参数，并同步 API 目录到已连接的客户端。 */
function register(name, value, kind) {
    if (typeof name !== "string" || name.trim() === "") {
        throw new TypeError("API name must be a non-empty string");
    }

    const normalizedName = name.trim();
    const normalizedKind = normalizeRegistrationKind(kind, value);
    let resolveValue;
    const isExpression = typeof value === "string";

    if (isExpression) {
        // 字符串表达式在每次请求时求值，可动态读取变化后的全局值。
        resolveValue = createExpressionReader(value);
    } else if (typeof value === "function") {
        // 函数引用可保留断点作用域中的闭包；参数 getter 会在每次请求时重新执行。
        resolveValue = value;
    } else {
        resolveValue = () => value;
    }

    registeredApis.set(normalizedName, {
        name: normalizedName,
        kind: normalizedKind,
        value,
        resolveValue,
        isExpression,
    });

    for (const client of activeClients) {
        client.syncRegistry();
    }

    console.info(`✅ Registered ${normalizedKind}: ${normalizedName}`);
    return normalizedName;
}

class WebSocketClient {
    constructor(url) {
        this.url = url;
        this.ws = null;
        this.keepAliveTimer = null;
        this.reconnectTimer = null;
        this.manualClose = false;
        activeClients.add(this);
        this.connect();
    }

    connect() {
        if (this.manualClose) return;

        const socket = new WebSocket(this.url);
        this.ws = socket;

        socket.onopen = () => {
            console.info("✅ WebSocket 已连接");
            socket.send("hi");
            this.syncRegistry(socket);

            if (this.keepAliveTimer) clearInterval(this.keepAliveTimer);
            this.keepAliveTimer = setInterval(() => {
                if (socket.readyState === WebSocket.OPEN) {
                    socket.send("hi");
                }
            }, 10000);
        };

        socket.onmessage = (event) => {
            if (event.data === "hi") return;
            this.onmessageCallback(event, socket);
        };

        socket.onclose = (event) => {
            console.warn("⚠️ WebSocket 已关闭：", event);
            if (this.keepAliveTimer) {
                clearInterval(this.keepAliveTimer);
                this.keepAliveTimer = null;
            }
            if (this.ws === socket) this.ws = null;

            if (!this.manualClose) {
                this.reconnectTimer = setTimeout(() => this.connect(), 500);
            }
        };

        socket.onerror = (error) => {
            console.error("❌ WebSocket 出错：", error);
        };
    }

    /** 同步 API 名称和类型；不向服务端发送函数实现或闭包数据。 */
    syncRegistry(socket = this.ws) {
        if (!socket || socket.readyState !== WebSocket.OPEN) return;

        const registry = Array.from(registeredApis.values(), ({ name, kind }) => ({ name, kind }));
        socket.send(JSON.stringify({ rpc_action: "registry_sync", registry }));
    }

    /** 执行服务端转发的任务，并始终按 task_id 回传结果。 */
    async onmessageCallback(event, socket = this.ws) {
        let task;
        try {
            task = JSON.parse(event.data);
        } catch (error) {
            console.error("❌ 无法解析服务端任务：", error);
            return;
        }

        // API 目录确认消息属于控制消息，不是 RPC 任务。
        if (task.rpc_action === "registry_synced") return;
        if (!task.task_id) {
            console.warn("⚠️ 忽略缺少 task_id 的消息：", task);
            return;
        }

        try {
            let result;
            if (task.rpc_action === "call" || task.rpc_action === "get") {
                result = await this.executeRegisteredApi(task);
            } else {
                // 兼容旧版 types 自定义分支。
                result = this.executeLegacyTask(task);
            }
            this.sendTaskResponse(socket, { task_id: task.task_id, result });
        } catch (error) {
            console.error("❌ RPC 执行失败：", error);
            this.sendTaskResponse(socket, {
                task_id: task.task_id,
                error: {
                    name: error?.name || "Error",
                    message: error?.message || String(error),
                },
            });
        }
    }

    /** 只向仍处于连接状态的套接字返回任务结果。 */
    sendTaskResponse(socket, response) {
        if (!socket || socket.readyState !== WebSocket.OPEN) return;
        try {
            socket.send(JSON.stringify(response));
        } catch (error) {
            console.error("❌ RPC 结果发送失败：", error);
        }
    }

    /** 根据 API 目录读取动态参数，或以任意参数个数调用已暴露方法。 */
    async executeRegisteredApi(task) {
        const { rpc_action: action, name } = task;
        const api = registeredApis.get(name);
        if (!api) throw new Error(`API is not registered: ${name}`);

        if (action === "get") {
            if (api.kind !== "parameter") {
                throw new TypeError(`「${name}」是方法，不能作为参数读取`);
            }
            if (api.isExpression) return await api.resolveValue();
            if (typeof api.value === "function") return await api.value.call(globalThis);
            return api.value;
        }

        if (api.kind !== "method") {
            throw new TypeError(`「${name}」是参数，不能作为方法调用`);
        }

        const args = task.args ?? [];
        if (!Array.isArray(args)) {
            throw new TypeError("方法参数 args 必须是数组");
        }

        const method = api.isExpression ? api.resolveValue() : api.value;
        if (typeof method !== "function") {
            throw new TypeError(`「${name}」当前解析结果不是可调用方法`);
        }
        return await method.apply(globalThis, args);
    }

    /** 保留旧项目按 types 分发的逻辑，便于渐进迁移。 */
    executeLegacyTask(task) {
        let result = null;
        if (task.types === "X-Bogus") {
            result = yn(task.i, task.t);
        } else if (task.types === "X-Gnarly") {
            result = bn(task.i, task.t);
        } else if (task.types === "sign") {
            result = Qd(`mark=LP&version=1.0&expire_time=${parseInt(Date.now() / 1000, 10)}`);
        }
        return result;
    }

    close() {
        this.manualClose = true;
        activeClients.delete(this);
        if (this.keepAliveTimer) clearInterval(this.keepAliveTimer);
        if (this.reconnectTimer) clearTimeout(this.reconnectTimer);
        this.keepAliveTimer = null;
        this.reconnectTimer = null;
        if (this.ws && this.ws.readyState < WebSocket.CLOSING) this.ws.close();
        this.ws = null;
    }
}

// 暴露全局 register API，供页面脚本和 DevTools 暂停调用帧使用。
window.WebSocketClient = WebSocketClient;
window.register = register;