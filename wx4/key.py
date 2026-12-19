# -*- coding: utf-8 -*-
"""从运行中的 Weixin.exe 提取数据库密钥。

微信 4.1+ 不再把可用的 raw key 明文缓存进内存，改成在进程里保留
`com.Tencent.WCDB.Config.Cipher` 配置对象（对象里是一段用固定掩码异或过的
`x'<64位hex密钥><32位hex盐>'` 字符串）。做法：

    1. 枚举所有 Weixin.exe 进程，按内存占用从大到小（主进程最大）
    2. 在可读内存区域里找 "com.Tencent.WCDB.Config.Cipher" 字符串
    3. 找引用该字符串的 {指针,长度} 对，反推出 std::string 节点 -> 配置对象
    4. 读配置对象 +0x88 处的 blob，按固定掩码异或还原
    5. 正则取出 x'...' 字面量，切出 (key, salt) 候选
    6. 用数据库第一页的 HMAC-SHA512 校验，通过才算数

4.0.x 老版本回退路径：直接在全内存里找 `x'<key><salt>'` 字面量。

另有两条不依赖内存的补充路径：
    * 读 `all_users\\login\\<wxid>\\key_info.db`（明文库，但 key_info_data 是加密
      protobuf，本工具只用于诊断，不依赖它）
    * 手工填入 passphrase / 账号密钥（set_key）
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import json
import os
import re
import struct
import subprocess
import time

from .common import KEY_SZ, PAGE_SZ, SALT_SZ, derive_enc_key, verify_enc_key

# ---------------------------------------------------------------------------
# 常量（微信 4.1.11+ 内存布局）
# ---------------------------------------------------------------------------
CONFIG_CIPHER_NAME = b"com.Tencent.WCDB.Config.Cipher"
CONFIG_XOR_MASK = bytes.fromhex(
    "d2c7442458020000004889442450488b"
    "450048844c2448488944254048584c24"
)
MAX_USER_ADDRESS = 0x0000_8000_0000_0000
CONFIG_BLOB_MAX = 1024
CONFIG_LITERAL_RE = re.compile(rb"[xX]'([0-9a-fA-F]{64,192})'")
HEX_LITERAL_RE = re.compile(rb"[xX]'([0-9a-fA-F]{64,192})'")
WXID_HEX_RE = re.compile(rb"(?:wxid_[0-9a-z]+)[\x00-\x20]*([0-9a-fA-F]{64})")

PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_VM_READ = 0x0010
MEM_COMMIT = 0x1000
READABLE = {0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80}

if os.name == 'nt':
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    advapi32 = ctypes.WinDLL('advapi32', use_last_error=True)
else:
    kernel32 = advapi32 = None


class LUID(ctypes.Structure):
    _fields_ = [("LowPart", wt.DWORD), ("HighPart", wt.LONG)]


class LUID_AND_ATTRIBUTES(ctypes.Structure):
    _fields_ = [("Luid", LUID), ("Attributes", wt.DWORD)]


class TOKEN_PRIVILEGES(ctypes.Structure):
    _fields_ = [("PrivilegeCount", wt.DWORD),
                ("Privileges", LUID_AND_ATTRIBUTES * 1)]


class _MBI(ctypes.Structure):
    _fields_ = [
        ("BaseAddress", ctypes.c_uint64),
        ("AllocationBase", ctypes.c_uint64),
        ("AllocationProtect", wt.DWORD),
        ("_pad1", wt.DWORD),
        ("RegionSize", ctypes.c_uint64),
        ("State", wt.DWORD),
        ("Protect", wt.DWORD),
        ("Type", wt.DWORD),
        ("_pad2", wt.DWORD),
    ]

if os.name == 'nt':
    kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
    kernel32.OpenProcess.restype = wt.HANDLE
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wt.HANDLE
    kernel32.CloseHandle.argtypes = [wt.HANDLE]
    kernel32.CloseHandle.restype = wt.BOOL
    kernel32.ReadProcessMemory.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.c_void_p,
                                           ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
    kernel32.ReadProcessMemory.restype = wt.BOOL
    kernel32.VirtualQueryEx.argtypes = [wt.HANDLE, ctypes.c_void_p, ctypes.POINTER(_MBI),
                                        ctypes.c_size_t]
    kernel32.VirtualQueryEx.restype = ctypes.c_size_t
    advapi32.OpenProcessToken.argtypes = [wt.HANDLE, wt.DWORD, ctypes.POINTER(wt.HANDLE)]
    advapi32.OpenProcessToken.restype = wt.BOOL
    advapi32.LookupPrivilegeValueW.argtypes = [wt.LPCWSTR, wt.LPCWSTR, ctypes.POINTER(LUID)]
    advapi32.LookupPrivilegeValueW.restype = wt.BOOL
    advapi32.AdjustTokenPrivileges.argtypes = [wt.HANDLE, wt.BOOL,
        ctypes.POINTER(TOKEN_PRIVILEGES), wt.DWORD,
        ctypes.POINTER(TOKEN_PRIVILEGES), ctypes.POINTER(wt.DWORD)]
    advapi32.AdjustTokenPrivileges.restype = wt.BOOL

# ---------------------------------------------------------------------------
# 进程 / 内存基础操作
# ---------------------------------------------------------------------------
def enable_debug_privilege() -> bool:
    """尝试打开 SeDebugPrivilege（读取其它进程内存时常常需要）。"""
    if os.name != 'nt':
        return False
    TOKEN_ADJUST_PRIVILEGES = 0x0020
    TOKEN_QUERY = 0x0008
    SE_PRIVILEGE_ENABLED = 0x00000002

    h_token = wt.HANDLE()
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(),
                                     TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
                                     ctypes.byref(h_token)):
        return False
    try:
        luid = LUID()
        if not advapi32.LookupPrivilegeValueW(None, "SeDebugPrivilege", ctypes.byref(luid)):
            return False
        tp = TOKEN_PRIVILEGES()
        tp.PrivilegeCount = 1
        tp.Privileges[0].Luid = luid
        tp.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED
        ctypes.set_last_error(0)
        adjusted = advapi32.AdjustTokenPrivileges(h_token, False, ctypes.byref(tp), 0, None, None)
        # Success can still report ERROR_NOT_ALL_ASSIGNED for a non-admin
        # token. That is a normal lack of privilege, not an interop failure.
        return bool(adjusted) and ctypes.get_last_error() == 0
    finally:
        kernel32.CloseHandle(h_token)


def find_weixin_processes() -> list[dict]:
    """列出所有微信进程，按内存占用降序（主进程内存最大）。"""
    import psutil
    out = []
    if os.name != 'nt':
        # Linux 版微信主程序是 /opt/wechat/wechat（comm=wechat），排除
        # wxocr / wxplayer / wxutility / WeChatAppEx 等辅助进程。
        for proc in psutil.process_iter(["pid", "name", "exe"]):
            try:
                exe = proc.info.get("exe") or ""
                name = (os.path.basename(exe) or proc.info.get("name") or "").lower()
                if name not in ("wechat", "weixin"):
                    continue
                try:
                    memory = proc.memory_info().rss // 1024
                except (psutil.AccessDenied, psutil.NoSuchProcess):
                    memory = 0
                out.append({"pid": proc.info["pid"], "name": proc.info.get("name") or name,
                            "mem_kb": memory})
            except (psutil.NoSuchProcess, psutil.AccessDenied, psutil.ZombieProcess):
                continue
        out.sort(key=lambda x: x["mem_kb"], reverse=True)
        return out
    for proc in psutil.process_iter(["pid", "name"]):
        try:
            if (proc.info["name"] or "").lower() == "weixin.exe":
                try:
                    memory = proc.memory_info().rss // 1024
                except (psutil.AccessDenied, psutil.NoSuchProcess):
                    memory = 0
                out.append({"pid": proc.info["pid"], "name": proc.info["name"],
                            "mem_kb": memory})
        except (psutil.NoSuchProcess, psutil.AccessDenied, AttributeError):
            continue
    out.sort(key=lambda x: x["mem_kb"], reverse=True)
    return out


def _open(pid: int):
    return kernel32.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)


def _read(h, addr, size):
    buf = ctypes.create_string_buffer(size)
    n = ctypes.c_size_t(0)
    if kernel32.ReadProcessMemory(h, addr, buf, size, ctypes.byref(n)):
        return buf.raw[: n.value]
    return None


def _regions(h):
    regs = []
    addr = 0
    mbi = _MBI()
    while addr < 0x7FFF_FFFF_FFFF:
        if kernel32.VirtualQueryEx(h, addr, ctypes.byref(mbi),
                                   ctypes.sizeof(mbi)) == 0:
            break
        if (mbi.State == MEM_COMMIT and mbi.Protect in READABLE
                and 0 < mbi.RegionSize < 500 * 1024 * 1024):
            regs.append((mbi.BaseAddress, mbi.RegionSize))
        nxt = mbi.BaseAddress + mbi.RegionSize
        if nxt <= addr:
            break
        addr = nxt
    return regs


def _iter_chunks(regions, read_region, chunk_size=2 * 1024 * 1024, overlap=0):
    """按块读取，overlap 保证跨块的特征串不会被漏掉。"""
    for base, size in regions:
        off = 0
        tail = b""
        tail_base = base
        while off < size:
            cur = min(chunk_size, size - off)
            chunk = read_region(base + off, cur) or b""
            data_base = tail_base if tail else base + off
            data = tail + chunk
            if data:
                yield data_base, data
                if overlap:
                    tail = data[-overlap:]
                    tail_base = data_base + max(0, len(data) - len(tail))
                else:
                    tail = b""
                    tail_base = base + off + cur
            else:
                tail = b""
                tail_base = base + off + cur
            off += cur


def _u64(data, off):
    if off < 0 or off + 8 > len(data):
        return 0
    return struct.unpack_from("<Q", data, off)[0]


def _xor_repeat(data: bytes, mask: bytes) -> bytes:
    return bytes(v ^ mask[i % len(mask)] for i, v in enumerate(data))


def _looks_like_key(k: bytes) -> bool:
    return len(k) == KEY_SZ and len(set(k)) >= 15 and k not in {b"\x00" * KEY_SZ, b"\xff" * KEY_SZ}


# ---------------------------------------------------------------------------
# 候选密钥收集
# ---------------------------------------------------------------------------
def _candidates_from_literal_run(run: str) -> list[tuple[str, str | None]]:
    """一段 64~192 位 hex 里滑窗切 (key, salt) 候选。"""
    out = []
    starts = [0]
    if len(run) > 96:
        starts.extend(range(0, len(run) - 63, 32))
        starts.append(len(run) - 64)
    for st in dict.fromkeys(starts):
        if st < 0 or st + 64 > len(run):
            continue
        key_hex = run[st:st + 64]
        try:
            if not _looks_like_key(bytes.fromhex(key_hex)):
                continue
        except ValueError:
            continue
        salt = run[st + 64:st + 96] if st + 96 <= len(run) else None
        out.append((key_hex, salt))
    return out


def _candidates_from_config_blob(blob: bytes) -> list[tuple[str, str | None]]:
    if not blob or len(blob) > CONFIG_BLOB_MAX:
        return []
    decoded = _xor_repeat(blob, CONFIG_XOR_MASK)
    out = []
    for m in CONFIG_LITERAL_RE.finditer(decoded):
        out.extend(_candidates_from_literal_run(m.group(1).decode("ascii").lower()))
    return out


# ---------------------------------------------------------------------------
# Linux 进程内存扫描
# ---------------------------------------------------------------------------
LINUX_XOR_PAIRS: dict[bytes, list[int]] = {}
for _k in range(32):
    _pair = bytes([ord("x") ^ CONFIG_XOR_MASK[_k],
                   ord("'") ^ CONFIG_XOR_MASK[(_k + 1) % 32]])
    LINUX_XOR_PAIRS.setdefault(_pair, []).append(_k)


def _linux_memscan_binary() -> str | None:
    """带 cap_sys_ptrace 的只读扫描助手（普通用户无法直接读 /proc/*/mem 时使用）。"""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    candidates = [os.environ.get('MOECT_MEMSCAN'),
                  os.path.join(root, 'linux_helper', 'moect_memscan'),
                  os.path.join(root, 'scripts', 'moect_memscan')]
    install = os.environ.get('MOECT_HOME')
    if install:
        candidates.append(os.path.join(install, 'linux_helper', 'moect_memscan'))
    for path in candidates:
        if path and os.path.isfile(path) and os.access(path, os.X_OK):
            return path
    return None


def _linux_is_hex_byte(b: int) -> bool:
    return 48 <= b <= 57 or 65 <= b <= 70 or 97 <= b <= 102


def _linux_decode_xor_run(data: bytes, start: int, k: int) -> str | None:
    """解码 XOR 后的 x'<hex>' 字面量；k 为字面量首字节处的掩码下标。"""
    out = bytearray()
    limit = min(len(data), start + 2 + 194)
    j = start + 2
    while j < limit:
        b = data[j] ^ CONFIG_XOR_MASK[(k + (j - start)) % 32]
        if b == 0x27:
            return out.decode("ascii") if 64 <= len(out) <= 192 else None
        if not _linux_is_hex_byte(b):
            return None
        out.append(b)
        j += 1
    return None


def _linux_mappings(pid: int) -> list[tuple[int, int]]:
    """返回有常驻页的可写映射范围，避开几十 GB 的保留虚拟内存。"""
    out = []
    cur = None
    try:
        stream = open(f"/proc/{pid}/smaps", encoding="utf-8", errors="replace")
    except OSError:
        return out
    with stream as f:
        for line in f:
            first = line.split(None, 1)[0] if line.strip() else ""
            if "-" in first and re.fullmatch(r"[0-9a-f]+-[0-9a-f]+", first):
                parts = line.split()
                start, end = (int(x, 16) for x in first.split("-"))
                cur = {"start": start, "end": end, "perms": parts[1],
                       "path": parts[5] if len(parts) > 5 else "", "rss": 0}
                out.append(cur)
            elif line.startswith("Rss:") and cur is not None:
                try:
                    cur["rss"] = int(line.split()[1]) * 1024
                except (ValueError, IndexError):
                    pass
    return [(m["start"], m["end"]) for m in out
            if m["rss"] > 0 and m["perms"].startswith("r") and "w" in m["perms"]
            and m["path"] not in ("[vvar]", "[vsyscall]")
            and not (m["end"] - m["start"] > 512 * 1024 * 1024
                     and m["rss"] < (m["end"] - m["start"]) // 64)]


# ---------------------------------------------------------------------------
# 扫描器
# ---------------------------------------------------------------------------
class KeyExtractor:
    """对一个账号的 db_storage 提取全部数据库密钥。"""

    def __init__(self, db_storage: str, progress=None, cancel=None):
        self.db_storage = db_storage
        self.progress = progress or (lambda msg: None)
        self.db_files: list[dict] = []
        self.salt_index: dict[str, list[dict]] = {}
        self.keys: dict[str, str] = {}       # salt_hex -> enc_key_hex
        self.stats: dict = {}
        self._passphrase_attempts = 0
        self.cancel = cancel or (lambda: None)

    def _read_checked(self,h,addr,size):
        self.cancel()
        return _read(h,addr,size)

    # -- 收集待解密库，缓存各自的 salt 和第一页（用于校验） -----------------
    def collect(self):
        self.db_files = []
        self.salt_index = {}
        for root, _dirs, files in os.walk(self.db_storage):
            for name in files:
                self.cancel()
                if not name.endswith(".db"):
                    continue
                path = os.path.join(root, name)
                try:
                    if os.path.getsize(path) < PAGE_SZ:
                        continue
                    with open(path, "rb") as f:
                        page1 = f.read(PAGE_SZ)
                except OSError:
                    continue
                if len(page1) < PAGE_SZ:
                    continue
                salt = page1[:SALT_SZ].hex()
                item = {"rel": os.path.relpath(path, self.db_storage), "path": path,
                        "salt": salt, "page1": page1}
                self.db_files.append(item)
                self.salt_index.setdefault(salt, []).append(item)
        self.progress("共发现 %d 个加密数据库，%d 个不同 salt"
                      % (len(self.db_files), len(self.salt_index)))
        return self.db_files

    def _try_key(self, key_hex: str, salt_hint: str | None,
                 allow_passphrase: bool = False) -> int:
        """校验一个候选密钥，命中则记入 self.keys。返回命中 salt 数。

        候选可能是两种东西：
          * 已经派生好的 32 字节 enc_key（大多数情况，校验很便宜）
          * 32 字节 passphrase，需要用库自己的 salt 再走 256000 轮 PBKDF2
            （部分 4.1+ 版本内存里只剩这个）

        passphrase 路径很贵（每库约 0.1 秒），所以只在显式允许、且剩余 salt
        不多时才尝试，避免把扫描拖成几小时。
        """
        if salt_hint and salt_hint in self.salt_index and salt_hint not in self.keys:
            targets = [salt_hint]
        else:
            targets = [s for s in self.salt_index if s not in self.keys]
        try:
            key = bytes.fromhex(key_hex)
        except ValueError:
            return 0
        if not _looks_like_key(key):
            return 0
        hit = 0
        for salt in targets:
            self.cancel()
            if salt in self.keys:
                continue
            page1 = self.salt_index[salt][0]["page1"]
            if verify_enc_key(key, page1):
                self.keys[salt] = key_hex
                hit += 1
                continue
            if allow_passphrase and self._passphrase_attempts < 64:
                self._passphrase_attempts += 1
                derived = derive_enc_key(key, bytes.fromhex(salt))
                if verify_enc_key(derived, page1):
                    self.keys[salt] = derived.hex()
                    hit += 1
        return hit

    # -- Linux：扫描 /proc/<pid>/mem 里的 x'<key><salt>' 字面量 -----------
    def _linux_try_literal(self, run: str, stats: dict) -> None:
        run = run.lower()
        cands = _candidates_from_literal_run(run)
        stats["candidates"] += len(cands)
        for kh, sh in cands:
            stats["hit"] += self._try_key(kh, sh)

    def _linux_scan_buffer(self, data: bytes, stats: dict) -> None:
        stats["needle"] += data.count(CONFIG_CIPHER_NAME)
        for m in CONFIG_LITERAL_RE.finditer(data):
            self._linux_try_literal(m.group(1).decode("ascii"), stats)
        for pair, ks in LINUX_XOR_PAIRS.items():
            pos = 0
            while True:
                p = data.find(pair, pos)
                if p < 0:
                    break
                pos = p + 1
                if p + 4 > len(data):
                    continue
                for k in ks:
                    if not _linux_is_hex_byte(data[p + 2] ^ CONFIG_XOR_MASK[(k + 2) % 32]):
                        continue
                    run = _linux_decode_xor_run(data, p, k)
                    if run:
                        self._linux_try_literal(run, stats)
                        break

    def _linux_scan_region(self, fd: int, start: int, end: int, stats: dict) -> None:
        chunk_size = 4 * 1024 * 1024
        pos = start
        tail = b""
        while pos < end:
            if len(self.keys) == len(self.salt_index):
                return
            self.cancel()
            size = min(chunk_size, end - pos)
            try:
                data = os.pread(fd, size, pos)
            except OSError:
                pos += 64 * 1024
                tail = b""
                continue
            if not data:
                break
            self._linux_scan_buffer(tail + data, stats)
            tail = data[-512:]
            pos += len(data)

    def scan_process_linux(self, pid: int) -> dict:
        stats = {"pid": pid, "needle": 0, "refs": 0, "nodes": 0,
                 "config_objs": 0, "blobs": 0, "candidates": 0, "hit": 0}
        try:
            fd = os.open(f"/proc/{pid}/mem", os.O_RDONLY)
        except OSError as error:
            helper = _linux_memscan_binary()
            if helper:
                try:
                    done = subprocess.run([helper, str(pid)], capture_output=True, text=True, timeout=120)
                    if done.returncode == 0:
                        stats["helper"] = True
                        for line in done.stdout.splitlines():
                            line = line.strip()
                            if re.fullmatch(r"[0-9a-fA-F]{64,192}", line):
                                self._linux_try_literal(line, stats)
                        return stats
                    detail = (done.stderr or '').strip().splitlines()
                    reason = detail[-1][:120] if detail else str(done.returncode)
                    stats["error"] = "内存扫描助手失败：%s" % reason
                except (OSError, subprocess.SubprocessError) as helper_error:
                    stats["error"] = "内存扫描助手不可用：%s" % helper_error
            else:
                reason = error.strerror or str(error)
                stats["error"] = ("无法读取微信进程内存（%s）。请以管理员身份运行（例如 sudo），"
                                  "或配置 scripts/moect_memscan 能力助手后重试。" % reason)
            return stats
        try:
            for start, end in _linux_mappings(pid):
                if len(self.keys) == len(self.salt_index):
                    break
                self._linux_scan_region(fd, start, end, stats)
        finally:
            os.close(fd)
        return stats

    # -- 主路径：Config.Cipher ------------------------------------------
    def scan_process(self, pid: int) -> dict:
        if os.name != 'nt':
            return self.scan_process_linux(pid)
        h = _open(pid)
        if not h:
            return {"error": "OpenProcess 失败（错误码 %d），请用管理员身份运行"
                             % ctypes.get_last_error()}
        stats = {"pid": pid, "needle": 0, "refs": 0, "nodes": 0,
                 "config_objs": 0, "blobs": 0, "candidates": 0, "hit": 0}
        try:
            regions = _regions(h)
            rd = lambda a, s: self._read_checked(h, a, s)

            needle_addrs = set()
            for base, data in _iter_chunks(regions, rd,
                                           overlap=len(CONFIG_CIPHER_NAME) - 1):
                p = data.find(CONFIG_CIPHER_NAME)
                while p >= 0:
                    needle_addrs.add(base + p)
                    p = data.find(CONFIG_CIPHER_NAME, p + 1)
            stats["needle"] = len(needle_addrs)
            if not needle_addrs:
                return stats

            pairs = [struct.pack("<Q", a) + struct.pack("<Q", len(CONFIG_CIPHER_NAME))
                     for a in needle_addrs]
            seen_objs = set()
            for base, data in _iter_chunks(regions, rd, overlap=0x80):
                if len(self.keys) == len(self.salt_index):
                    break
                for pat in pairs:
                    pos = data.find(pat)
                    while pos >= 0:
                        if len(self.keys) == len(self.salt_index):
                            break
                        stats["refs"] += 1
                        node = rd(base + pos - 0x10, 0x50)
                        if node and len(node) >= 0x40:
                            if (_u64(node, 0x10) in needle_addrs
                                    and _u64(node, 0x18) == len(CONFIG_CIPHER_NAME)):
                                cfg = _u64(node, 0x28)
                                if 0x10000 <= cfg < MAX_USER_ADDRESS:
                                    stats["nodes"] += 1
                                    seen_objs.add(cfg)
                                    obj = rd(cfg + 0x88, 0x28)
                                    if obj and len(obj) >= 0x18:
                                        dptr, dlen = _u64(obj, 0x8), _u64(obj, 0x10)
                                        if (0 < dlen <= CONFIG_BLOB_MAX
                                                and 0x10000 <= dptr < MAX_USER_ADDRESS):
                                            blob = rd(dptr, int(dlen))
                                            if blob and len(blob) == dlen:
                                                stats["blobs"] += 1
                                                for kh, sh in _candidates_from_config_blob(blob):
                                                    stats["candidates"] += 1
                                                    stats["hit"] += self._try_key(kh, sh)
                        pos = data.find(pat, pos + 1)
            stats["config_objs"] = len(seen_objs)
        finally:
            kernel32.CloseHandle(h)
        return stats

    # -- 外一条：passphrase --------------------------------------------
    def scan_process_passphrase(self, pid: int) -> int:
        """把 Config.Cipher 里的候选当作 passphrase，逐库派生再校验。

        只有少数 4.1+ 版本会出现这种情况，而且每个候选 × 每个库都要跑一次
        256000 轮 PBKDF2（约 0.1 秒），所以总次数做了上限保护。
        """
        if os.name != 'nt':
            return 0
        h = _open(pid)
        if not h:
            return 0
        hit = 0
        try:
            regions = _regions(h)
            rd = lambda a, s: self._read_checked(h, a, s)
            needle_addrs = set()
            for base, data in _iter_chunks(regions, rd,
                                           overlap=len(CONFIG_CIPHER_NAME) - 1):
                p = data.find(CONFIG_CIPHER_NAME)
                while p >= 0:
                    needle_addrs.add(base + p)
                    p = data.find(CONFIG_CIPHER_NAME, p + 1)
            if not needle_addrs:
                return 0
            pairs = [struct.pack("<Q", a) + struct.pack("<Q", len(CONFIG_CIPHER_NAME))
                     for a in needle_addrs]
            for base, data in _iter_chunks(regions, rd, overlap=0x80):
                if self.keys or self._passphrase_attempts >= 64:
                    break
                for pat in pairs:
                    pos = data.find(pat)
                    while pos >= 0:
                        if self.keys or self._passphrase_attempts >= 64:
                            break
                        node = rd(base + pos - 0x10, 0x50)
                        if node and len(node) >= 0x40:
                            if (_u64(node, 0x10) in needle_addrs
                                    and _u64(node, 0x18) == len(CONFIG_CIPHER_NAME)):
                                cfg = _u64(node, 0x28)
                                if 0x10000 <= cfg < MAX_USER_ADDRESS:
                                    obj = rd(cfg + 0x88, 0x28)
                                    if obj and len(obj) >= 0x18:
                                        dptr, dlen = _u64(obj, 0x8), _u64(obj, 0x10)
                                        if (0 < dlen <= CONFIG_BLOB_MAX
                                                and 0x10000 <= dptr < MAX_USER_ADDRESS):
                                            blob = rd(dptr, int(dlen))
                                            if blob and len(blob) == dlen:
                                                for kh, sh in _candidates_from_config_blob(blob):
                                                    hit += self._try_key(kh, sh, True)
                        pos = data.find(pat, pos + 1)
        finally:
            kernel32.CloseHandle(h)
        return hit

    # -- 回退：4.0.x 明文 raw key ---------------------------------------
    def scan_legacy(self, pid: int) -> int:
        if os.name != 'nt':
            return 0
        h = _open(pid)
        if not h:
            return 0
        hit = 0
        try:
            for base, data in _iter_chunks(_regions(h),lambda a,s:self._read_checked(h,a,s),overlap=200):
                if len(self.keys) == len(self.salt_index):
                    break
                if not data:
                    continue
                for m in HEX_LITERAL_RE.finditer(data):
                    run = m.group(1).decode().lower()
                    if len(run) < 96:
                        continue
                    hit += self._try_key(run[:64], run[64:96])
        finally:
            kernel32.CloseHandle(h)
        return hit

    # -- 对外入口 --------------------------------------------------------
    def extract(self, save_to: str | None = None) -> dict[str, str]:
        self.collect()
        # A new client can discard transient process keys after opening a DB.
        # Reuse only this account's previously saved keys, after validating them
        # against the current database pages (including key rotation).
        if save_to and os.path.isfile(save_to):
            try:
                cached = load_keys(save_to)
                same_account = (isinstance(cached, dict) and isinstance(cached.get('_db_storage'), str) and bool(cached['_db_storage']) and
                    os.path.normcase(os.path.realpath(cached.get('_db_storage', ''))) ==
                    os.path.normcase(os.path.realpath(self.db_storage)))
            except (OSError, ValueError, TypeError):
                same_account = False
            if same_account:
                for item in cached.values():
                    self.cancel()
                    if (isinstance(item, dict) and isinstance(item.get('enc_key'), str)
                            and re.fullmatch(r'[0-9a-fA-F]{64}', item['enc_key'])):
                        salt=item.get('salt')
                        self._try_key(item['enc_key'], salt if isinstance(salt,str) else None)
        self.stats['cached_salts'] = len(self.keys)
        if self.salt_index and len(self.keys) == len(self.salt_index):
            self.stats.update(elapsed=0, resolved=len(self.keys), total_salts=len(self.salt_index))
            if save_to:self.save(save_to)
            return self.keys
        enable_debug_privilege()
        procs = find_weixin_processes()
        if not procs:
            raise RuntimeError("未检测到微信进程，请先启动并登录微信")
        self.progress("检测到 %d 个微信进程" % len(procs))
        self.stats["processes"] = procs
        t0 = time.time()
        for p in procs:
            if len(self.keys) == len(self.salt_index):
                break
            self.progress("扫描进程 PID=%d (%d MB) ..." % (p["pid"], p["mem_kb"] // 1024))
            st = self.scan_process(p["pid"])
            self.stats.setdefault("scan", []).append(st)
            if st.get("error"):
                self.progress("  " + st["error"])
            else:
                self.progress("  Config.Cipher 命中 %d 个密钥（候选 %d）"
                              % (st.get("hit", 0), st.get("candidates", 0)))
        if len(self.keys) != len(self.salt_index):
            self.progress("尝试 4.0.x 兼容路径（明文 raw key 扫描）...")
            for p in procs:
                if len(self.keys) == len(self.salt_index):
                    break
                n = self.scan_legacy(p["pid"])
                if n:
                    self.progress("  PID=%d 命中 %d" % (p["pid"], n))
        if len(self.keys) != len(self.salt_index) and not self.keys:
            # 一条都没命中时才试昂贵的 passphrase 路径（少数 4.1+ 版本内存里
            # 只剩口令，需要按库的 salt 再走 256000 轮 PBKDF2）
            self.progress("尝试 passphrase 路径（较慢）...")
            for p in procs:
                if self.keys:
                    break
                n = self.scan_process_passphrase(p["pid"])
                if n:
                    self.progress("  PID=%d 用 passphrase 派生命中 %d" % (p["pid"], n))
        self.stats["elapsed"] = time.time() - t0
        self.stats["resolved"] = len(self.keys)
        self.stats["total_salts"] = len(self.salt_index)
        if save_to:
            self.save(save_to)
        return self.keys

    # -- 结果保存 / 读取 --------------------------------------------------
    def result_payload(self) -> dict:
        out = {
            "_db_storage": self.db_storage,
            "_resolved": len(self.keys),
            "_total": len(self.salt_index),
        }
        for item in self.db_files:
            salt = item["salt"]
            if salt in self.keys:
                out[item["rel"]] = {"enc_key": self.keys[salt], "salt": salt}
        return out

    def save(self, path: str):
        os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.result_payload(), f, indent=2, ensure_ascii=False)
        self.progress("密钥已保存到 %s" % path)


# ---------------------------------------------------------------------------
# passphrase / 手工密钥支持
# ---------------------------------------------------------------------------
def keys_from_passphrase(passphrase_hex: str, db_storage: str, progress=None) -> dict:
    """已知 32 字节 passphrase 时，逐库派生并校验密钥。"""
    progress = progress or (lambda m: None)
    if len(passphrase_hex) != 64:
        raise ValueError("passphrase 必须是 64 位十六进制字符串")
    ex = KeyExtractor(db_storage, progress)
    ex.collect()
    ph = bytes.fromhex(passphrase_hex)
    for salt_hex in list(ex.salt_index):
        item = ex.salt_index[salt_hex][0]
        key = derive_enc_key(ph, bytes.fromhex(salt_hex))
        if verify_enc_key(key, item["page1"]):
            ex.keys[salt_hex] = key.hex()
    progress("passphrase 派生命中 %d/%d" % (len(ex.keys), len(ex.salt_index)))
    return ex.keys


def load_keys(path: str) -> dict:
    with open(path, encoding="utf-8") as f:
        return json.load(f)


if __name__ == "__main__":
    import sys

    storage = sys.argv[1] if len(sys.argv) > 1 else None
    if not storage:
        from . import paths
        acc = paths.find_account()
        storage = acc["db_storage"] if acc else None
    if not storage:
        print("找不到 db_storage，请传入路径")
        raise SystemExit(1)
    ex = KeyExtractor(storage, progress=lambda m: print("[*]", m))
    ex.extract(save_to="wx4_keys.json")
    print(json.dumps({k: v[:16] + "..." for k, v in ex.keys.items()}, indent=2))
