"""Ephemeral localhost simulator. Does not use any third-party keys or accounts."""

import json
import pathlib
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, unquote, urlsplit

root = pathlib.Path(__file__).resolve().parents[1] / "fixtures"
book = json.loads((root / "workbook.json").read_text(encoding="utf-8"))


def table(ix):
    return [
        [str(next(iter(c["userEnteredValue"].values()))) for c in row["values"]]
        for row in book["sheets"][ix]["data"][0]["rowData"]
    ]


cases = table(0)
clients = table(1)
events = []
prefix = "/v4/spreadsheets/mock_sheet_0000000001/values/"
gmail = "/gmail/v1/users/me/messages"


class Mock(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, obj, status=200):
        data = json.dumps(obj).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def handle_call(self):
        if (
            self.headers.get("Origin")
            or self.headers.get("Authorization")
            or self.headers.get("Host") != "127.0.0.1:5696"
        ):
            return self.send_json({"error": "Use localhost and no credentials"}, 403)
        size = int(self.headers.get("Content-Length", 0))
        if size > 10240:
            return self.send_json({"error": "too large"}, 400)
        s = urlsplit(self.path)
        path = unquote(s.path)
        qs = parse_qs(s.query)
        item = json.loads(self.rfile.read(size)) if size > 0 else {}
        route = self.command + " " + path
        if path == "/result":
            return self.send_json(
                {
                    "events": events,
                    "cases": cases[1:],
                    "posts": events.count("POST /api/chat.postMessage"),
                }
            )
        events.append(route)
        print(route, flush=True)
        if route == "GET " + gmail:
            if qs.get("q") != ['in:drafts subject:"Relay Sandbox ACME m02 241227"']:
                return self.send_json({"error": "query"}, 400)
            return self.send_json({"messages": [{"id": "msg2"}]})
        if route == "GET " + gmail + "/msg2":
            return self.send_json(
                {
                    "labelIds": ["DRAFT"],
                    "snippet": "Correction for onboarding, we have 27 employees. Please confirm today.",
                    "payload": {
                        "headers": [
                            {"name": "Subject", "value": "Relay Sandbox ACME m02 241227"}
                        ]
                    },
                }
            )
        if route == "GET " + prefix + "Cases!A1:L":
            return self.send_json({"values": cases})
        if route == "GET " + prefix + "Clients!A1:C":
            return self.send_json({"values": clients})
        if route == "POST " + prefix + "Cases!A:L:append":
            row = item["values"][0]
            if (
                row[0:9]
                != [
                    "m02",
                    "t1",
                    "ACME",
                    "onboarding",
                    27,
                    24,
                    "count_mismatch",
                    "review",
                    "preview",
                ]
                or len(cases) != 1
                or qs.get("valueInputOption") != ["RAW"]
            ):
                return self.send_json({"error": "unexpected row"}, 400)
            cases.append([str(v) for v in row])
            return self.send_json(
                {"updates": {"updatedRows": 1, "updatedRange": "Cases!A2:L2"}}
            )
        if route == "GET " + prefix + "Cases!A2:K2" and len(cases) == 2:
            return self.send_json({"values": [cases[1][:11]]})
        if (
            route == "PUT " + prefix + "Cases!I2"
            and len(cases) == 2
            and cases[1][8] == "preview"
            and item["values"] == [["posting"]]
        ):
            cases[1][8] = "posting"
            return self.send_json({"updatedCells": 1, "updatedRows": 1})
        if route == "POST /api/chat.postMessage" and len(cases) == 2:
            if (
                cases[1][8] != "posting"
                or item.get("channel") != "C0000000001"
                or "ACME" not in item.get("text", "")
                or "@" in item.get("text", "")
                or events.count(route) > 1
            ):
                return self.send_json({"ok": False, "error": "invalid_mock_message"})
            return self.send_json({"ok": True, "channel": "C0000000001", "ts": "1000000.0001"})
        if (
            route == "PUT " + prefix + "Cases!I2:K2"
            and len(cases) == 2
            and cases[1][8] == "posting"
        ):
            cases[1][8:11] = item["values"][0]
            return self.send_json({"updatedCells": 3, "updatedRows": 1})
        return self.send_json({"error": "unexpected route or invalid state"}, 409)

    do_GET = handle_call
    do_POST = handle_call
    do_PUT = handle_call


if __name__ == "__main__":
    print("Serving synthetic data until stopped", flush=True)
    HTTPServer(("127.0.0.1", 5696), Mock).serve_forever()
