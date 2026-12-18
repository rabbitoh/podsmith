"""Minimal ComfyUI HTTP client: upload inputs, queue an API-format prompt, wait for it, download outputs.

Endpoints used (ComfyUI server routes): ``GET /system_stats``, ``GET /object_info/{node}``, ``POST /upload/image``
(accepts any file and stores it in the input folder), ``POST /prompt``, ``GET /history/{id}``, ``GET /view``,
``POST /interrupt``, ``POST /queue`` (delete) and ``POST /free`` (unload models so Podsmith's engines get the GPU back).
"""

from __future__ import annotations

import contextlib
import logging
import time
import uuid
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx

from ..errors import PodsmithError

log = logging.getLogger("podsmith.video.comfy")
DEFAULT_URL = "http://127.0.0.1:8188"


def normalize_url(url: str | None) -> str:
    u = (url or "").strip().rstrip("/") or DEFAULT_URL
    if "://" not in u:
        u = "http://" + u
    return u


class ComfyClient:
    def __init__(self, url: str | None, transport: httpx.BaseTransport | None = None, timeout: float = 30):
        self.url = normalize_url(url)
        self.client_id = uuid.uuid4().hex
        self.http = httpx.Client(base_url=self.url, timeout=timeout, transport=transport)

    def close(self) -> None:
        self.http.close()

    def _req(self, method: str, path: str, **kw: Any) -> httpx.Response:
        try:
            r = self.http.request(method, path, **kw)
        except (httpx.ConnectError, httpx.ConnectTimeout) as e:
            raise PodsmithError("COMFY_UNREACHABLE", f"ComfyUI is not running at {self.url}. Start ComfyUI and retry.",
                                502) from e
        except httpx.HTTPError as e:
            raise PodsmithError("COMFY_ERROR", f"ComfyUI request failed: {e}", 502) from e
        if r.status_code >= 400:
            raise PodsmithError("COMFY_ERROR", f"ComfyUI error {r.status_code}: {r.text[:500]}", 502)
        return r

    # ---- inspection --------------------------------------------------------------------------

    def system_stats(self) -> dict[str, Any]:
        return self._req("GET", "/system_stats").json()

    def options(self, node: str, input_name: str) -> list[str]:
        """Choices a loader node offers (e.g. checkpoints on disk); [] if the node is missing."""
        info = self._req("GET", f"/object_info/{node}").json().get(node)
        if not info:
            return []
        spec = (info["input"].get("required") or {}).get(input_name) or (info["input"].get("optional") or {}).get(input_name)
        if not spec:
            return []
        if isinstance(spec[0], list):
            return [str(x) for x in spec[0]]
        return [str(x) for x in (spec[1] or {}).get("options", [])] if len(spec) > 1 else []

    def has_nodes(self, names: list[str]) -> list[str]:
        """Return the node types from ``names`` that this server does not have."""
        missing = []
        for n in names:
            if not self._req("GET", f"/object_info/{n}").json().get(n):
                missing.append(n)
        return missing

    # ---- running -----------------------------------------------------------------------------

    def upload(self, path: Path, name: str) -> str:
        """Upload a file into ComfyUI's input folder under ``name`` (overwriting); returns the name to reference."""
        with open(path, "rb") as f:
            r = self._req("POST", "/upload/image", files={"image": (name, f, "application/octet-stream")},
                          data={"overwrite": "true", "type": "input"})
        res = r.json()
        return f"{res['subfolder']}/{res['name']}" if res.get("subfolder") else res["name"]

    def queue(self, prompt: dict[str, Any]) -> str:
        try:
            r = self.http.post("/prompt", json={"prompt": prompt, "client_id": self.client_id})
        except httpx.HTTPError as e:
            raise PodsmithError("COMFY_UNREACHABLE", f"ComfyUI is not running at {self.url}. Start ComfyUI and retry.",
                                502) from e
        if r.status_code >= 400:
            raise PodsmithError("COMFY_REJECTED", f"ComfyUI rejected the workflow: {_node_errors(r)}", 502)
        return str(r.json()["prompt_id"])

    def wait(self, prompt_id: str, check: Callable[[], None] | None = None, poll_s: float = 1.5,
             timeout_s: float = 3 * 3600) -> dict[str, Any]:
        """Poll history until the prompt finishes. ``check`` may raise (cancellation); we then interrupt ComfyUI."""
        t0 = time.time()
        while True:
            try:
                if check:
                    check()
            except BaseException:
                self.cancel(prompt_id)
                raise
            hist = self._req("GET", f"/history/{prompt_id}").json().get(prompt_id)
            if hist:
                status = hist.get("status") or {}
                if status.get("status_str") == "error" or (status.get("completed") is False and status.get("messages")
                                                           and any(m[0] == "execution_error" for m in status["messages"])):
                    raise PodsmithError("COMFY_FAILED", f"ComfyUI failed: {_exec_error(status)}", 502)
                if status.get("completed", True):
                    return hist
            if time.time() - t0 > timeout_s:
                self.cancel(prompt_id)
                raise PodsmithError("COMFY_TIMEOUT", "ComfyUI took too long on one chunk", 504)
            time.sleep(poll_s)

    def cancel(self, prompt_id: str) -> None:
        for path, body in (("/queue", {"delete": [prompt_id]}), ("/interrupt", {"prompt_id": prompt_id})):
            with contextlib.suppress(httpx.HTTPError):
                self.http.post(path, json=body)

    def download(self, ref: dict[str, Any], dst: Path) -> Path:
        params = {"filename": ref["filename"], "subfolder": ref.get("subfolder", ""), "type": ref.get("type", "output")}
        tmp = dst.with_name(dst.name + ".part")
        with self.http.stream("GET", "/view", params=params) as r:
            if r.status_code >= 400:
                raise PodsmithError("COMFY_ERROR", f"Could not download {ref['filename']} from ComfyUI", 502)
            with open(tmp, "wb") as f:
                for chunk in r.iter_bytes():
                    f.write(chunk)
        tmp.replace(dst)
        return dst

    def output_dir(self) -> Path | None:
        """ComfyUI's output folder when ComfyUI runs on this PC and says where it is (``--output-directory`` or
        ``--base-directory`` in ``system_stats``' argv, which Comfy Desktop always passes); otherwise None."""
        if httpx.URL(self.url).host not in ("127.0.0.1", "localhost", "::1"):
            return None
        try:
            argv = [str(a) for a in (self.system_stats().get("system") or {}).get("argv") or []]
        except PodsmithError:
            return None
        for flag, sub in (("--output-directory", ""), ("--base-directory", "output")):
            if flag in argv[:-1]:
                folder = Path(argv[argv.index(flag) + 1]) / sub
                return folder if folder.is_dir() else None
        return None

    def remove_output(self, ref: dict[str, Any]) -> None:
        """Delete a file a SaveVideo node wrote to ComfyUI's output folder, once Podsmith has its own copy.
        ComfyUI has no route for this, so it only works when ComfyUI runs on this PC; otherwise the file stays."""
        if ref.get("type", "output") != "output":
            return  # temp files: ComfyUI clears them itself on restart
        if not hasattr(self, "_output_dir"):
            self._output_dir = self.output_dir()
        if self._output_dir is None:
            return
        root = self._output_dir.resolve()
        path = (root / ref.get("subfolder", "") / ref["filename"]).resolve()
        if path.is_relative_to(root) and path.is_file():
            with contextlib.suppress(OSError):
                path.unlink()

    def free(self) -> None:
        """Ask ComfyUI to unload its models so Podsmith's speech engines can use the GPU again."""
        try:
            self.http.post("/free", json={"unload_models": True, "free_memory": True})
        except httpx.HTTPError:
            log.info("ComfyUI /free failed (ignored)")


def outputs_of(hist: dict[str, Any], node_id: str, key: str) -> list[dict[str, Any]]:
    return list(((hist.get("outputs") or {}).get(node_id) or {}).get(key) or [])


def _node_errors(r: httpx.Response) -> str:
    try:
        body = r.json()
    except ValueError:
        return r.text[:400]
    parts = [str((body.get("error") or {}).get("message") or "")]
    for nid, ne in (body.get("node_errors") or {}).items():
        for err in ne.get("errors", []):
            parts.append(f"{ne.get('class_type', nid)}: {err.get('message')} ({err.get('details', '')})")
    return "; ".join(p for p in parts if p)[:800]


def _exec_error(status: dict[str, Any]) -> str:
    for kind, data in status.get("messages") or []:
        if kind == "execution_error":
            msg = f"{data.get('node_type', '')}: {data.get('exception_message', '')}".strip()
            if "out of memory" in msg.lower() or "allocation" in msg.lower():
                msg += " — close other GPU apps or pick a smaller video size"
            return msg[:600]
    return "unknown error"
