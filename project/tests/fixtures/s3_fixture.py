"""Disposable, memory-only S3 subset for Compose. Never logs signed requests."""

import hashlib
import hmac
import re
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Lock
from urllib.parse import parse_qsl, quote, urlsplit

ACCESS = "fixture-s3-access"
SECRET = "fixture-s3-secret"
OBJECTS = {}
LOCK = Lock()


def signature(secret, message):
    return hmac.new(secret, message.encode(), hashlib.sha256).digest()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_args):
        pass

    def send(self, code, body=b"", headers=None):
        self.send_response(code)
        if self.headers.get("Origin") in ("http://127.0.0.1:3000", "http://localhost:3000"):
            self.send_header("Access-Control-Allow-Origin", self.headers["Origin"])
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "PUT, GET, HEAD")
            self.send_header("Access-Control-Allow-Headers", "content-type, if-none-match")
            self.send_header("Access-Control-Expose-Headers", "etag, x-amz-version-id")
        for name, value in (headers or {}).items():
            self.send_header(name, str(value))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def error(self, code, name):
        self.send(code, f"<Error><Code>{name}</Code></Error>".encode(), {"Content-Type": "application/xml"})

    def authorized(self):
        """Verify real SigV4 query and SDK header signatures using fixture-only keys."""
        path = urlsplit(self.path)
        query = dict(parse_qsl(path.query, keep_blank_values=True))
        try:
            presigned = "X-Amz-Signature" in query
            if presigned:
                credential = query["X-Amz-Credential"]
                signed_headers = query["X-Amz-SignedHeaders"]
                supplied = query.pop("X-Amz-Signature")
                date = query["X-Amz-Date"]
                age = (datetime.now(timezone.utc) - datetime.strptime(date, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)).total_seconds()
                if not -30 <= age <= min(int(query["X-Amz-Expires"]), 900):
                    return False
                payload = "UNSIGNED-PAYLOAD"
            else:
                auth = self.headers["Authorization"]
                if not auth.startswith("AWS4-HMAC-SHA256 "):
                    return False
                fields = dict(field.split("=", 1) for field in auth[17:].split(", "))
                credential, signed_headers, supplied = (fields[name] for name in ("Credential", "SignedHeaders", "Signature"))
                date = self.headers["X-Amz-Date"]
                payload = self.headers["X-Amz-Content-SHA256"]
            access, day, region, service, end = credential.split("/")
            if (access, region, service, end) != (ACCESS, "ap-south-1", "s3", "aws4_request"):
                return False
            canonical_query = "&".join(f"{quote(key, safe='-_.~')}={quote(value, safe='-_.~')}" for key, value in sorted(query.items()))
            headers = "".join(f"{name}:{' '.join(self.headers[name].split())}\n" for name in signed_headers.split(";"))
            canonical = "\n".join((self.command, path.path, canonical_query, headers, signed_headers, payload))
            scope = "/".join((day, region, service, end))
            message = "\n".join(("AWS4-HMAC-SHA256", date, scope, hashlib.sha256(canonical.encode()).hexdigest()))
            key = signature(signature(signature(signature(("AWS4" + SECRET).encode(), day), region), service), end)
            return hmac.compare_digest(signature(key, message).hex(), supplied)
        except (KeyError, ValueError, TypeError, AttributeError):
            return False

    def do_OPTIONS(self):
        self.send(204)

    def do_PUT(self):
        if not self.authorized() or self.headers.get("If-None-Match") != "*":
            return self.error(403, "AccessDenied")
        size = int(self.headers.get("Content-Length", "0"))
        if not 1 <= size <= 10_485_760:
            return self.error(413, "EntityTooLarge")
        data = self.rfile.read(size)
        key = urlsplit(self.path).path
        with LOCK:
            if key in OBJECTS:
                return self.error(412, "PreconditionFailed")
            OBJECTS[key] = (data, self.headers.get("Content-Type", ""))
        self.send(200, headers={"ETag": '"' + hashlib.sha256(data).hexdigest() + '"', "x-amz-version-id": "fixture-v1"})

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        if self.path == "/health":
            return self.send(200, b"ready")
        if not self.authorized():
            return self.error(403, "AccessDenied")
        path = urlsplit(self.path)
        with LOCK:
            obj = OBJECTS.get(path.path)
        if obj is None:
            return self.error(404, "NoSuchKey")
        data, mime = obj
        etag = '"' + hashlib.sha256(data).hexdigest() + '"'
        if self.headers.get("If-Match", etag) != etag:
            return self.error(412, "PreconditionFailed")
        version = dict(parse_qsl(path.query)).get("versionId", "fixture-v1")
        if version != "fixture-v1":
            return self.error(404, "NoSuchVersion")
        headers = {"Content-Type": mime, "ETag": etag, "x-amz-version-id": "fixture-v1", "Accept-Ranges": "bytes"}
        if self.command == "GET" and self.headers.get("Range"):
            match = re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers["Range"])
            if not match or int(match[1]) >= len(data):
                return self.error(416, "InvalidRange")
            start, end = int(match[1]), min(int(match[2]), len(data) - 1)
            headers["Content-Range"] = f"bytes {start}-{end}/{len(data)}"
            return self.send(206, data[start:end + 1], headers)
        self.send(200, data, headers)


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", 47122), Handler).serve_forever()
