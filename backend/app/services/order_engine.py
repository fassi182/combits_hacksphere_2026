from datetime import timedelta
from decimal import Decimal, ROUND_HALF_UP
from difflib import SequenceMatcher
import hashlib
import re
from typing import Any, Optional

from app.database.mongodb import to_decimal, utc_now

# Deterministic local South Asian / Urdu quantity words
LOCAL_QUANTITY_WORDS: dict[str, Decimal] = {
    "aadha": Decimal("0.5"),
    "adha": Decimal("0.5"),
    "half": Decimal("0.5"),
    "paao": Decimal("0.25"),
    "pao": Decimal("0.25"),
    "pau": Decimal("0.25"),
    "pauna": Decimal("0.75"),
    "pona": Decimal("0.75"),
    "sawa": Decimal("1.25"),
    "dedh": Decimal("1.5"),
    "daidh": Decimal("1.5"),
    "dhai": Decimal("2.5"),
    "ek": Decimal("1"),
    "one": Decimal("1"),
    "do": Decimal("2"),
    "two": Decimal("2"),
    "teen": Decimal("3"),
    "three": Decimal("3"),
    "chaar": Decimal("4"),
    "char": Decimal("4"),
    "four": Decimal("4"),
    "paanch": Decimal("5"),
    "panch": Decimal("5"),
    "five": Decimal("5"),
}

UNIT_SYNONYMS: dict[str, str] = {
    "kg": "kg",
    "kilo": "kg",
    "kilogram": "kg",
    "kgs": "kg",
    "g": "g",
    "gm": "g",
    "gram": "g",
    "grams": "g",
    "paao": "paao",
    "pao": "paao",
    "pau": "paao",
    "dozen": "dozen",
    "dozens": "dozen",
    "darjan": "dozen",
    "darjen": "dozen",
    "pack": "pack",
    "packs": "pack",
    "packet": "pack",
    "packets": "pack",
    "pkt": "pack",
    "liter": "pack",
    "litre": "pack",
    "l": "pack",
    "piece": "piece",
    "pieces": "piece",
    "pc": "piece",
    "pcs": "piece",
    "egg": "piece",
    "anda": "piece",
    "anday": "piece",
}


def normalize_local_quantity_and_unit(
    raw_qty: Any,
    raw_qty_text: Optional[str],
    raw_unit: Optional[str],
    catalog_unit: Optional[str] = None,
) -> dict[str, Any]:
    """Deterministically normalize local units (dedh=1.5, paao=250g, darjan=12) and convert to catalog unit."""
    qty_text = (raw_qty_text or "").strip().lower()
    unit_raw = (raw_unit or "unknown").strip().lower()
    normalized_unit = UNIT_SYNONYMS.get(unit_raw, unit_raw)

    # Determine base numeric quantity
    qty: Optional[Decimal] = None
    if qty_text:
        for word, val in LOCAL_QUANTITY_WORDS.items():
            if re.search(rf"\b{re.escape(word)}\b", qty_text):
                if word in ("paao", "pao", "pau"):
                    numeric_qty = re.search(r"\d+(?:\.\d+)?", qty_text)
                    if numeric_qty:
                        qty = Decimal(numeric_qty.group(0))
                    elif raw_qty is not None:
                        try:
                            qty = to_decimal(raw_qty)
                        except ValueError:
                            qty = val
                    else:
                        qty = val
                else:
                    qty = val
                if word in ("paao", "pao", "pau") and normalized_unit in ("unknown", "paao"):
                    normalized_unit = "paao"
                break

    if qty is None and raw_qty is not None:
        try:
            qty = to_decimal(raw_qty)
        except ValueError:
            qty = Decimal("1")
    if qty is None:
        qty = Decimal("1")

    notes: list[str] = []
    if qty_text and any(w in qty_text for w in ("dedh", "daidh")):
        notes.append("dedh = 1.5")
    if normalized_unit == "paao" or (qty_text and any(w in qty_text for w in ("paao", "pao", "pau"))):
        notes.append("paao = 250g (0.25 kg)")
    if unit_raw in ("darjan", "darjen"):
        notes.append("darjan = 12")

    # Convert to catalog unit when compatible
    final_qty = qty
    final_unit = normalized_unit
    unit_conflict = False
    conflict_reason = None

    if catalog_unit:
        cat_u = catalog_unit.strip().lower()
        if cat_u == "kg":
            if normalized_unit == "paao":
                # If raw_qty_text said "2 paao", qty=2 -> 2 * 250g = 0.5 kg; if "paao" -> 1 * 0.25 kg
                multiplier = qty if qty != Decimal("0.25") else Decimal("1")
                if qty_text in ("paao", "pao", "pau", "1 paao", "ek paao"):
                    multiplier = Decimal("1")
                final_qty = (multiplier * Decimal("0.25")).quantize(Decimal("0.001"))
                final_unit = "kg"
            elif normalized_unit == "g":
                final_qty = (qty / Decimal("1000")).quantize(Decimal("0.001"))
                final_unit = "kg"
            elif normalized_unit in ("kg", "unknown"):
                final_unit = "kg"
            else:
                unit_conflict = True
                conflict_reason = f"Catalog item is sold in '{cat_u}', not '{normalized_unit}'"

        elif cat_u == "dozen":
            if normalized_unit == "dozen":
                final_unit = "dozen"
            elif normalized_unit in ("piece", "unknown"):
                # e.g. "2 anday" vs "2 dozen anday" -> must ask, never guess!
                unit_conflict = True
                conflict_reason = (
                    f"Ambiguous egg/dozen unit: received '{qty} {normalized_unit}' "
                    f"for item priced per dozen (1 darjan = 12)"
                )
            else:
                unit_conflict = True
                conflict_reason = f"Catalog item is sold by the dozen, not '{normalized_unit}'"

        elif cat_u == "pack":
            if normalized_unit in ("pack", "unknown", "piece"):
                final_unit = "pack"
            else:
                unit_conflict = True
                conflict_reason = f"Catalog item is sold in packs, not '{normalized_unit}'"

    return {
        "quantity": float(final_qty),
        "unit": final_unit,
        "notes": notes,
        "unit_conflict": unit_conflict,
        "conflict_reason": conflict_reason,
    }


def compute_line_price(product: dict[str, Any], quantity: float) -> dict[str, Any]:
    """Deterministically apply catalog daily price and bulk rules."""
    qty_dec = to_decimal(quantity, places=3)
    base_price = to_decimal(product["price"], places=2)
    applied_unit_price = base_price
    bulk_applied = False
    bulk_rule_desc = None

    rules = sorted(
        product.get("bulk_rules", []),
        key=lambda r: float(r.get("min_quantity", 0)),
        reverse=True,
    )
    for rule in rules:
        min_q = to_decimal(rule["min_quantity"], places=3)
        if qty_dec >= min_q:
            applied_unit_price = to_decimal(rule["unit_price"], places=2)
            bulk_applied = applied_unit_price < base_price
            bulk_rule_desc = rule.get("description")
            break

    base_subtotal = (qty_dec * base_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    line_total = (qty_dec * applied_unit_price).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    discount = (base_subtotal - line_total).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return {
        "base_unit_price": float(base_price),
        "unit_price": float(applied_unit_price),
        "bulk_applied": bulk_applied,
        "bulk_rule_description": bulk_rule_desc,
        "base_subtotal": float(base_subtotal),
        "discount": float(discount),
        "line_total": float(line_total),
    }


def _customer_sku_frequency(
    customer: Optional[dict[str, Any]], order_history: list[dict[str, Any]]
) -> dict[str, int]:
    """Count past purchase occurrences per SKU for customer-history ranking."""
    counts: dict[str, int] = {}
    for hist in order_history:
        for item in hist.get("items", []):
            sku = item.get("sku")
            if sku:
                counts[sku] = counts.get(sku, 0) + 1
    if customer:
        for hist in customer.get("purchase_history", []):
            for item in hist.get("items", []):
                sku = item.get("sku")
                if sku:
                    counts[sku] = counts.get(sku, 0) + 1
    return counts


def match_product_candidates(
    query_item: str,
    brand: Optional[str],
    products: list[dict[str, Any]],
    customer: Optional[dict[str, Any]] = None,
    order_history: Optional[list[dict[str, Any]]] = None,
    learned_corrections: Optional[list[dict[str, Any]]] = None,
) -> dict[str, Any]:
    """Fuzzy + semantic matching ranked by learned owner corrections and customer purchase history."""
    q_clean = query_item.strip().lower()
    brand_clean = (brand or "").strip().lower()
    sku_freq = _customer_sku_frequency(customer, order_history or [])
    preferred_brands = [b.lower() for b in (customer or {}).get("preferred_brands", [])]

    # 1. Check learned owner corrections first
    if learned_corrections:
        for corr in learned_corrections:
            phrase = (corr.get("phrase") or "").strip().lower()
            if phrase and (phrase == q_clean or phrase in q_clean):
                target_sku = corr.get("corrected_sku")
                matched_prod = next((p for p in products if p["sku"] == target_sku), None)
                if matched_prod:
                    return {
                        "status": "matched",
                        "product": matched_prod,
                        "candidates": [matched_prod],
                        "match_reason": "learned_owner_correction",
                    }

    # 2. Score every active product
    scored: list[tuple[float, dict[str, Any]]] = []
    for prod in products:
        if not prod.get("is_active", True):
            continue
        score = 0.0
        name_l = prod["name"].lower()
        brand_l = (prod.get("brand") or "").lower()
        aliases_l = [a.lower() for a in prod.get("aliases", [])]
        sku_l = prod["sku"].lower()

        if q_clean == sku_l:
            score += 120.0
        if q_clean in aliases_l:
            score += 80.0
        if any(q_clean in a or a in q_clean for a in aliases_l):
            score += 40.0
        if q_clean in name_l:
            score += 60.0

        # Fuzzy sequence similarity against name and aliases
        best_ratio = max(
            [SequenceMatcher(None, q_clean, name_l).ratio()]
            + [SequenceMatcher(None, q_clean, a).ratio() for a in aliases_l]
        )
        if best_ratio >= 0.55:
            score += best_ratio * 45.0

        # Explicit brand match
        if brand_clean:
            if brand_clean in brand_l or brand_clean in name_l or brand_clean in aliases_l:
                score += 75.0
            else:
                score -= 10.0

        if score <= 25.0:
            continue

        # History & preferred brand tie-breaker boost
        hist_count = sku_freq.get(prod["sku"], 0)
        history_boost = hist_count * 25.0
        brand_boost = 15.0 if brand_l and brand_l in preferred_brands else 0.0
        scored.append((score + history_boost + brand_boost, prod))

    if not scored:
        return {
            "status": "not_found",
            "product": None,
            "candidates": [],
            "match_reason": "no_catalog_match",
        }

    scored.sort(key=lambda pair: pair[0], reverse=True)
    top_score, top_prod = scored[0]

    # Gather close contenders (e.g. "chawal" matches RICE-01 and RICE-02 equally before history)
    contenders = [p for s, p in scored if top_score - s <= 25.0]
    if len(contenders) == 1:
        return {
            "status": "matched",
            "product": top_prod,
            "candidates": contenders,
            "match_reason": (
                "customer_history_ranked"
                if sku_freq.get(top_prod["sku"], 0) > 0
                else "direct_match"
            ),
        }

    # Multiple contenders: if customer history strongly favors top_prod, pick it cleanly!
    top_hist = sku_freq.get(top_prod["sku"], 0)
    second_hist = sku_freq.get(contenders[1]["sku"], 0)
    if top_hist > second_hist:
        return {
            "status": "matched",
            "product": top_prod,
            "candidates": contenders,
            "match_reason": "customer_history_ranked",
        }

    # Check if price differs among contenders (ask ONLY when choice changes price)
    distinct_prices = {float(p["price"]) for p in contenders}
    if len(distinct_prices) <= 1:
        return {
            "status": "matched",
            "product": top_prod,
            "candidates": contenders,
            "match_reason": "same_price_auto_selected",
        }

    return {
        "status": "ambiguous",
        "product": None,
        "candidates": contenders,
        "match_reason": "price_differs_needs_clarification",
    }


def find_substitute_with_diff(
    out_of_stock_product: dict[str, Any],
    needed_qty: float,
    products: list[dict[str, Any]],
) -> Optional[dict[str, Any]]:
    """Find an in-stock substitute in the same category/alias group with exact price difference."""
    target_aliases = set(a.lower() for a in out_of_stock_product.get("aliases", []))
    target_cat = (out_of_stock_product.get("category") or "").lower()
    base_price = to_decimal(out_of_stock_product["price"], places=2)

    candidates: list[tuple[int, dict[str, Any]]] = []
    for prod in products:
        if prod["sku"] == out_of_stock_product["sku"] or not prod.get("is_active", True):
            continue
        if float(prod.get("stock_quantity", 0)) < needed_qty:
            continue

        prod_aliases = set(a.lower() for a in prod.get("aliases", []))
        shared_aliases = len(target_aliases & prod_aliases)
        same_cat = (prod.get("category") or "").lower() == target_cat
        if shared_aliases > 0 or same_cat:
            candidates.append((shared_aliases * 10 + (5 if same_cat else 0), prod))

    if not candidates:
        return None

    candidates.sort(key=lambda c: (c[0], -abs(float(c[1]["price"]) - float(base_price))), reverse=True)
    sub = candidates[0][1]
    sub_price = to_decimal(sub["price"], places=2)
    diff = base_price - sub_price  # positive => substitute is cheaper

    if diff > 0:
        diff_label = f"Rs {int(diff) if diff == int(diff) else float(diff)} cheaper"
    elif diff < 0:
        abs_d = abs(diff)
        diff_label = f"Rs {int(abs_d) if abs_d == int(abs_d) else float(abs_d)} more expensive"
    else:
        diff_label = "same price"

    return {
        "substitute": sub,
        "original_price": float(base_price),
        "substitute_price": float(sub_price),
        "price_diff": float(diff),
        "diff_label": diff_label,
    }


def check_quantity_sanity(
    customer_type: str, product: dict[str, Any], quantity: float
) -> Optional[dict[str, Any]]:
    """Catch unrealistic household quantities (e.g. 500 kg sugar -> ask if they meant 5 kg)."""
    if customer_type != "household":
        return None

    unit = (product.get("unit") or "").lower()
    suspicious = False
    if unit == "kg" and quantity >= 50:
        suspicious = True
    elif unit == "dozen" and quantity >= 20:
        suspicious = True
    elif unit == "pack" and quantity >= 48:
        suspicious = True

    if not suspicious:
        return None

    suggested = quantity
    if quantity >= 100 and quantity % 100 == 0:
        suggested = quantity / 100
    elif quantity >= 50 and quantity % 10 == 0:
        suggested = quantity / 10

    qty_str = str(int(quantity)) if quantity == int(quantity) else str(quantity)
    sug_str = str(int(suggested)) if suggested == int(suggested) else str(suggested)

    return {
        "flag": "quantity_sanity",
        "sku": product["sku"],
        "product_name": product["name"],
        "requested_quantity": quantity,
        "suggested_quantity": suggested,
        "question": (
            f"That is {qty_str} {product['unit']} of {product['name']} for a household order. "
            f"Did you mean {sug_str} {product['unit']}?"
        ),
    }


def compute_order_signature(
    customer_phone: str, transcript: str, items: list[dict[str, Any]]
) -> str:
    """Create a deterministic fingerprint for 2-minute duplicate order detection."""
    if items:
        canonical_items = sorted(
            f"{(i.get('sku') or i.get('item', '')).lower()}:{i.get('quantity')}"
            for i in items
        )
        payload = f"{customer_phone.strip()}|{'|'.join(canonical_items)}"
    else:
        norm_text = re.sub(r"\s+", " ", transcript.strip().lower())
        payload = f"{customer_phone.strip()}|{norm_text}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def is_duplicate_within_window(
    recent_logs: list[dict[str, Any]],
    signature: str,
    window_seconds: int = 120,
) -> Optional[dict[str, Any]]:
    """Return matching prior log if identical order signature appeared within window_seconds."""
    now = utc_now()
    cutoff = now - timedelta(seconds=window_seconds)
    for log in recent_logs:
        extracted = log.get("extracted_data") or {}
        if extracted.get("order_signature") != signature:
            continue
        created_str = log.get("created_at")
        if not created_str:
            continue
        from datetime import datetime

        created_dt = (
            datetime.fromisoformat(created_str)
            if isinstance(created_str, str)
            else created_str
        )
        if created_dt >= cutoff:
            return log
    return None
