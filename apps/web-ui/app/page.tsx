"use client";

import { useState } from "react";

type Message = { role: "user" | "assistant"; content: string };

export default function ChatPage() {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [pending, setPending] = useState(false);

  async function send() {
    if (!input.trim() || pending) return;
    const userMessage: Message = { role: "user", content: input };
    setMessages((m) => [...m, userMessage]);
    setInput("");
    setPending(true);

    try {
      const res = await fetch("/api/chat", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ message: userMessage.content }),
      });
      const data = await res.json();
      setMessages((m) => [...m, { role: "assistant", content: data.reply ?? "(üres)" }]);
    } catch (err) {
      setMessages((m) => [
        ...m,
        { role: "assistant", content: `[hiba] ${(err as Error).message}` },
      ]);
    } finally {
      setPending(false);
    }
  }

  return (
    <main>
      <h1>PTX AI Orchestrator</h1>
      <p style={{ color: "#666" }}>
        Scaffold demo — próbáld ki: <code>ping üzenet hello</code>
      </p>

      <div
        style={{
          border: "1px solid #ddd",
          borderRadius: 8,
          padding: "1rem",
          minHeight: 300,
          marginBottom: "1rem",
          display: "flex",
          flexDirection: "column",
          gap: "0.75rem",
        }}
      >
        {messages.length === 0 && (
          <div style={{ color: "#999" }}>Még nincs üzenet.</div>
        )}
        {messages.map((m, i) => (
          <div key={i}>
            <strong>{m.role === "user" ? "Te" : "Ágens"}:</strong>
            <pre
              style={{
                whiteSpace: "pre-wrap",
                margin: "0.25rem 0 0",
                fontFamily: "inherit",
              }}
            >
              {m.content}
            </pre>
          </div>
        ))}
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          send();
        }}
        style={{ display: "flex", gap: "0.5rem" }}
      >
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          placeholder="Írj üzenetet..."
          disabled={pending}
          style={{ flex: 1, padding: "0.5rem", fontSize: "1rem" }}
        />
        <button
          type="submit"
          disabled={pending || !input.trim()}
          style={{ padding: "0.5rem 1rem", fontSize: "1rem" }}
        >
          {pending ? "..." : "Küldés"}
        </button>
      </form>
    </main>
  );
}
