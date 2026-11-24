/* Shared same-origin browser bridge for Echo tool calls. */
(function (global) {
    "use strict";

    function compactPageSummary() {
        const nodes = Array.from(document.querySelectorAll(
            "main h1, main h2, main button, main a, main input, main select, main textarea, [role=main] h1, [role=main] button"
        )).slice(0, 100);
        return nodes.map((node) => ({
            tag: node.tagName.toLowerCase(),
            role: node.getAttribute("role") || "",
            label: (node.getAttribute("aria-label") || node.innerText || node.value || "").trim().slice(0, 120),
            id: node.id || "",
            name: node.getAttribute("name") || ""
        })).filter((item) => item.label || item.id || item.name);
    }

    function currentMode(mode) {
        return mode === "agent" ? "agent" : "chat";
    }

    function currentUserId() {
        try {
            let userId = global.localStorage.getItem("echo_user_id");
            if (!/^local:[a-f0-9]{32}$/i.test(userId || "")) {
                const bytes = new Uint8Array(16);
                if (global.crypto && global.crypto.getRandomValues) {
                    global.crypto.getRandomValues(bytes);
                } else {
                    for (let i = 0; i < bytes.length; i += 1) bytes[i] = Math.floor(Math.random() * 256);
                }
                userId = "local:" + Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
                global.localStorage.setItem("echo_user_id", userId);
            }
            return userId;
        } catch (error) {
            console.warn("Echo profile ID could not be persisted; using the local profile.", error);
            return "local_profile";
        }
    }

    function execute(call, mode) {
        if (!call || typeof call !== "object") return null;
        const operatingMode = currentMode(mode);
        if (operatingMode === "chat" && call.client_action !== "read_page_dom") {
            return {ok: false, error: "Page actions are disabled in Chat / Brainstorm mode."};
        }
        if (call.client_action === "navigate") {
            const target = new URL(call.route || "/", global.location.origin);
            if (target.origin !== global.location.origin) throw new Error("Cross-origin navigation is blocked.");
            global.location.assign(target.pathname + target.search + target.hash);
            return {ok: true, action: "navigate"};
        }
        if (call.client_action === "read_page_dom") return {ok: true, page: compactPageSummary()};
        if (call.client_action === "interact_element") {
            const element = document.querySelector(call.selector);
            if (!element) return {ok: false, error: "Element not found"};
            if (call.action === "click") element.click();
            else if (call.action === "type" && "value" in element) {
                element.value = call.value || "";
                element.dispatchEvent(new Event("input", {bubbles: true}));
                element.dispatchEvent(new Event("change", {bubbles: true}));
            } else if (call.action === "submit" && element.form) element.form.requestSubmit();
            else return {ok: false, error: "Unsupported action for element"};
            return {ok: true};
        }
        return null;
    }

    async function send(message, endpoint, sessionId, mode, persona) {
        const operatingMode = currentMode(mode);
        const response = await fetch(endpoint || "/api/echo/chat", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({
                message: message,
                session_id: sessionId || "browser",
                user_id: currentUserId(),
                mode: operatingMode,
                persona: persona || "echo",
                page_summary: compactPageSummary()
            })
        });
        if (!response.ok) throw new Error("Echo request failed: HTTP " + response.status);
        const data = await response.json();
        const results = [];
        let navigating = false;
        for (const call of data.tool_calls || []) {
            const result = execute(call, operatingMode);
            if (call.client_action === "navigate") navigating = true;
            else if (result) results.push({tool: call.tool, result: result});
        }
        if (results.length && !navigating) {
            return {
                data: await sendToolResults(endpoint, sessionId, results, operatingMode, persona),
                tool_results: results
            };
        }
        return {data: data, tool_results: results};
    }

    async function sendToolResults(endpoint, sessionId, results, mode, persona) {
        const response = await fetch(endpoint || "/api/echo/chat", {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify({
                session_id: sessionId || "browser",
                user_id: currentUserId(),
                mode: currentMode(mode),
                persona: persona || "echo",
                tool_results: results
            })
        });
        if (!response.ok) throw new Error("Echo tool follow-up failed: HTTP " + response.status);
        return response.json();
    }

    global.MasterChiefAIBridge = {
        send: send,
        sendToolResults: sendToolResults,
        execute: execute,
        readPage: compactPageSummary,
        getUserId: currentUserId
    };
})(window);
