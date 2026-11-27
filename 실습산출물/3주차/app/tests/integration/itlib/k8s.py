"""kubectl 도우미 — 로그 읽기, 되돌릴 수 있는 장애 주입(scale·set env·ConfigMap 교체·스텁 파드), 임시 port-forward.

규칙: 데이터를 지우는 명령(delete pvc·namespace, 인덱스·컬렉션 삭제 등)은 쓰지 않는다. 장애 주입은 모두 컨텍스트 관리자이고
finally 에서 원복한 뒤 Ready 를 기다린다. 원복이 실패하면 테스트 결과와 별개로 RuntimeError 를 올려 눈에 띄게 한다.
kubectl 출력은 테스트 기록에 그대로 넣지 않는다(Secret 값이 섞일 수 있는 명령은 쓰지 않는다, R-3).
"""
from __future__ import annotations

import json
import socket
import subprocess
import tempfile
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path


class KubeError(RuntimeError):
    pass


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def rfc3339(t: datetime) -> str:
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


class Kube:
    def __init__(self, kubectl: str = "kubectl", context: str = ""):
        self.kubectl = kubectl
        self.context = context

    # ------------------------------------------------------------------ 기본
    def _base(self) -> list[str]:
        return [self.kubectl, *(["--context", self.context] if self.context else [])]

    def run(self, *args: str, timeout: float = 60, check: bool = True, stdin: str | None = None) -> subprocess.CompletedProcess:
        try:
            p = subprocess.run([*self._base(), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, input=stdin)
        except subprocess.TimeoutExpired as e:
            raise KubeError(f"kubectl {' '.join(args[:4])} 시간 초과({timeout}s)") from e
        if check and p.returncode != 0:
            raise KubeError(f"kubectl {' '.join(args[:4])} 실패(exit {p.returncode}): {p.stderr.strip()[:300]}")
        return p

    def reachable(self) -> tuple[bool, str]:
        try:
            p = self.run("get", "namespace", "app", "-o", "name", timeout=15, check=False)
        except (KubeError, FileNotFoundError) as e:
            return False, str(e)
        return p.returncode == 0, (p.stderr.strip()[:300] or p.stdout.strip())

    # ------------------------------------------------------------------ 로그
    def logs(self, ns: str, app: str, since: datetime) -> list[str]:
        """라벨 app=<app> 파드 전체 로그(since 이후). 셀렉터 사용 시 기본 tail 10 이므로 --tail=-1."""
        p = self.run("logs", "-n", ns, "-l", f"app={app}", f"--since-time={rfc3339(since - timedelta(seconds=2))}",
                     "--tail=-1", "--all-containers=true", "--max-log-requests=10", "--prefix=false", timeout=60, check=False)
        if p.returncode != 0:
            raise KubeError(f"kubectl logs {ns}/{app} 실패: {p.stderr.strip()[:300]}")
        return p.stdout.splitlines()

    def json_logs(self, ns: str, app: str, since: datetime) -> list[dict]:
        out = []
        for line in self.logs(ns, app, since):
            s = line.strip()
            if not s.startswith("{"):
                continue
            try:
                obj = json.loads(s)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                out.append(obj)
        return out

    # ------------------------------------------------------------------ 상태
    def replicas(self, kind: str, name: str, ns: str) -> int:
        p = self.run("get", kind, name, "-n", ns, "-o", "jsonpath={.spec.replicas}")
        return int(p.stdout.strip() or 0)

    def scale(self, kind: str, name: str, ns: str, n: int) -> None:
        self.run("scale", f"{kind}/{name}", "-n", ns, f"--replicas={n}")

    def pods(self, ns: str, app: str) -> list[dict]:
        p = self.run("get", "pods", "-n", ns, "-l", f"app={app}", "-o", "json")
        return json.loads(p.stdout).get("items", [])

    def wait_gone(self, ns: str, app: str, timeout: float = 180) -> float:
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            if not self.pods(ns, app):
                return time.monotonic() - t0
            time.sleep(2)
        raise KubeError(f"{ns}/{app} 파드가 {timeout}s 안에 사라지지 않음")

    def wait_ready(self, ns: str, app: str, timeout: float = 300) -> float:
        """라벨 app=<app> 파드가 1개 이상 있고 모두 Ready 가 될 때까지(걸린 초)."""
        t0 = time.monotonic()
        while time.monotonic() - t0 < timeout:
            items = [p for p in self.pods(ns, app) if not p["metadata"].get("deletionTimestamp")]
            if items and all(any(c.get("type") == "Ready" and c.get("status") == "True"
                                 for c in p.get("status", {}).get("conditions", [])) for p in items):
                return time.monotonic() - t0
            time.sleep(2)
        raise KubeError(f"{ns}/{app} 파드가 {timeout}s 안에 Ready 가 아님")

    def rollout_status(self, kind: str, name: str, ns: str, timeout: int = 300) -> None:
        self.run("rollout", "status", f"{kind}/{name}", "-n", ns, f"--timeout={timeout}s", timeout=timeout + 30)

    def ready_status(self, ns: str, app: str) -> list[bool]:
        return [any(c.get("type") == "Ready" and c.get("status") == "True" for c in p.get("status", {}).get("conditions", []))
                for p in self.pods(ns, app)]

    # ------------------------------------------------------------------ 장애 주입(원복 보장)
    @contextmanager
    def scaled_to_zero(self, targets: list[tuple[str, str, str, str]]):
        """targets = [(kind, name, ns, app 라벨)]. 0 레플리카로 줄이고 파드가 사라질 때까지 기다린 뒤 yield.
        finally: 원래 레플리카로 되돌리고 rollout status + Ready 대기. PVC·데이터는 건드리지 않는다."""
        original: list[tuple[str, str, str, str, int]] = []
        try:
            for kind, name, ns, app in targets:
                n = self.replicas(kind, name, ns)
                original.append((kind, name, ns, app, n))
                self.scale(kind, name, ns, 0)
            for kind, name, ns, app in targets:
                self.wait_gone(ns, app)
            yield
        finally:
            errs = []
            for kind, name, ns, app, n in original:
                try:
                    self.scale(kind, name, ns, max(n, 1))
                except KubeError as e:
                    errs.append(str(e))
            for kind, name, ns, app, n in original:
                try:
                    self.rollout_status(kind, name, ns, timeout=420)
                    self.wait_ready(ns, app, timeout=300)
                except KubeError as e:
                    errs.append(str(e))
            if errs:
                raise KubeError("원복 실패 — 수동 확인 필요: " + " | ".join(errs))

    @contextmanager
    def env_override(self, deploy: str, ns: str, name: str, value: str, app: str):
        """Deployment 첫 컨테이너의 평문 환경 변수 하나를 바꾸고(rollout) finally 에서 원래 값으로 되돌린다.
        Secret 참조(valueFrom) 변수는 다루지 않는다."""
        p = self.run("get", "deploy", deploy, "-n", ns, "-o", "jsonpath={.spec.template.spec.containers[0].env}")
        env = json.loads(p.stdout or "[]")
        cur = next((e for e in env if e.get("name") == name), None)
        if cur is None or "value" not in cur:
            raise KubeError(f"{deploy} 에 평문 환경 변수 {name} 가 없음")
        original = cur["value"]
        try:
            self.run("set", "env", f"deploy/{deploy}", "-n", ns, f"{name}={value}")
            self.rollout_status("deploy", deploy, ns)
            self.wait_ready(ns, app)
            yield original
        finally:
            self.run("set", "env", f"deploy/{deploy}", "-n", ns, f"{name}={original}")
            self.rollout_status("deploy", deploy, ns)
            self.wait_ready(ns, app)

    def _apply_configmap(self, name: str, ns: str, key: str, text: str) -> None:
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / key
            f.write_bytes(text.encode("utf-8"))
            y = self.run("create", "configmap", name, f"--from-file={key}={f}", "-n", ns, "--dry-run=client", "-o", "yaml")
            self.run("apply", "-f", "-", stdin=y.stdout)

    @contextmanager
    def configmap_override(self, name: str, ns: str, key: str, transform, deploy: str, app: str):
        """ConfigMap 의 key 내용을 transform(원문)→새 문자열로 바꾸고 Deployment 재시작. finally 에서 원문으로 되돌리고 재시작."""
        p = self.run("get", "configmap", name, "-n", ns, "-o", "json")
        original = json.loads(p.stdout)["data"][key]
        try:
            self._apply_configmap(name, ns, key, transform(original))
            self.run("rollout", "restart", f"deploy/{deploy}", "-n", ns)
            self.rollout_status("deploy", deploy, ns)
            self.wait_ready(ns, app)
            yield original
        finally:
            self._apply_configmap(name, ns, key, original)
            self.run("rollout", "restart", f"deploy/{deploy}", "-n", ns)
            self.rollout_status("deploy", deploy, ns)
            self.wait_ready(ns, app)

    @contextmanager
    def slow_http_stub(self, name: str, ns: str, image: str, port: int, delay_s: int):
        """GET 은 즉시 200(헬스 체크 통과), POST 는 delay_s 초 뒤 응답하는 지연 스텁 파드+서비스(이 테스트가 만든 것만 지운다)."""
        code = ("import http.server,time\n"
                "class H(http.server.BaseHTTPRequestHandler):\n"
                "  def _ok(s,b=b'{}'):\n"
                "    s.send_response(200);s.send_header('Content-Type','application/json');"
                "s.send_header('Content-Length',str(len(b)));s.end_headers();s.wfile.write(b)\n"
                "  def do_GET(s): s._ok()\n"
                f"  def do_POST(s): time.sleep({delay_s}); s._ok()\n"
                "  def log_message(s,*a): pass\n"
                f"http.server.ThreadingHTTPServer(('',{port}),H).serve_forever()\n")
        try:
            self.run("run", name, "-n", ns, f"--image={image}", "--image-pull-policy=IfNotPresent", "--restart=Never",
                     f"--labels=app={name}", f"--port={port}", "--command", "--", "python", "-c", code)
            self.run("expose", "pod", name, "-n", ns, f"--port={port}", f"--target-port={port}")
            self.wait_ready(ns, name, timeout=120)
            yield f"http://{name}.{ns}.svc.cluster.local:{port}"
        finally:
            self.run("delete", "service", name, "-n", ns, "--ignore-not-found", check=False)
            self.run("delete", "pod", name, "-n", ns, "--ignore-not-found", "--wait=false", check=False)

    # ------------------------------------------------------------------ 임시 port-forward
    @contextmanager
    def port_forward(self, ns: str, svc: str, remote: int, wait_s: float = 30):
        """장애 주입·재시작으로 test-all.ps1 의 port-forward 가 끊긴 뒤에도 쓸 수 있는 임시 port-forward."""
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        proc = subprocess.Popen([*self._base(), "-n", ns, "port-forward", f"svc/{svc}", f"{port}:{remote}"],
                                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            t0 = time.monotonic()
            while True:
                if proc.poll() is not None:
                    raise KubeError(f"port-forward {ns}/{svc} 종료(exit {proc.returncode})")
                try:
                    with socket.create_connection(("127.0.0.1", port), timeout=1):
                        break
                except OSError:
                    if time.monotonic() - t0 > wait_s:
                        raise KubeError(f"port-forward {ns}/{svc} {wait_s}s 안에 준비 안 됨") from None
                    time.sleep(0.5)
            yield f"http://127.0.0.1:{port}"
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


APP_SERVICES = {  # app 라벨 → (네임스페이스, 서비스 포트) — app/platform/k8s/base/app/*.yaml, litellm.yaml
    "api-gateway": ("app", 8080), "chat-service": ("app", 8081), "catalog-service": ("app", 8082),
    "agent-orchestrator": ("app", 8090), "retrieval-service": ("app", 8091), "web": ("app", 80),
    "ai-gateway": ("ai", 4000),
}
