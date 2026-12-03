"""本地 PostgreSQL 启停管理（Windows 可靠版）。

不直接使用 pgserver.get_server 的启动流程，原因：
1) 它把服务端日志放在 PGDATA/log，Windows 崩溃恢复执行目录 fsync 时会打开
   该文件并报 `could not open file "./log": sharing violation`；
2) pg_ctl 启动等待时间硬编码 10 秒，异常退出后的自动恢复可能超过 10 秒；
3) 每次在随机端口启动，导致 pg.uri / DATABASE_URL 对不上。

本脚本改为：
- 固定端口（默认 55432，可用 GWA_PG_PORT 覆盖，被其他进程占用时明确报错）；
- 服务端日志放到 backend/logs/postgres-server.log（PGDATA 之外）；
- pg_ctl -w -t 90，并对 shared memory error 487 等瞬时错误重试 3 次；
- 自动复用已在运行的实例、清理失效 postmaster.pid，并把实际端口写入 data/pg.uri。

运行：backend 目录下 python scripts/local_pg.py
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import unquote, urlparse

BACKEND_DIR = Path(__file__).resolve().parents[1]
DATA_DIR = BACKEND_DIR / "data"
# 允许通过环境变量覆盖，便于在临时目录做首次启动/异常恢复测试，不影响正式数据。
PGDATA_DIR = Path(os.getenv("GWA_PGDATA") or (DATA_DIR / "pgdata"))
URI_FILE = Path(os.getenv("GWA_PG_URI_FILE") or (DATA_DIR / "pg.uri"))
LOG_DIR = BACKEND_DIR / "logs"
SERVER_LOG = Path(os.getenv("GWA_PG_SERVER_LOG") or (LOG_DIR / "postgres-server.log"))
INITDB_LOG = LOG_DIR / "postgres-initdb.log"
CONSOLE_LOG = LOG_DIR / "postgres-console.log"

HOST = "127.0.0.1"
DEFAULT_PORT = 55432
START_TIMEOUT = int(os.getenv("GWA_PG_START_TIMEOUT", "90"))
MAX_ATTEMPTS = 3
LEGACY_LOG = PGDATA_DIR / "log"

# --check-uri 的退出码：供启动脚本区分“可复用”“端口被别的实例占用”“没人监听”。
PROBE_OURS = 0
PROBE_INVALID_URI = 2
PROBE_FOREIGN_INSTANCE = 3
PROBE_NO_LISTENER = 4
PROBE_UNKNOWN = 5
PROBE_CONNECT_TIMEOUT = 3


def _postgres_bin() -> Path:
    try:
        import pgserver
    except ImportError:
        raise SystemExit(
            "缺少 pgserver：请先执行 backend\\.venv\\Scripts\\python.exe -m pip install pgserver，\n"
            "或改用 Docker：docker compose up -d 并设置 DATABASE_URL。"
        )
    path = Path(pgserver.__file__).parent / "pginstall" / "bin"
    if not (path / "pg_ctl.exe").exists():
        raise SystemExit(f"pgserver 安装不完整，未找到 {path / 'pg_ctl.exe'}")
    return path


BIN_DIR = _postgres_bin()
PG_CTL = BIN_DIR / "pg_ctl.exe"
INITDB = BIN_DIR / "initdb.exe"
PG_ISREADY = BIN_DIR / "pg_isready.exe"


def _run(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    """不经过管道，避免 pg_ctl 在 Windows 上因 stdout/stderr 管道而挂起。"""
    return subprocess.run(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        timeout=timeout,
        check=False,
    )


def _read_pid_file() -> dict | None:
    path = PGDATA_DIR / "postmaster.pid"
    if not path.exists():
        return None
    try:
        lines = path.read_text(encoding="utf-8", errors="ignore").splitlines()
        if len(lines) < 4:
            return None
        return {
            "pid": int(lines[0].strip()),
            "port": int(lines[3].strip()),
            "status": lines[7].strip() if len(lines) > 7 else "",
        }
    except (ValueError, OSError):
        return None


def _pid_is_our_postgres(pid: int) -> bool:
    try:
        import psutil

        proc = psutil.Process(pid)
        if not proc.is_running():
            return False
        if proc.name().lower() not in {"postgres.exe", "postgres"}:
            return False
        cmdline = " ".join(proc.cmdline()).replace("\\", "/").lower()
        return str(PGDATA_DIR).replace("\\", "/").lower() in cmdline
    except Exception:
        return False


def _running_instance() -> dict | None:
    info = _read_pid_file()
    if info and _pid_is_our_postgres(info["pid"]):
        return info
    return None


def _clear_stale_pid() -> bool:
    info = _read_pid_file()
    pid_file = PGDATA_DIR / "postmaster.pid"
    if info is None:
        if not pid_file.exists():
            return False
        try:
            pid_file.unlink()
            return True
        except OSError:
            return False
    if _pid_is_our_postgres(info["pid"]):
        return False
    try:
        pid_file.unlink()
        return True
    except OSError:
        return False


def _port_in_use(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.3)
    try:
        sock.bind((HOST, port))
        return False
    except OSError:
        return True
    finally:
        sock.close()


def _tail_log(lines: int = 40) -> str:
    if not SERVER_LOG.exists():
        return "(服务端日志尚未生成)"
    try:
        content = SERVER_LOG.read_text(encoding="utf-8", errors="ignore").splitlines()
        return "\n".join(content[-lines:])
    except OSError as exc:
        return f"(读取日志失败: {exc})"


def _wait_ready(deadline: float, expected_port: int) -> dict | None:
    while time.time() < deadline:
        info = _running_instance()
        if info and info["status"] == "ready" and info["port"] == expected_port:
            return info
        time.sleep(0.5)
    return None


def _ensure_initialized() -> None:
    if (PGDATA_DIR / "PG_VERSION").exists():
        return
    PGDATA_DIR.parent.mkdir(parents=True, exist_ok=True)
    print("首次运行：正在初始化 PostgreSQL 数据目录…", flush=True)
    with INITDB_LOG.open("w", encoding="utf-8") as log:
        result = subprocess.run(
            [
                str(INITDB),
                "-D",
                str(PGDATA_DIR),
                "--auth=trust",
                "--auth-local=trust",
                "--encoding=utf8",
                "-U",
                "postgres",
            ],
            stdout=log,
            stderr=log,
            timeout=180,
            check=False,
        )
    if result.returncode != 0:
        print(f"initdb 失败，详情见 {INITDB_LOG}：\n{_tail_log()}", file=sys.stderr)
        raise SystemExit(1)


def _stop_instance(info: dict, grace: int = 30) -> None:
    print(f"正在停止 PostgreSQL（pid={info['pid']}）…", flush=True)
    _run(
        [str(PG_CTL), "-D", str(PGDATA_DIR), "-m", "fast", "-w", "-t", str(grace), "stop"],
        timeout=grace + 10,
    )
    deadline = time.time() + grace
    while time.time() < deadline and _pid_is_our_postgres(info["pid"]):
        time.sleep(0.5)
    if _pid_is_our_postgres(info["pid"]):
        try:
            import psutil

            proc = psutil.Process(info["pid"])
            proc.terminate()
            proc.wait(5)
            if proc.is_running():
                proc.kill()
        except Exception:
            pass


def _start(port: int) -> dict | None:
    _ensure_initialized()
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    # 旧版本把服务端日志放在 PGDATA/log，移动到外部避免崩溃恢复时的共享冲突。
    if LEGACY_LOG.exists():
        try:
            LEGACY_LOG.replace(LOG_DIR / "postgres-server-legacy.log")
        except OSError:
            pass

    for attempt in range(1, MAX_ATTEMPTS + 1):
        running = _running_instance()
        if running and running["status"] == "ready":
            return running
        if _clear_stale_pid():
            print("检测到失效的 postmaster.pid，已清理。", flush=True)

        print(f"启动 PostgreSQL（第 {attempt}/{MAX_ATTEMPTS} 次，端口 {port}）…", flush=True)
        result = _run(
            [
                str(PG_CTL),
                "-D",
                str(PGDATA_DIR),
                "-l",
                str(SERVER_LOG),
                "-w",
                "-t",
                str(START_TIMEOUT),
                "-o",
                f"-h {HOST} -p {port}",
                "start",
            ],
            timeout=START_TIMEOUT + 20,
        )

        deadline = time.time() + 30
        info = _wait_ready(deadline, port)
        if info:
            return info

        # pg_ctl 超时但服务端可能仍在恢复；继续等到 START_TIMEOUT。
        running = _wait_ready(time.time() + START_TIMEOUT, port)
        if running:
            return running

        print(f"启动失败（pg_ctl 退出码 {result.returncode}）。日志末行：", file=sys.stderr)
        print(_tail_log(), file=sys.stderr)
        if attempt < MAX_ATTEMPTS:
            print("2 秒后重试…", flush=True)
            time.sleep(2)

    return None


def _write_uri(info: dict) -> str:
    uri = f"postgresql://postgres:@127.0.0.1:{info['port']}/postgres"
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    URI_FILE.write_text(uri + "\n", encoding="utf-8")
    return uri


def _parse_uri(uri: str) -> dict:
    parsed = urlparse(uri.strip())
    if parsed.scheme not in {"postgres", "postgresql", "postgresql+psycopg"}:
        raise ValueError(f"不支持的连接串协议：{parsed.scheme or '(空)'}")
    return {
        "host": parsed.hostname or HOST,
        "port": parsed.port or DEFAULT_PORT,
        "user": unquote(parsed.username or "postgres"),
        "password": unquote(parsed.password or ""),
        "dbname": unquote((parsed.path or "/postgres").lstrip("/")) or "postgres",
    }


def _port_listening(port: int) -> bool:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.settimeout(0.5)
    try:
        return sock.connect_ex((HOST, port)) == 0
    finally:
        sock.close()


def probe_uri(uri: str) -> int:
    """用 pg.uri 里的用户/数据库真实连接一次，并校验数据目录是否属于本项目。

    只检测 TCP 端口会被其他项目的 PostgreSQL 误判为“已就绪”，导致后端连到
    别人的实例后登录失败。因此这里要求连接成功且 data_directory 与本项目一致。
    """
    try:
        info = _parse_uri(uri)
    except ValueError as exc:
        print(f"pg.uri 内容无法解析：{exc}", file=sys.stderr)
        return PROBE_INVALID_URI
    port = info["port"]
    target = f"{info['user']}@{info['host']}:{port}/{info['dbname']}"
    if not _port_listening(port):
        print(f"{info['host']}:{port} 上没有 PostgreSQL 监听（pg.uri 可能是上次运行留下的）。", flush=True)
        return PROBE_NO_LISTENER

    try:
        import psycopg
    except ImportError:
        print("缺少 psycopg，无法完成连接校验；请先安装后端依赖（requirements.txt）。", file=sys.stderr)
        return PROBE_UNKNOWN

    try:
        with psycopg.connect(
            host=info["host"],
            port=port,
            user=info["user"],
            password=info["password"],
            dbname=info["dbname"],
            connect_timeout=PROBE_CONNECT_TIMEOUT,
        ) as conn:
            data_dir = conn.execute("SHOW data_directory").fetchone()[0]
    except Exception as exc:  # psycopg.OperationalError 及其子类
        message = str(exc).strip().splitlines()
        message = message[0] if message else exc.__class__.__name__
        print(f"用 {target} 连接失败：{message}", file=sys.stderr)
        lowered = message.lower()
        if "connection refused" in lowered or "could not connect" in lowered:
            return PROBE_NO_LISTENER
        # 启动/恢复过程中 PostgreSQL 会返回 57P03，属于“暂时不可用”，不能据此判定为别的实例。
        if "starting up" in lowered or "57p03" in lowered:
            return PROBE_UNKNOWN
        return PROBE_FOREIGN_INSTANCE

    expected = os.path.normcase(os.path.realpath(PGDATA_DIR))
    actual = os.path.normcase(os.path.realpath(data_dir))
    if actual != expected:
        print(
            f"端口 {port} 上的 PostgreSQL 不是本项目实例：数据目录为 {data_dir}，"
            f"本项目为 {PGDATA_DIR}。",
            file=sys.stderr,
        )
        return PROBE_FOREIGN_INSTANCE
    print(f"连接校验通过：{target} 属于本项目实例（数据目录 {data_dir}）。", flush=True)
    return PROBE_OURS


def _check_uri_command() -> int:
    """--check-uri [连接串]：校验 pg.uri 指向的实例是否可安全复用。"""
    index = sys.argv.index("--check-uri")
    rest = [arg for arg in sys.argv[index + 1:] if arg != "--check-uri"]
    if rest:
        uri = rest[0]
    else:
        if not URI_FILE.exists():
            print(f"未找到 {URI_FILE}。", file=sys.stderr)
            return PROBE_INVALID_URI
        uri = URI_FILE.read_text(encoding="utf-8").strip()
        if not uri:
            print(f"{URI_FILE} 内容为空。", file=sys.stderr)
            return PROBE_INVALID_URI
    return probe_uri(uri)


def main() -> int:
    if "--check-uri" in sys.argv:
        return _check_uri_command()

    if "--stop" in sys.argv:
        info = _running_instance()
        if info is None:
            URI_FILE.unlink(missing_ok=True)
            print("本地 PostgreSQL 未运行（已停止）。", flush=True)
            return 0
        _stop_instance(info)
        URI_FILE.unlink(missing_ok=True)
        if _running_instance() is None:
            print(f"本地 PostgreSQL 已停止（端口 {info['port']} 已释放）。", flush=True)
            return 0
        print("本地 PostgreSQL 停止失败，请查看 logs\\postgres-server.log。", file=sys.stderr)
        return 1

    port = int(os.getenv("GWA_PG_PORT", str(DEFAULT_PORT)))
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    URI_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOG_DIR.mkdir(parents=True, exist_ok=True)

    running = _running_instance()
    owns_instance = running is None
    if running:
        if running["status"] != "ready":
            print(f"检测到 PostgreSQL 正在启动（pid={running['pid']}），等待就绪…", flush=True)
            ready = _wait_ready(time.time() + START_TIMEOUT, running["port"])
            if ready is None:
                print("已有实例长时间未就绪，请查看服务端日志后重试。", file=sys.stderr)
                return 1
            running = ready
        uri = _write_uri(running)
        print(f"已有 PostgreSQL 实例在运行（pid={running['pid']}，端口 {running['port']}），直接复用。", flush=True)
        if running["port"] != port:
            print(
                f"提示：当前实例端口为 {running['port']}，与固定端口 {port} 不同；"
                "这是上次旧脚本启动的随机端口。正常停止后下次启动会使用固定端口。",
                flush=True,
            )
        print(f"连接串已刷新：{URI_FILE} -> {uri}", flush=True)
    else:
        if _port_in_use(port):
            print(
                f"端口 {port} 已被其他进程占用，无法启动本地 PostgreSQL。\n"
                f"请运行 `netstat -ano | findstr :{port}` 查看占用进程，或设置 GWA_PG_PORT 使用其他固定端口。",
                file=sys.stderr,
            )
            return 2
        info = _start(port)
        if info is None:
            print(
                "本地 PostgreSQL 启动失败。常见原因：杀毒/备份软件占用数据目录、"
                "Windows 共享内存受限（error code 487）。\n"
                "建议：把 backend/data、backend/logs 与 .venv 加入杀毒软件排除项后重试，"
                "或改用 Docker（docker compose up -d）或安装正式 PostgreSQL 并设置 DATABASE_URL。",
                file=sys.stderr,
            )
            return 1
        uri = _write_uri(info)
        print(f"PostgreSQL 已启动：pid={info['pid']}，端口 {info['port']}", flush=True)
        print(f"连接串已写入：{URI_FILE} -> {uri}", flush=True)
        print(f"服务端日志：{SERVER_LOG}", flush=True)

    print("保持此窗口打开；Ctrl+C 可停止数据库。" if owns_instance else "该实例不是本窗口启动的：Ctrl+C 只关闭窗口，不会停止数据库。", flush=True)

    info = _running_instance()
    try:
        while True:
            time.sleep(2)
            current = _running_instance()
            if current is None:
                print("PostgreSQL 实例已退出。", flush=True)
                break
    except KeyboardInterrupt:
        print("收到停止信号…", flush=True)
        if owns_instance and info:
            _stop_instance(info)
    finally:
        # 只有进程正常退出时才删除连接串；窗口被强制关闭时保留，便于下次判断/复用。
        if _running_instance() is None:
            URI_FILE.unlink(missing_ok=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
