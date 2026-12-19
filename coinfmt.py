"""Short coin numbers used everywhere: 1,298,096 -> 1.29M, 12,500 -> 12.5K.
Rounded DOWN so it never shows more coins than there really are."""


def short_coins(n) -> str:
    n = int(n)
    sign = "-" if n < 0 else ""
    n = abs(n)
    for size, suffix in ((1_000_000_000, "B"), (1_000_000, "M"), (1_000, "K")):
        if n >= size:
            val = int(n * 100 // size) / 100
            txt = f"{val:.2f}".rstrip("0").rstrip(".")
            return f"{sign}{txt}{suffix}"
    return f"{sign}{n}"
