"""Optional: publish a generated project to a Power BI workspace with the Fabric REST API.

Off unless POWERBI_ACCESS_TOKEN is set. The token is only read from the environment, sent
only to api.fabric.microsoft.com, and never stored or logged. Nothing is uploaded before the
user picked a workspace in which their account may create content.
"""
from __future__ import annotations

import base64
import json
import os
import time
from pathlib import Path

import requests

API = "https://api.fabric.microsoft.com/v1"
CAN_PUBLISH = "Admin,Member,Contributor"


class PublishError(Exception):
    pass


def token() -> str | None:
    return os.getenv("POWERBI_ACCESS_TOKEN", "").strip() or None


class FabricClient:
    def __init__(self, access_token: str, session: requests.Session | None = None, sleep=time.sleep):
        self._http = session or requests.Session()
        self._head = {"Authorization": f"Bearer {access_token}"}
        self._sleep = sleep

    def _call(self, method: str, url: str, **kw) -> requests.Response:
        if not url.startswith(API + "/"):
            raise PublishError("Power BI answered with an unexpected address, so the request was stopped.")
        try:
            r = self._http.request(method, url, headers=self._head, timeout=60, allow_redirects=False, **kw)
        except requests.RequestException as exc:
            raise PublishError("Power BI could not be reached. Check your internet connection.") from exc
        if r.status_code == 401:
            raise PublishError("The access token was refused or has expired. Get a new one and restart the app.")
        if r.status_code == 403:
            raise PublishError("Your account does not have permission for this. Ask the workspace admin for the Contributor role.")
        if r.status_code >= 400:
            try:
                e = r.json()
                text = f"{e.get('errorCode', '')} {e.get('message', '')}".strip()
            except ValueError:
                text = ""
            raise PublishError(f"Power BI refused the request ({r.status_code}). {text[:300]}")
        return r

    def workspaces(self) -> list[dict]:
        """Workspaces in which the signed-in account may create content."""
        out, url, params = [], f"{API}/workspaces", {"roles": CAN_PUBLISH}
        while url:
            r = self._call("GET", url, params=params).json()
            out += [{"id": w["id"], "name": w.get("displayName", w["id"])} for w in r.get("value", []) if w.get("type") != "Personal"]
            url, params = r.get("continuationUri"), None
        return out

    def _finish(self, r: requests.Response) -> dict:
        """Wait for a long-running operation and return the created item."""
        if r.status_code != 202:
            return r.json()
        op = r.headers.get("x-ms-operation-id")
        if not op:
            raise PublishError("Power BI accepted the upload but gave no status to follow. Check the workspace.")
        wait = int(r.headers.get("Retry-After", 5))
        for _ in range(40):
            self._sleep(min(wait, 20))
            s = self._call("GET", f"{API}/operations/{op}")
            state = s.json().get("status")
            if state == "Succeeded":
                return self._call("GET", f"{API}/operations/{op}/result").json()
            if state == "Failed":
                msg = (s.json().get("error") or {}).get("message", "no reason given")
                raise PublishError(f"Power BI could not create the item: {msg[:300]}")
            wait = int(s.headers.get("Retry-After", 5))
        raise PublishError("Power BI is still working on the upload. Check the workspace in a few minutes.")

    def publish(self, folder: Path, name: str, workspace_id: str) -> str:
        """Create the semantic model and the report. Returns the report's web address."""
        model_dir, report_dir = folder / f"{name}.SemanticModel", folder / f"{name}.Report"
        if any((folder / "data").glob("*.csv")) if (folder / "data").exists() else False:
            raise PublishError("This project reads a CSV file on your PC, which Power BI online cannot reach. Export it with embedded data first.")
        model = self._finish(self._call("POST", f"{API}/workspaces/{workspace_id}/semanticModels",
                                        json={"displayName": name, "definition": {"parts": _parts(model_dir)}}))
        pbir = json.loads((report_dir / "definition.pbir").read_text("utf-8"))
        pbir["datasetReference"] = {"byConnection": {"connectionString": f"semanticmodelid={model['id']}"}}
        try:
            report = self._finish(self._call("POST", f"{API}/workspaces/{workspace_id}/reports", json={
                "displayName": name, "definition": {"parts": _parts(report_dir, {"definition.pbir": json.dumps(pbir).encode()})}}))
        except PublishError as exc:
            raise PublishError(f"The semantic model '{name}' was created, but the report was not. {exc}") from exc
        return f"https://app.powerbi.com/groups/{workspace_id}/reports/{report['id']}"


def _parts(folder: Path, replace: dict[str, bytes] | None = None) -> list[dict]:
    out = []
    for p in sorted(folder.rglob("*")):
        if p.is_file():
            rel = p.relative_to(folder).as_posix()
            data = (replace or {}).get(rel) or p.read_bytes()
            out.append({"path": rel, "payload": base64.b64encode(data).decode(), "payloadType": "InlineBase64"})
    return out
