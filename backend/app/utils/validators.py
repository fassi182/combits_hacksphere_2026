import re


def validate_and_normalize_phone(raw_phone: str) -> str:
    """Validate and normalize Pakistani (+92-3XX-XXXXXXX) or international E.164 phone numbers."""
    if not raw_phone or not isinstance(raw_phone, str):
        raise ValueError("Mobile number is required")

    cleaned = raw_phone.strip()
    if any(ch.isalpha() for ch in cleaned):
        raise ValueError("Mobile number cannot contain letters")

    # Strip spaces, dashes, parentheses
    compact = re.sub(r"[\s\-()]+", "", cleaned)

    # Convert leading 00 to +
    if compact.startswith("00"):
        compact = "+" + compact[2:]

    # Pakistani local format: 03XXXXXXXXX (11 digits)
    if re.fullmatch(r"03\d{9}", compact):
        national = compact[1:]  # 3XXXXXXXXX
        return f"+92-{national[:3]}-{national[3:]}"

    # Pakistani format without +: 923XXXXXXXXX (12 digits)
    if re.fullmatch(r"923\d{9}", compact):
        national = compact[2:]
        return f"+92-{national[:3]}-{national[3:]}"

    # Pakistani format with +: +923XXXXXXXXX
    if re.fullmatch(r"\+923\d{9}", compact):
        national = compact[3:]
        return f"+92-{national[:3]}-{national[3:]}"

    # Reject invalid Pakistani numbers like 01XXXXXXXXX or +921XXXXXXXXX
    if compact.startswith(("0", "92", "+92")):
        raise ValueError(
            "Invalid Pakistani mobile number. Use format 03001234567 or +92-300-1234567"
        )

    # Generic international E.164 (+ followed by 10 to 15 digits, non-zero country code)
    if re.fullmatch(r"\+[1-9]\d{9,14}", compact):
        return compact

    raise ValueError(
        "Invalid mobile number. Enter a valid 11-digit Pakistani mobile (03XX-XXXXXXX) or E.164 number (+...)"
    )
