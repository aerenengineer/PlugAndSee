"""ELF (DWARF) ve .map dosyasından izlenebilir değişkenleri çıkarır."""
import os
import re
import struct
import time
from collections import namedtuple

Var = namedtuple("Var", "name addr type size src typed")

FMT = {"u8": "<B", "i8": "<b", "u16": "<H", "i16": "<h", "u32": "<I", "i32": "<i",
       "u64": "<Q", "i64": "<q", "f32": "<f", "f64": "<d", "bool": "<B", "ptr": "<I"}
SIZE = {k: struct.calcsize(v) for k, v in FMT.items()}

MAX_ARRAY = 32
MAX_LEAVES = 128
_LIB = re.compile(r"(^|[\\/])(Drivers|Middlewares|CMSIS|framework[^\\/]*|newlib|libgcc|cores|FreeRTOS)[\\/]"
                  r"|startup_|syscalls|sysmem|system_stm32|stm32\w+_hal|\.S$", re.I)


def in_ram(a):
    return 0x20000000 <= a < 0x40000000 or 0x10000000 <= a < 0x10010000 or 0x24000000 <= a < 0x24100000


def decode(typ, data):
    v = struct.unpack(FMT[typ], data[:SIZE[typ]])[0]
    if isinstance(v, float) and (v != v or v in (float("inf"), float("-inf"))):
        return None
    return v


class Firmware:
    def __init__(self, path):
        self.path = path
        self.mtime = os.path.getmtime(path)
        self.vars = []
        self.samples = []   # [(flash adresi, 32 bayt)] çipteki yazılımla karşılaştırmak için
        if path.lower().endswith(".map"):
            with open(path, encoding="utf-8", errors="replace") as f:
                self.vars = parse_map(f.read())
        else:
            self._load_elf()
        self.by_name = {v.name: v for v in self.vars}

    def _load_elf(self):
        from elftools.elf.elffile import ELFFile
        with open(self.path, "rb") as f:
            elf = ELFFile(f)
            if elf["e_machine"] != "EM_ARM":
                raise ValueError("not an ARM ELF")
            self.samples = _samples(elf)
            types = _Dwarf(elf).globals if elf.has_dwarf_info() else {}
            seen, out = set(), []
            symtab = elf.get_section_by_name(".symtab")
            for s in symtab.iter_symbols() if symtab else []:
                a, size = s["st_value"], s["st_size"]
                if s["st_info"]["type"] != "STT_OBJECT" or not in_ram(a) or a in seen:
                    continue
                seen.add(a)
                if a in types:
                    name, leaves, src = types[a]
                    for suffix, off, t in leaves:
                        out.append(Var(name + suffix, a + off, t, SIZE[t], src, True))
                elif size in (1, 2, 4):
                    out.append(Var(s.name, a, {1: "u8", 2: "u16", 4: "u32"}[size], size, "", False))
            self.vars = _unique(out)

    def defaults(self, n=8):
        """Hiç seçim yapılmamışsa gösterilecek, kullanıcının kendi dosyalarındaki değişkenler."""
        own = [v for v in self.vars
               if v.typed and v.type != "ptr" and v.src and not _LIB.search(v.src)
               and not v.name.startswith("_")]
        own.sort(key=lambda v: (v.name.count(".") + v.name.count("["), v.addr))
        return [v.name for v in own[:n]]


def _unique(vs):
    count = {}
    for v in vs:
        count[v.name] = count.get(v.name, 0) + 1
    out = []
    for v in vs:
        if count[v.name] > 1:
            tag = os.path.basename(v.src.replace("\\", "/")) or hex(v.addr)
            v = v._replace(name=f"{v.name} ({tag})")
        out.append(v)
    names, final = set(), []
    for v in out:
        if v.name in names:
            v = v._replace(name=f"{v.name} @{v.addr:#x}")
        names.add(v.name)
        final.append(v)
    return sorted(final, key=lambda v: v.name.lower())


def _samples(elf, count=8, size=32):
    segs = []
    for s in elf.iter_segments():
        if s["p_type"] == "PT_LOAD" and s["p_filesz"] >= size and 0x08000000 <= s["p_paddr"] < 0x08400000:
            segs.append((s["p_paddr"], s.data()))
    if not segs:
        return []
    segs.sort()
    out = [(segs[0][0], segs[0][1][:size])]          # vektör tablosu
    total = sum(len(d) for _, d in segs)
    for i in range(1, count):
        pos = total * i // count
        for a, d in segs:
            if pos < len(d):
                off = min(pos, len(d) - size) & ~3
                out.append((a + off, d[off:off + size]))
                break
            pos -= len(d)
    return out


class _Dwarf:
    def __init__(self, elf):
        self.globals = {}
        self.cache = {}
        self.exprs = None
        dw = elf.get_dwarf_info()
        for cu in dw.iter_CUs():
            top = cu.get_top_DIE()
            src = _s(top, "DW_AT_name")
            comp = _s(top, "DW_AT_comp_dir")
            if src and comp and not re.match(r"^([A-Za-z]:|[\\/])", src):
                src = comp + "/" + src
            self._walk(top, src or "", 0)

    def _walk(self, die, src, depth):
        for c in die.iter_children():
            if c.tag == "DW_TAG_variable":
                a = _addr(c)
                if a is None or not in_ram(a):
                    continue
                d = c
                if "DW_AT_specification" in c.attributes:
                    d = c.get_DIE_from_attribute("DW_AT_specification")
                elif "DW_AT_abstract_origin" in c.attributes:
                    d = c.get_DIE_from_attribute("DW_AT_abstract_origin")
                name = _s(d, "DW_AT_name")
                t = c if "DW_AT_type" in c.attributes else d
                if name and "DW_AT_type" in t.attributes:
                    leaves = self._leaves(t.get_DIE_from_attribute("DW_AT_type"), 0)[:MAX_LEAVES]
                    if leaves:
                        self.globals[a] = (name, leaves, src)
            elif depth < 5 and c.has_children and c.tag in (
                    "DW_TAG_subprogram", "DW_TAG_lexical_block", "DW_TAG_namespace"):
                self._walk(c, src, depth + 1)

    def _leaves(self, die, depth):
        key = (die.offset, depth)
        if key in self.cache:
            return self.cache[key]
        self.cache[key] = []          # özyinelemeli tiplere karşı
        r = self._leaves_raw(die, depth)
        self.cache[key] = r
        return r

    def _leaves_raw(self, die, depth):
        tag = die.tag
        if tag in ("DW_TAG_typedef", "DW_TAG_const_type", "DW_TAG_volatile_type", "DW_TAG_atomic_type"):
            if "DW_AT_type" not in die.attributes:
                return []
            return self._leaves(die.get_DIE_from_attribute("DW_AT_type"), depth)
        size = _i(die, "DW_AT_byte_size")
        if tag == "DW_TAG_base_type":
            enc = _i(die, "DW_AT_encoding")
            kind = {2: "bool", 4: "f", 5: "i", 6: "i", 7: "u", 8: "u", 16: "u"}.get(enc)
            t = "bool" if kind == "bool" and size == 1 else f"{kind}{(size or 0) * 8}"
            return [("", 0, t)] if t in FMT else []
        if tag == "DW_TAG_enumeration_type":
            t = f"u{(size or 0) * 8}"
            return [("", 0, t)] if t in FMT else []
        if tag in ("DW_TAG_pointer_type", "DW_TAG_reference_type"):
            return [("", 0, "ptr")]
        if tag == "DW_TAG_array_type":
            el = die.get_DIE_from_attribute("DW_AT_type")
            stride = _type_size(el)
            dims = []
            for c in die.iter_children():
                if c.tag == "DW_TAG_subrange_type":
                    n = _i(c, "DW_AT_count")
                    if n is None:
                        ub = _i(c, "DW_AT_upper_bound")
                        n = 0 if ub is None else ub + 1
                    dims.append(n)
            inner = self._leaves(el, depth + 1)
            if not dims or not stride or not inner:
                return []
            out, total = [], 1
            for n in dims:
                total *= n
            for i in range(min(total, MAX_ARRAY)):
                idx, rest = "", i
                for n in reversed(dims):
                    idx = f"[{rest % n}]" + idx
                    rest //= n
                for s, o, t in inner:
                    out.append((idx + s, i * stride + o, t))
                    if len(out) >= MAX_LEAVES:
                        return out
            return out
        if tag in ("DW_TAG_structure_type", "DW_TAG_class_type", "DW_TAG_union_type") and depth < 4:
            out = []
            for m in die.iter_children():
                if m.tag != "DW_TAG_member" or "DW_AT_type" not in m.attributes:
                    continue
                if "DW_AT_bit_size" in m.attributes or "DW_AT_external" in m.attributes:
                    continue
                off = 0
                loc = m.attributes.get("DW_AT_data_member_location")
                if loc is not None:
                    off = loc.value if isinstance(loc.value, int) else _uleb(loc.value[1:])
                name = _s(m, "DW_AT_name")
                for s, o, t in self._leaves(m.get_DIE_from_attribute("DW_AT_type"), depth + 1):
                    out.append(((f".{name}" if name else "") + s, off + o, t))
                    if len(out) >= MAX_LEAVES:
                        return out
            return out
        return []


def _s(die, attr):
    a = die.attributes.get(attr)
    return a.value.decode("utf-8", "replace") if a and isinstance(a.value, bytes) else None


def _i(die, attr):
    a = die.attributes.get(attr)
    return a.value if a and isinstance(a.value, int) else None


def _uleb(bs):
    r = sh = 0
    for b in bs:
        r |= (b & 0x7F) << sh
        sh += 7
        if not b & 0x80:
            break
    return r


def _addr(die):
    a = die.attributes.get("DW_AT_location")
    if a is None or not isinstance(a.value, list) or not a.value:
        return None
    if a.value[0] == 0x03 and len(a.value) == 5:      # DW_OP_addr
        return int.from_bytes(bytes(a.value[1:5]), "little")
    if a.value[0] in (0xA1, 0xFB):                    # DW_OP_addrx (clang DWARF5)
        try:
            return die.dwarfinfo.get_addr(die.cu, _uleb(a.value[1:]))
        except Exception:
            return None
    return None


def _type_size(die):
    for _ in range(12):
        n = _i(die, "DW_AT_byte_size")
        if n is not None:
            return n
        if die.tag == "DW_TAG_array_type":
            total = _type_size(die.get_DIE_from_attribute("DW_AT_type")) or 0
            for c in die.iter_children():
                if c.tag == "DW_TAG_subrange_type":
                    n = _i(c, "DW_AT_count")
                    total *= n if n is not None else (_i(c, "DW_AT_upper_bound") or -1) + 1
            return total
        if "DW_AT_type" not in die.attributes:
            return None
        die = die.get_DIE_from_attribute("DW_AT_type")
    return None


def parse_map(text):
    """GNU ld .map: tip bilgisi yoktur, boyuta göre işaretsiz varsayılır."""
    out, seen = [], set()
    t = {1: "u8", 2: "u16", 4: "u32"}
    sec = re.compile(r"^ \.(?:bss|data|noinit|RamFunc)\.(\S+)\s+0x([0-9a-fA-F]+)\s+0x([0-9a-fA-F]+)\s+(\S.*)$", re.M)
    for m in sec.finditer(text):
        name, a, size = re.sub(r"\.\d+$", "", m[1]), int(m[2], 16), int(m[3], 16)
        if in_ram(a) and size and a not in seen:
            seen.add(a)
            if size in t:
                out.append(Var(name, a, t[size], size, m[4].strip(), False))
            elif size <= 128 and size % 4 == 0:
                for i in range(0, size, 4):
                    out.append(Var(f"{name}[{i // 4}]", a + i, "u32", 4, m[4].strip(), False))
    for m in re.finditer(r"^ {16}0x([0-9a-fA-F]+) {4,}([A-Za-z_]\w*)\s*$", text, re.M):
        a = int(m[1], 16)
        if in_ram(a) and a not in seen:
            seen.add(a)
            out.append(Var(m[2], a, "u32", 4, "", False))
    return _unique(out)


SKIP_DIRS = {"node_modules", ".git", "AppData", "Drivers", "Middlewares", "$RECYCLE.BIN", "venv", ".venv",
             "site-packages", "__pycache__", "Windows", "Library", ".metadata", ".cache"}


def find_elfs(roots, budget=6.0, depth=8):
    """Olağan proje klasörlerinde .elf arar; en yeniden eskiye."""
    end = time.monotonic() + budget
    found, visited = {}, set()
    queue = [(r, 0) for r in roots if r and os.path.isdir(r)]
    while queue and time.monotonic() < end:
        d, lvl = queue.pop(0)
        real = os.path.realpath(d)
        if real in visited:
            continue
        visited.add(real)
        try:
            with os.scandir(d) as it:
                for e in it:
                    try:
                        if e.is_dir(follow_symlinks=False):
                            if lvl < depth and e.name not in SKIP_DIRS:
                                queue.append((e.path, lvl + 1))
                        elif e.name.lower().endswith(".elf"):
                            found[e.path] = e.stat().st_mtime
                    except OSError:
                        continue
        except OSError:
            continue
    return sorted(found, key=found.get, reverse=True)[:300]


def default_roots():
    h = os.path.expanduser("~")
    r = [os.getcwd()]
    try:
        r += [os.path.join(h, d) for d in os.listdir(h) if d.lower().startswith("stm32cube")]
    except OSError:
        pass
    r += [os.path.join(h, *p) for p in (
        ("Desktop",), ("OneDrive", "Desktop"), ("OneDrive", "Masaüstü"), ("Documents",),
        ("OneDrive", "Documents"), ("OneDrive", "Belgeler"), ("projects",), ("source",), ("Downloads",))]
    return r


def quick_samples(path):
    """Yalnızca flash örneklerini okur (DWARF'a girmeden, hızlı)."""
    from elftools.elf.elffile import ELFFile
    with open(path, "rb") as f:
        elf = ELFFile(f)
        return _samples(elf) if elf["e_machine"] == "EM_ARM" else []
