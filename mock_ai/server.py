"""Tiny HTTP mock of the AI service contract. Standard library only, no model inside.

    python -m mock_ai.server   # listens on :8001
"""

import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

MODEL_VERSION = "mock-1"


def evaluate(payload: dict) -> dict:
    """Deterministic rule-based answer in the shape the API expects."""
    score = 0.3 + min(payload.get("activity_count", 0), 10) * 0.03
    if payload.get("business_domain"):
        score += 0.3
    score = round(min(score, 1.0), 2)
    if score >= 0.6:
        recommendation = "transfer_to_sales"
    elif score >= 0.4:
        recommendation = "nurture"
    else:
        recommendation = "wait"
    return {
        "score": score,
        "recommendation": recommendation,
        "reason": "Mock score from activity count and business domain",
        "model_version": MODEL_VERSION,
        "confidence": 0.5,
    }


class Handler(BaseHTTPRequestHandler):
    def _reply(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self) -> None:
        if self.path == "/api/health":
            self._reply(200, {"status": "ok"})
        else:
            self._reply(404, {"detail": "not found"})

    def do_POST(self) -> None:
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.path == "/api/evaluate":
            self._reply(200, evaluate(json.loads(raw)))
        elif self.path == "/api/retrain":
            self._reply(200, {"message": "Mock retrain accepted", "model_version": MODEL_VERSION})
        else:
            self._reply(404, {"detail": "not found"})


def main() -> None:
    ThreadingHTTPServer(("0.0.0.0", 8001), Handler).serve_forever()


if __name__ == "__main__":
    main()
