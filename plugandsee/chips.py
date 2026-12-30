"""STM32 aile tanıma ve GPIO register çözümleme (yalnızca okuma)."""

IDCODE_ADDRS = [0xE0042000, 0x40015800, 0x5C001000, 0xE0044000]

# DEV_ID -> (görünen ad, aile)
DEV = {
    0x440: ("STM32F05x/F030x8", "F0"), 0x444: ("STM32F03x", "F0"), 0x445: ("STM32F04x/F070x6", "F0"),
    0x448: ("STM32F07x", "F0"), 0x442: ("STM32F09x", "F0"),
    0x412: ("STM32F10x (low)", "F1"), 0x410: ("STM32F103 (medium)", "F1"), 0x414: ("STM32F103 (high)", "F1"),
    0x430: ("STM32F103 (XL)", "F1"), 0x418: ("STM32F105/107", "F1"), 0x420: ("STM32F100", "F1"),
    0x428: ("STM32F100 (high)", "F1"), 0x411: ("STM32F2xx", "F2"),
    0x422: ("STM32F302/303", "F3"), 0x432: ("STM32F37x", "F3"), 0x438: ("STM32F303x8/F334", "F3"),
    0x439: ("STM32F301/302x8", "F3"), 0x446: ("STM32F303xE", "F3"),
    0x413: ("STM32F405/407", "F4"), 0x419: ("STM32F42x/43x", "F4"), 0x423: ("STM32F401xB/C", "F4"),
    0x433: ("STM32F401xD/E", "F4"), 0x431: ("STM32F411", "F4"), 0x421: ("STM32F446", "F4"),
    0x434: ("STM32F469/479", "F4"), 0x441: ("STM32F412", "F4"), 0x463: ("STM32F413/423", "F4"),
    0x458: ("STM32F410", "F4"),
    0x449: ("STM32F74x/75x", "F7"), 0x451: ("STM32F76x/77x", "F7"), 0x452: ("STM32F72x/73x", "F7"),
    0x460: ("STM32G07x/08x", "G0"), 0x466: ("STM32G03x/04x", "G0"), 0x467: ("STM32G0Bx/0Cx", "G0"),
    0x456: ("STM32G05x/06x", "G0"),
    0x468: ("STM32G43x/44x", "G4"), 0x469: ("STM32G47x/48x", "G4"), 0x479: ("STM32G49x/4Ax", "G4"),
    0x450: ("STM32H74x/75x", "H7"), 0x480: ("STM32H7Ax/7Bx", "H7"), 0x483: ("STM32H72x/73x", "H7"),
    0x447: ("STM32L07x/08x", "L0"), 0x417: ("STM32L05x/06x", "L0"), 0x425: ("STM32L03x/04x", "L0"),
    0x457: ("STM32L01x/02x", "L0"),
    0x416: ("STM32L1xx", "L1"), 0x429: ("STM32L1xxA", "L1"), 0x427: ("STM32L1xxC", "L1"),
    0x436: ("STM32L1xxD", "L1"), 0x437: ("STM32L1xxE", "L1"),
    0x415: ("STM32L47x/48x", "L4"), 0x435: ("STM32L43x/44x", "L4"), 0x461: ("STM32L49x/4Ax", "L4"),
    0x462: ("STM32L45x/46x", "L4"), 0x464: ("STM32L41x/42x", "L4"), 0x470: ("STM32L4Rx/4Sx", "L4"),
    0x471: ("STM32L4Px/4Qx", "L4"),
    0x495: ("STM32WB55", "WB"), 0x443: ("STM32C011", "C0"), 0x453: ("STM32C031", "C0"),
    0x472: ("STM32L5xx", "L5"), 0x482: ("STM32U575/585", "U5"), 0x484: ("STM32H56x/573", "H5"),
}

GPIO_BASE = {
    "F0": 0x48000000, "F1": 0x40010800, "F2": 0x40020000, "F3": 0x48000000, "F4": 0x40020000,
    "F7": 0x40020000, "G0": 0x50000000, "G4": 0x48000000, "H7": 0x58020000, "L0": 0x50000000,
    "L1": 0x40020000, "L4": 0x48000000, "WB": 0x48000000, "C0": 0x50000000,
    "L5": 0x42020000, "U5": 0x42020000, "H5": 0x42020000,
}

PORTS = "ABCDEFGH"


def identify(word):
    """IDCODE word'ünden (ad, aile) ya da None."""
    return DEV.get(word & 0xFFF) if word not in (0, 0xFFFFFFFF) else None


def port_blocks(family, ports=PORTS):
    """[(port, adres, bayt)]"""
    base = GPIO_BASE.get(family)
    if base is None:
        return []
    size = 0x10 if family == "F1" else 0x18
    return [(p, base + 0x400 * PORTS.index(p), size) for p in ports]


def decode_port(family, port, data):
    """Ham register bloğu -> 16 pin [{n,m,v}] ya da None (port kapalı/kullanılmıyor)."""
    w = [int.from_bytes(data[i:i + 4], "little") for i in range(0, len(data), 4)]
    modes = []
    if family == "F1":
        crl, crh, idr = w[0], w[1], w[2]
        if crl == 0 and crh == 0:
            return None
        for i in range(16):
            c = ((crl if i < 8 else crh) >> (4 * (i % 8))) & 0xF
            if c & 3:
                modes.append("af" if c & 8 else "out")
            else:
                modes.append("an" if c == 0 else "in")
    else:
        moder, idr = w[0], w[4]
        if (moder == 0 and idr == 0) or moder == 0xFFFFFFFF:
            return None
        modes = [("in", "out", "af", "an")[(moder >> (2 * i)) & 3] for i in range(16)]
    return [{"n": f"P{port}{i}", "m": modes[i], "v": (idr >> i) & 1} for i in range(16)]
