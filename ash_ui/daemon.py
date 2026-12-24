"""Race-resistant local lifecycle management for the detached ASH UI server.

This module deliberately never signals a numeric PID. A private instance-bound
HTTP control token stops a verified loopback server; uncertain state fails closed.
"""
from __future__ import annotations

import contextlib
import fcntl
import http.client
import ipaddress
import json
import os
import re
import secrets
import stat
import subprocess
import sys
import time
from pathlib import Path

STATE_NAME = "server.state.json"
LOCK_NAME = "server.lock"
FD_ENV = "ASH_RUNTIME_FD"
SCHEMA = 1
MAX_STATE_BYTES = 32_768
CONTROL_PATH = "/api/server/health"
SHUTDOWN_PATH = "/api/server/shutdown"
CONTROL_HEADER = "X-ASH-Server-Control"


class DaemonError(RuntimeError):
    """Safe lifecycle/storage failure; messages never contain secrets."""


def _directory_flags():
    required = ("O_DIRECTORY", "O_NOFOLLOW", "O_CLOEXEC")
    if any(not hasattr(os, item) for item in required):
        raise DaemonError("This runtime lacks secure directory-open support.")
    return os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC


def _check_runtime_directory(fd):
    info = os.fstat(fd)
    if not stat.S_ISDIR(info.st_mode):
        raise DaemonError("ASH runtime path is not a directory.")
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) != 0o700:
        raise DaemonError("ASH runtime directory ownership or permissions are unsafe.")
    return fd


def _verified_home_dir():
    raw_home = os.path.abspath(os.path.expanduser("~"))
    if os.path.realpath(raw_home) != raw_home or raw_home == os.path.sep:
        raise DaemonError("ASH home directory is not a canonical private path.")
    try:
        path_info = os.lstat(raw_home)
        if stat.S_ISLNK(path_info.st_mode) or not stat.S_ISDIR(path_info.st_mode):
            raise DaemonError("ASH home path is not a real directory.")
        if path_info.st_uid != os.geteuid() or stat.S_IMODE(path_info.st_mode) != 0o700:
            raise DaemonError("ASH home directory ownership or permissions are unsafe.")
        fd = os.open(raw_home, _directory_flags())
        fd_info = os.fstat(fd)
        if ((fd_info.st_dev, fd_info.st_ino) != (path_info.st_dev, path_info.st_ino)
                or fd_info.st_uid != os.geteuid()
                or stat.S_IMODE(fd_info.st_mode) != 0o700):
            os.close(fd)
            raise DaemonError("ASH home changed during secure open.")
        return raw_home, fd
    except DaemonError:
        raise
    except OSError as error:
        raise DaemonError("ASH home directory could not be opened safely.") from error


def _runtime_components(path, home):
    raw = os.path.expanduser(os.fspath(path))
    if not raw.startswith(os.path.sep):
        raise DaemonError("ASH_RUNTIME_DIR must be an absolute path.")
    if any(part in {".", ".."} for part in raw.split(os.path.sep) if part):
        raise DaemonError("ASH_RUNTIME_DIR contains an unsafe path component.")
    target = os.path.normpath(raw)
    relative = os.path.relpath(target, home)
    if relative == "." or relative == os.pardir or relative.startswith(os.pardir + os.path.sep):
        raise DaemonError("ASH_RUNTIME_DIR must be a child of the private home directory.")
    components = relative.split(os.path.sep)
    if any(not part for part in components):
        raise DaemonError("ASH_RUNTIME_DIR contains an empty path component.")
    return components


def open_runtime_dir(path=None, inherited_fd=None, expected_identity=None):
    """Open a private runtime dirfd and never re-resolve it after anchoring."""
    if inherited_fd is not None:
        try:
            fd = int(inherited_fd)
            info = os.fstat(fd)
            _check_runtime_directory(fd)
            if expected_identity and (info.st_dev, info.st_ino) != (
                    expected_identity.get("dev"), expected_identity.get("ino")):
                raise DaemonError("Inherited ASH runtime directory identity changed.")
            os.set_inheritable(fd, False)
            return fd
        except (OSError, ValueError, DaemonError) as error:
            raise DaemonError("Inherited ASH runtime directory is unavailable.") from error

    home, home_fd = _verified_home_dir()
    runtime_path = path if path is not None else os.getenv(
        "ASH_RUNTIME_DIR", str(Path(home) / ".ash")
    )
    fd = home_fd
    try:
        components = _runtime_components(runtime_path, home)
        for component in components:
            try:
                child = os.open(component, _directory_flags(), dir_fd=fd)
            except FileNotFoundError:
                os.mkdir(component, 0o700, dir_fd=fd)
                os.fsync(fd)
                child = os.open(component, _directory_flags(), dir_fd=fd)
            if child != home_fd:
                os.close(fd)
            fd = child
            _check_runtime_directory(fd)
        return fd
    except DaemonError:
        try:
            os.close(fd)
        except (OSError, UnboundLocalError):
            pass
        raise
    except OSError as error:
        try:
            os.close(fd)
        except (OSError, UnboundLocalError):
            pass
        raise DaemonError("ASH runtime directory could not be opened safely.") from error


def _check_private_regular(fd, *, max_bytes=None):
    info = os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600):
        raise DaemonError("ASH lifecycle file ownership or permissions are unsafe.")
    if max_bytes is not None and info.st_size > max_bytes:
        raise DaemonError("ASH lifecycle state exceeds its size limit.")
    return info


@contextlib.contextmanager
def locked_runtime(runtime_fd):
    """Take the persistent no-follow lifecycle lock relative to a pinned dirfd."""
    flags = os.O_RDWR | os.O_CREAT | os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        lock_fd = os.open(LOCK_NAME, flags, 0o600, dir_fd=runtime_fd)
        _check_private_regular(lock_fd)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
    except (OSError, DaemonError) as error:
        try:
            os.close(lock_fd)
        except (OSError, UnboundLocalError):
            pass
        if isinstance(error, DaemonError):
            raise
        raise DaemonError("ASH lifecycle lock is unavailable or unsafe.") from error
    try:
        yield
    finally:
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_UN)
        finally:
            os.close(lock_fd)


def read_state(runtime_fd):
    try:
        fd = os.open(STATE_NAME, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW,
                     dir_fd=runtime_fd)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise DaemonError("ASH lifecycle state cannot be opened safely.") from error
    try:
        _check_private_regular(fd, max_bytes=MAX_STATE_BYTES)
        chunks = []
        remaining = MAX_STATE_BYTES + 1
        while remaining:
            chunk = os.read(fd, min(remaining, 4096))
            if not chunk:
                break
            chunks.append(chunk)
            remaining -= len(chunk)
        raw = b"".join(chunks)
        if len(raw) > MAX_STATE_BYTES:
            raise DaemonError("ASH lifecycle state exceeds its size limit.")
    finally:
        os.close(fd)
    try:
        value = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise DaemonError("ASH lifecycle state is malformed.") from error
    if not isinstance(value, dict) or value.get("schema") != SCHEMA:
        raise DaemonError("ASH lifecycle state schema is unsupported.")
    if value.get("state") not in {"starting", "child-starting", "running", "stopping"}:
        raise DaemonError("ASH lifecycle state transition is invalid.")
    if (not isinstance(value.get("instance_id"), str)
            or not re.fullmatch(r"[0-9a-f]{32}", value["instance_id"])
            or not isinstance(value.get("control_token"), str)
            or not re.fullmatch(r"[A-Za-z0-9_-]{43}", value["control_token"])):
        raise DaemonError("ASH lifecycle instance credentials are malformed.")
    if (not isinstance(value.get("host"), str)
            or not isinstance(value.get("port"), int)
            or isinstance(value.get("port"), bool)
            or not 1 <= value["port"] <= 65535):
        raise DaemonError("ASH lifecycle endpoint is malformed.")
    if _numeric_loopback(value["host"]) != value["host"]:
        raise DaemonError("ASH lifecycle endpoint is not canonical.")
    parent = value.get("parent")
    child = value.get("child")
    child_command = value.get("child_command")
    runtime_dev = value.get("runtime_dev")
    runtime_ino = value.get("runtime_ino")
    if (not isinstance(runtime_dev, int) or isinstance(runtime_dev, bool)
            or not isinstance(runtime_ino, int) or isinstance(runtime_ino, bool)):
        raise DaemonError("ASH runtime directory identity is malformed.")

    def valid_identity(identity):
        return (
            isinstance(identity, dict)
            and isinstance(identity.get("pid"), int)
            and not isinstance(identity.get("pid"), bool)
            and identity["pid"] > 1
            and isinstance(identity.get("boot_id"), str)
            and isinstance(identity.get("start_ticks"), str)
            and identity["start_ticks"].isdigit()
            and isinstance(identity.get("command"), list)
            and all(isinstance(item, str) for item in identity["command"])
        )

    if not valid_identity(parent):
        raise DaemonError("ASH lifecycle parent identity is malformed.")
    if child is None:
        if value["state"] != "starting":
            raise DaemonError("ASH lifecycle child identity is missing.")
    elif not valid_identity(child):
        raise DaemonError("ASH lifecycle child identity is malformed.")
    if not isinstance(child_command, list) or not all(isinstance(item, str) for item in child_command):
        raise DaemonError("ASH lifecycle child command is malformed.")
    return value


def write_state(runtime_fd, state):
    """Atomically replace lifecycle state using only operations relative to dirfd."""
    try:
        # Validate any existing target without following it before replacing it.
        try:
            existing_fd = os.open(STATE_NAME, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW,
                                  dir_fd=runtime_fd)
        except FileNotFoundError:
            existing_fd = None
        if existing_fd is not None:
            try:
                _check_private_regular(existing_fd, max_bytes=MAX_STATE_BYTES)
            finally:
                os.close(existing_fd)
        raw = json.dumps(state, separators=(",", ":"), sort_keys=True).encode("utf-8")
        if len(raw) > MAX_STATE_BYTES:
            raise DaemonError("ASH lifecycle state exceeds its size limit.")
        temp_name = f".server-state-{secrets.token_hex(12)}.tmp"
        fd = os.open(temp_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                     os.O_CLOEXEC | os.O_NOFOLLOW, 0o600, dir_fd=runtime_fd)
        try:
            try:
                _check_private_regular(fd, max_bytes=MAX_STATE_BYTES)
                view = memoryview(raw)
                while view:
                    written = os.write(fd, view)
                    if not written:
                        raise OSError("ASH state temp write made no progress")
                    view = view[written:]
                os.fsync(fd)
            finally:
                os.close(fd)
        except BaseException:
            try:
                os.unlink(temp_name, dir_fd=runtime_fd)
            except OSError:
                pass
            raise
        try:
            os.rename(temp_name, STATE_NAME, src_dir_fd=runtime_fd,
                      dst_dir_fd=runtime_fd)
            os.fsync(runtime_fd)
        except OSError:
            try:
                os.unlink(temp_name, dir_fd=runtime_fd)
            except OSError:
                pass
            raise
    except DaemonError:
        raise
    except OSError as error:
        raise DaemonError("ASH lifecycle state could not be written safely.") from error


def compare_and_swap_state(runtime_fd, expected, updated):
    current = read_state(runtime_fd)
    if current != expected:
        raise DaemonError("ASH lifecycle state changed concurrently.")
    write_state(runtime_fd, updated)


def remove_state_if_instance(runtime_fd, expected):
    current = read_state(runtime_fd)
    if current != expected:
        return False
    try:
        os.unlink(STATE_NAME, dir_fd=runtime_fd)
        os.fsync(runtime_fd)
    except OSError as error:
        raise DaemonError("ASH lifecycle state could not be removed safely.") from error
    return True


def _boot_id():
    try:
        value = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
    except OSError as error:
        raise DaemonError("System boot identity is unavailable.") from error
    if not value or len(value) > 80:
        raise DaemonError("System boot identity is malformed.")
    return value


def _parse_proc_stat(raw):
    closing = raw.rfind(")")
    if closing < 0:
        raise DaemonError("Process identity is malformed.")
    fields = raw[closing + 1:].strip().split()
    if len(fields) <= 19:
        raise DaemonError("Process identity is incomplete.")
    try:
        state = fields[0]
        start_ticks = fields[19]
        int(start_ticks)
    except (IndexError, ValueError) as error:
        raise DaemonError("Process identity is malformed.") from error
    return state, start_ticks


def _read_proc_file(pid_fd, name):
    fd = os.open(name, os.O_RDONLY | os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=pid_fd)
    try:
        chunks = []
        while True:
            chunk = os.read(fd, 8192)
            if not chunk:
                break
            chunks.append(chunk)
            if sum(map(len, chunks)) > 65_536:
                raise DaemonError("Process identity exceeds its size limit.")
        return b"".join(chunks)
    finally:
        os.close(fd)


def _proc_snapshot(pid):
    pid = int(pid)
    try:
        proc_fd = os.open("/proc", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
        try:
            pid_fd = os.open(str(pid), os.O_RDONLY | os.O_DIRECTORY |
                             os.O_CLOEXEC | os.O_NOFOLLOW, dir_fd=proc_fd)
        finally:
            os.close(proc_fd)
    except FileNotFoundError:
        return None
    except OSError as error:
        raise DaemonError("Process identity is unreadable.") from error
    try:
        try:
            before_state, before_ticks = _parse_proc_stat(
                _read_proc_file(pid_fd, "stat").decode("ascii")
            )
        except FileNotFoundError:
            return None
        try:
            raw_cmdline = _read_proc_file(pid_fd, "cmdline")
            command = [item.decode("utf-8", "surrogateescape")
                       for item in raw_cmdline.split(b"\0") if item]
        except FileNotFoundError:
            command = [] if before_state in {"Z", "X"} else None
        if command is None:
            raise DaemonError("Process command identity is unavailable.")
        try:
            after_state, after_ticks = _parse_proc_stat(
                _read_proc_file(pid_fd, "stat").decode("ascii")
            )
        except FileNotFoundError:
            return None
        raced = before_ticks != after_ticks
        if raced:
            command = []
        return {"pid": pid, "boot_id": _boot_id(), "start_ticks": after_ticks,
                "state": after_state, "command": command, "raced": raced}
    except UnicodeDecodeError as error:
        raise DaemonError("Process identity is malformed.") from error
    except OSError as error:
        raise DaemonError("Process identity is unreadable.") from error
    finally:
        os.close(pid_fd)


def process_identity(pid):
    snapshot = _proc_snapshot(pid)
    if (snapshot is None or snapshot["state"] in {"Z", "X"}
            or snapshot.get("raced")):
        raise DaemonError("Process identity is not live or stable.")
    return {key: snapshot[key] for key in ("pid", "boot_id", "start_ticks", "command")}


def identity_status(identity):
    """Return alive, exited, or unknown; never signal or trust a reused PID."""
    if not isinstance(identity, dict):
        return "unknown"
    try:
        if identity.get("boot_id") != _boot_id():
            return "exited"
        snapshot = _proc_snapshot(identity["pid"])
    except (KeyError, TypeError, ValueError, DaemonError):
        return "unknown"
    if snapshot is None:
        return "exited"
    if snapshot["boot_id"] != identity.get("boot_id"):
        return "exited"
    if snapshot["start_ticks"] != identity.get("start_ticks"):
        return "exited"
    if snapshot.get("raced"):
        return "unknown"
    if snapshot["state"] in {"Z", "X"}:
        return "exited"
    if snapshot["command"] != identity.get("command"):
        return "unknown"
    return "alive"


def _command_has_instance(command, instance_id):
    try:
        index = command.index("--instance-id")
        return command[index + 1] == instance_id
    except (ValueError, IndexError):
        return False


def scan_instance(instance_id):
    """Find exact instance commands; incomplete proc scans never prove absence."""
    matches = []
    complete = True
    try:
        pids = os.listdir("/proc")
    except OSError:
        return matches, False
    for entry in pids:
        if not entry.isdigit():
            continue
        try:
            info = _proc_snapshot(int(entry))
        except DaemonError:
            complete = False
            continue
        if info is None or info["state"] in {"Z", "X"}:
            continue
        if _command_has_instance(info["command"], instance_id):
            matches.append({key: info[key] for key in
                            ("pid", "boot_id", "start_ticks", "command")})
    return matches, complete


def _fixed_port(port, action):
    if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
        raise DaemonError(f"Daemon {action} requires a fixed port from 1 to 65535.")
    return port


def _numeric_loopback(host):
    try:
        address = ipaddress.ip_address(host)
    except ValueError as error:
        raise DaemonError("Daemon mode requires a numeric loopback address.") from error
    if not address.is_loopback:
        raise DaemonError("ASH daemon mode is loopback-only.")
    return address.compressed


def _endpoint_url(host, port):
    address = ipaddress.ip_address(host)
    netloc = f"[{address.compressed}]" if address.version == 6 else address.compressed
    return f"http://{netloc}:{int(port)}"


def _authority(host, port):
    try:
        address = ipaddress.ip_address(host)
    except ValueError as error:
        raise DaemonError("Control requests require a numeric loopback address.") from error
    if not address.is_loopback:
        raise DaemonError("Control requests require a loopback address.")
    formatted = f"[{address.compressed}]" if address.version == 6 else address.compressed
    return formatted, f"{formatted}:{int(port)}"


def _peer_is_expected_loopback(conn, port):
    """Verify a connected socket really reached the requested loopback port."""
    peer = conn.sock.getpeername()
    peer_ip = ipaddress.ip_address(peer[0])
    return peer_ip.is_loopback and int(peer[1]) == int(port)


def _request_control(host, port, token, path, *, expected_instance=None, timeout=2):
    address, host_header = _authority(host, port)
    conn = http.client.HTTPConnection(address, int(port), timeout=timeout)
    try:
        conn.connect()
        if not _peer_is_expected_loopback(conn, port):
            raise DaemonError("Control connection peer is not the expected loopback endpoint.")
        body = (json.dumps({"instance_id": expected_instance}).encode("utf-8")
                if path == SHUTDOWN_PATH else None)
        conn.request("GET" if path == CONTROL_PATH else "POST", path,
                     body=body,
                     headers={CONTROL_HEADER: token, "Host": host_header,
                              "Content-Type": "application/json"})
        response = conn.getresponse()
        body = response.read(4096)
        if 300 <= response.status < 400:
            raise DaemonError("ASH control endpoint returned a redirect; refusing to follow it.")
        if response.status not in (200, 202):
            raise DaemonError("ASH control request was rejected.")
        try:
            result = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise DaemonError("ASH control response was invalid.") from error
        if expected_instance and result.get("instance_id") != expected_instance:
            raise DaemonError("ASH control response instance does not match.")
        return response.status, result
    except (OSError, http.client.HTTPException, ValueError) as error:
        if isinstance(error, DaemonError):
            raise
        raise DaemonError("ASH control endpoint is unavailable or unverifiable.") from error
    finally:
        conn.close()


def _public_port_status(host, port, timeout=1):
    address, host_header = _authority(host, port)
    conn = http.client.HTTPConnection(address, int(port), timeout=timeout)
    try:
        conn.connect()
        if not _peer_is_expected_loopback(conn, port):
            return False
        conn.request("GET", "/api/status", headers={"Host": host_header})
        response = conn.getresponse()
        response.read(1024)
        # 200 or 401 (401 without a token) proves an ASH server is
        # listening on this port; the probe must not require the token.
        return response.status in (200, 401)
    except (OSError, http.client.HTTPException, ValueError):
        return False
    finally:
        conn.close()


def _child_command_matches(record, snapshot):
    expected = record.get("child_command")
    return isinstance(expected, list) and snapshot.get("command") == expected


def _record_process_status(runtime_fd, record):
    state = record.get("state")
    if state == "starting":
        parent_state = identity_status(record.get("parent"))
        if parent_state == "alive":
            return "starting"
        if parent_state == "unknown":
            return "unknown"
        matches, complete = scan_instance(record["instance_id"])
        if len(matches) == 1 and _child_command_matches(record, matches[0]):
            latest = read_state(runtime_fd)
            if latest != record:
                return "unknown"
            updated = dict(record)
            updated["child"] = matches[0]
            updated["state"] = "child-starting"
            compare_and_swap_state(runtime_fd, record, updated)
            record.clear()
            record.update(updated)
            return "child-starting"
        if matches or not complete:
            return "unknown"
        return "exited"

    child = record.get("child")
    child_state = identity_status(child)
    if child_state == "exited":
        matches, complete = scan_instance(record["instance_id"])
        if matches or not complete:
            return "unknown"
        return "exited"
    if child_state == "unknown":
        return "unknown"
    if state == "child-starting":
        return "child-starting"
    if state in {"running", "stopping"}:
        try:
            _, health = _request_control(
                record["host"], record["port"], record["control_token"],
                CONTROL_PATH, expected_instance=record["instance_id"],
            )
        except DaemonError:
            if state == "stopping" and identity_status(child) == "alive":
                return "stopping"
            return "unknown"
        if identity_status(child) != "alive":
            return "unknown"
        if state == "stopping" or health.get("state") == "stopping":
            return "stopping"
        return "running" if health.get("state") == "running" else "unknown"
    return "unknown"


def _new_record(host, port, script_path, python_executable, runtime_fd):
    instance_id = secrets.token_hex(16)
    runtime_info = os.fstat(runtime_fd)
    command = [str(python_executable), str(script_path), "ui", "--host", host,
               "--port", str(int(port)), "--daemon-child", "--instance-id", instance_id]
    return {
        "schema": SCHEMA,
        "runtime_dev": runtime_info.st_dev,
        "runtime_ino": runtime_info.st_ino,
        "instance_id": instance_id,
        "state": "starting",
        "host": host,
        "port": int(port),
        "control_token": secrets.token_urlsafe(32),
        "parent": process_identity(os.getpid()),
        "child": None,
        "child_command": command,
    }


def _open_log(runtime_fd, instance_id):
    name = f"server-{instance_id}.log"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_APPEND | os.O_CLOEXEC | os.O_NOFOLLOW
    try:
        fd = os.open(name, flags, 0o600, dir_fd=runtime_fd)
        _check_private_regular(fd)
        return os.fdopen(fd, "ab", buffering=0)
    except OSError as error:
        raise DaemonError("ASH daemon log could not be created safely.") from error


def start_daemon(host, port, script_path):
    host = _numeric_loopback(host)
    port = _fixed_port(port, "start")
    runtime_path = os.path.expanduser(os.getenv("ASH_RUNTIME_DIR", str(Path.home() / ".ash")))
    runtime_fd = open_runtime_dir(runtime_path)
    try:
        with locked_runtime(runtime_fd):
            record = read_state(runtime_fd)
            if record:
                managed = _record_process_status(runtime_fd, record)
                if managed in {"starting", "child-starting", "running", "stopping", "unknown"}:
                    return {"status": managed, "pid": (record.get("child") or {}).get("pid"),
                            "url": _endpoint_url(host, port)}
                remove_state_if_instance(runtime_fd, record)
            if _public_port_status(host, port):
                return {"status": "unmanaged-port", "pid": None,
                        "url": _endpoint_url(host, port)}
            if read_state(runtime_fd) is not None:
                return {"status": "unknown", "pid": None}
            state = _new_record(host, port, script_path, sys.executable, runtime_fd)
            write_state(runtime_fd, state)
            env = os.environ.copy()
            env[FD_ENV] = str(runtime_fd)
            try:
                with _open_log(runtime_fd, state["instance_id"]) as log:
                    process = subprocess.Popen(
                        state["child_command"], cwd=str(Path(script_path).resolve().parent),
                        stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
                        start_new_session=True, pass_fds=(runtime_fd,), env=env,
                    )
            except OSError:
                matches, complete = scan_instance(state["instance_id"])
                if not matches and complete:
                    remove_state_if_instance(runtime_fd, state)
                raise
            return {"status": "starting", "pid": process.pid,
                    "instance_id": state["instance_id"],
                    "url": _endpoint_url(host, port)}
    finally:
        os.close(runtime_fd)


def _resolve_record(runtime_fd, record):
    result = _record_process_status(runtime_fd, record)
    if result == "exited":
        remove_state_if_instance(runtime_fd, record)
        return "stopped", None
    if result in {"starting", "child-starting", "running", "stopping", "unknown"}:
        return result, (record.get("child") or {}).get("pid")
    return "unknown", (record.get("child") or {}).get("pid")


def daemon_status(host, port):
    host = _numeric_loopback(host)
    port = _fixed_port(port, "status")
    runtime_fd = open_runtime_dir()
    try:
        with locked_runtime(runtime_fd):
            record = read_state(runtime_fd)
            if record:
                status, pid = _resolve_record(runtime_fd, record)
                return {"status": status, "pid": pid,
                        "instance_id": record.get("instance_id"),
                        "url": _endpoint_url(host, port)}
            if _public_port_status(host, port):
                return {"status": "unmanaged-port", "pid": None,
                        "url": _endpoint_url(host, port)}
            return {"status": "stopped", "pid": None, "url": _endpoint_url(host, port)}
    finally:
        os.close(runtime_fd)


def _wait_for_exit(runtime_fd, instance_id, expected_child, timeout):
    deadline = time.monotonic() + max(0.5, min(float(timeout), 30.0))
    while time.monotonic() < deadline:
        if identity_status(expected_child) == "exited":
            matches, complete = scan_instance(instance_id)
            if matches or not complete:
                return False
            with locked_runtime(runtime_fd):
                current = read_state(runtime_fd)
                if (current and current.get("instance_id") == instance_id
                        and current.get("state") == "stopping"):
                    return remove_state_if_instance(runtime_fd, current)
                return current is None
        time.sleep(0.1)
    return False


def stop_daemon(host, port, timeout=8):
    host = _numeric_loopback(host)
    port = _fixed_port(port, "stop")
    runtime_fd = open_runtime_dir()
    try:
        startup_deadline = time.monotonic() + max(0.5, min(float(timeout), 30.0))
        while True:
            with locked_runtime(runtime_fd):
                record = read_state(runtime_fd)
                if not record:
                    status = "unmanaged-port" if _public_port_status(host, port) else "stopped"
                    return {"status": status, "pid": None}
                if record["host"] != host or record["port"] != int(port):
                    return {"status": "endpoint-mismatch", "pid": (record.get("child") or {}).get("pid"),
                            "url": _endpoint_url(record["host"], record["port"])}
                current = _record_process_status(runtime_fd, record)
                if current == "exited":
                    remove_state_if_instance(runtime_fd, record)
                    return {"status": "stopped", "pid": None}
                if current in {"starting", "child-starting"}:
                    if time.monotonic() >= startup_deadline:
                        return {"status": current,
                                "pid": (record.get("child") or {}).get("pid")}
                    wait_for_start = True
                elif current == "unknown":
                    return {"status": "unknown",
                            "pid": (record.get("child") or {}).get("pid")}
                else:
                    wait_for_start = False
                    if current == "running":
                        updated = dict(record)
                        updated["state"] = "stopping"
                        compare_and_swap_state(runtime_fd, record, updated)
                        record = updated
                    expected_child = record.get("child")
                    instance_id = record["instance_id"]
                    control_token = record["control_token"]
            if wait_for_start:
                time.sleep(0.1)
                continue
            try:
                status_code, response = _request_control(
                    host, port, control_token, SHUTDOWN_PATH,
                    expected_instance=instance_id,
                )
                if status_code != 202 or response.get("state") != "stopping":
                    return {"status": "unknown", "pid": (expected_child or {}).get("pid")}
            except DaemonError:
                # A prior valid stop may already have begun. Wait for that same
                # process to exit before treating this retry as complete.
                if not _wait_for_exit(runtime_fd, instance_id, expected_child, timeout):
                    return {"status": "unknown", "pid": (expected_child or {}).get("pid")}
                return {"status": "stopped", "pid": None}
            if _wait_for_exit(runtime_fd, instance_id, expected_child, timeout):
                return {"status": "stopped", "pid": None}
            return {"status": "unknown", "pid": (expected_child or {}).get("pid")}
    finally:
        os.close(runtime_fd)


def serve_daemon_child(host, port, instance_id, script_path):
    raw_fd = os.getenv(FD_ENV, "")
    if not raw_fd.isdigit():
        raise DaemonError("Daemon child has no inherited runtime directory handle.")
    runtime_fd = open_runtime_dir(inherited_fd=int(raw_fd))
    try:
        _numeric_loopback(host)
        with locked_runtime(runtime_fd):
            record = read_state(runtime_fd)
            runtime_info = os.fstat(runtime_fd)
            if (not record or (runtime_info.st_dev, runtime_info.st_ino) !=
                    (record.get("runtime_dev"), record.get("runtime_ino"))
                    or record.get("instance_id") != instance_id
                    or record.get("state") not in {"starting", "child-starting"}
                    or record.get("host") != host or record.get("port") != int(port)):
                raise DaemonError("Daemon child reservation does not match.")
            actual = process_identity(os.getpid())
            expected_command = record.get("child_command")
            if actual["command"] != expected_command:
                raise DaemonError("Daemon child command identity does not match.")
            updated = dict(record)
            updated["child"] = actual
            updated["state"] = "child-starting"
            compare_and_swap_state(runtime_fd, record, updated)
            record = updated
        from ash_ui.server import create_server
        try:
            server = create_server(
                host, port, instance_id=instance_id,
                control_token=record["control_token"],
            )
        except OSError as error:
            reason = getattr(error, "strerror", None) or str(error)
            raise DaemonError(f"could not bind {host}:{port}: {reason}") from error
        with locked_runtime(runtime_fd):
            current = read_state(runtime_fd)
            if (not current or current.get("instance_id") != instance_id
                    or current.get("state") != "child-starting"
                    or current.get("child") != actual):
                server.server_close()
                raise DaemonError("Daemon child state changed before bind completed.")
            updated = dict(current)
            updated["state"] = "running"
            compare_and_swap_state(runtime_fd, current, updated)
        try:
            server.serve_forever()
        finally:
            server.server_close()
    finally:
        os.close(runtime_fd)
