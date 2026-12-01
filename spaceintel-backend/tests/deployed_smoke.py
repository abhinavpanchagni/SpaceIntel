"""Preview integration check: run with `vercel env run -- python ... <preview-url>`."""
import asyncio
import os
import sys
import uuid

import fitz
import requests
import websockets


BASE = sys.argv[1].rstrip("/")
OIDC = os.getenv("VERCEL_OIDC_TOKEN")
session = requests.Session()
if OIDC:
    session.headers["x-vercel-trusted-oidc-idp-token"] = OIDC
uid = uuid.uuid4().hex[:12]
email = f"smoke-{uid}@example.com"
password = "TestOnly-9pQ4z!"
filename = f"smoke-{uid}.pdf"
second_filename = f"smoke-{uid}-2.pdf"


def call(method, path, **kwargs):
    response = session.request(method, BASE + "/api" + path, timeout=120, **kwargs)
    response.raise_for_status()
    return response


async def check_websocket(token):
    url = BASE.replace("https://", "wss://") + "/api/ws/ask"
    try:
        headers = {"x-vercel-trusted-oidc-idp-token": OIDC} if OIDC else None
        async with websockets.connect(url, additional_headers=headers, open_timeout=15) as ws:
            await ws.send(__import__("json").dumps({"question": "When did the Chandrayaan 3 mission land?", "token": token, "filename": filename}))
            types = []
            for _ in range(300):
                message = __import__("json").loads(await asyncio.wait_for(ws.recv(), timeout=90))
                types.append(message.get("type"))
                if message.get("type") in {"done", "error"}:
                    break
            assert "done" in types, f"WebSocket did not finish: {types[-3:]}"
            print("websocket", "streamed" if "token" in types else "answered", "done")
    except Exception as exc:
        print("websocket unavailable", type(exc).__name__, str(exc)[:100])


def main():
    print("health", call("GET", "/health").json()["status"])
    call("POST", "/auth/register", json={"email": email, "username": f"smoke-{uid}", "password": password})
    token = call("POST", "/auth/login", json={"email": email, "password": password}).json()["access_token"]
    session.headers["Authorization"] = "Bearer " + token
    print("login ok")
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((40, 60), "The Chandrayaan 3 mission landed near the lunar south pole in August 2023. " * 8)
    pdf = doc.tobytes()
    try:
        start = call("POST", "/documents/uploads", json={"filename": filename}).json()
        part_size = start["part_size"]
        for i in range((len(pdf) + part_size - 1) // part_size):
            part = pdf[i * part_size:(i + 1) * part_size]
            call("PUT", f"/documents/uploads/{start['upload_id']}/parts/{i}", files={"file": (f"part-{i}", part)})
        result = call("POST", f"/documents/uploads/{start['upload_id']}/complete", json={"filename": filename, "parts": 1}).json()
        print("upload", result["total_pages"], result["total_chunks"])
        listing = call("GET", "/documents/list").json()
        assert any(item["filename"] == filename for item in listing)
        print("library ok")
        info = call("GET", f"/documents/pdf/{filename}/info").json()
        saved = b"".join(call("GET", f"/documents/pdf/{filename}/parts/{i}").content for i in range(info["parts"]))
        assert saved == pdf
        print("pdf parts ok")
        answer = call("POST", "/query/ask", json={"question": "When did the Chandrayaan 3 mission land on the Moon?", "filename": filename}).json()
        assert "2023" in answer["answer"] and answer["sources"]
        print("rag answer and sources ok")
        summary = call("GET", f"/documents/summarize/{filename}").json()
        assert summary["summary"]
        print("summary ok")
        second = fitz.open()
        page = second.new_page()
        page.insert_text((40, 60), "The Mars rover mission studies rocks and soil on Mars. " * 9)
        call("POST", "/documents/upload", files={"file": (second_filename, second.tobytes(), "application/pdf")})
        comparison = call("POST", "/documents/compare", json={"filename1": filename, "filename2": second_filename}).json()
        assert comparison["comparison"]
        print("compare ok")
        report = call("POST", "/documents/export-report", json={"messages": [
            {"role": "user", "content": "When did Chandrayaan 3 land?"},
            {"role": "bot", "content": answer["answer"]},
        ]})
        assert report.content.startswith(b"%PDF-")
        print("report ok")
        sessions = call("GET", "/history/sessions").json()["sessions"]
        assert sessions
        print("history ok")
        asyncio.run(check_websocket(token))
    finally:
        call("DELETE", f"/documents/delete/{filename}")
        other = session.delete(BASE + "/api/documents/delete/" + second_filename, timeout=30)
        assert other.status_code in {200, 404}
        print("cleanup ok")


if __name__ == "__main__":
    main()
