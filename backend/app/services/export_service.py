import csv
import io
from pathlib import Path
from typing import Any

import arabic_reshaper
from bidi.algorithm import get_display
from fpdf import FPDF

FONTS_DIR = Path(__file__).resolve().parents[1] / "assets" / "fonts"
NOTO_SANS_PATH = FONTS_DIR / "NotoSans-Regular.ttf"
NOTO_ARABIC_PATH = FONTS_DIR / "NotoSansArabic-Regular.ttf"


def _ur(text: str) -> str:
    """Shape and reorder Urdu/Arabic text for RTL rendering in FPDF."""
    reshaped = arabic_reshaper.reshape(text)
    return get_display(reshaped)


def _fmt_num(value: Any) -> str:
    try:
        num = float(value)
    except (TypeError, ValueError):
        return str(value)
    if num == int(num):
        return str(int(num))
    return f"{num:.2f}".rstrip("0").rstrip(".")


def format_whatsapp_confirmation(order: dict[str, Any]) -> str:
    """Format a customer-ready WhatsApp confirmation message (including v2 diff highlights)."""
    version = int(order.get("order_version", 1))
    header = (
        f"*Order Confirmed (v{version} - UPDATED)*"
        if version > 1
        else f"*Order Confirmation (v{version})*"
    )

    lines = [
        header,
        f"Order ID: {order['order_id']}",
        f"Customer: {order['customer_name']} ({order['customer_phone']})",
        f"Status: {order.get('order_status', 'new').upper()}",
    ]
    if order.get("delivery_date"):
        lines.append(f"Delivery: {order['delivery_date']}")

    diffs = order.get("last_diff") or []
    if version > 1 and diffs:
        lines.append("")
        lines.append("*Changes in this update:*")
        for d in diffs:
            lines.append(f"• [{d.get('type', 'EDIT')}] {d.get('detail', '')}")

    lines.append("")
    lines.append("*Items:*")
    for item in order.get("items", []):
        bulk_tag = " [Bulk Rate]" if item.get("bulk_applied") else ""
        lines.append(
            f"- {item['name']}: {_fmt_num(item['quantity'])} {item['unit']} "
            f"@ Rs {_fmt_num(item['unit_price'])}{bulk_tag} = Rs {_fmt_num(item['line_total'])}"
        )

    lines.append("")
    lines.append(f"Subtotal: Rs {_fmt_num(order.get('subtotal', 0))}")
    if float(order.get("discount", 0)) > 0:
        lines.append(f"Bulk Discount: -Rs {_fmt_num(order.get('discount', 0))}")
    lines.append(f"*Total Payable: Rs {_fmt_num(order.get('total_amount', 0))}*")
    lines.append(
        f"Payment: {order.get('payment_method', 'cash').upper()} ({order.get('payment_status', 'unpaid')})"
    )
    return "\n".join(lines)


def generate_invoice_pdf(order: dict[str, Any], language: str = "en") -> bytes:
    """Generate a valid English or Urdu PDF invoice with highlighted v2 diffs."""
    lang = language.lower().strip()
    is_urdu = lang in ("ur", "urdu")

    pdf = FPDF()
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()

    has_noto_sans = NOTO_SANS_PATH.exists()
    has_noto_arabic = NOTO_ARABIC_PATH.exists()

    if has_noto_sans:
        pdf.add_font("NotoSans", "", str(NOTO_SANS_PATH))
    if has_noto_arabic:
        pdf.add_font("NotoArabic", "", str(NOTO_ARABIC_PATH))

    latin_font = "NotoSans" if has_noto_sans else "Helvetica"
    urdu_font = "NotoArabic" if has_noto_arabic else latin_font

    version = int(order.get("order_version", 1))

    # Header banner
    pdf.set_fill_color(11, 27, 43)
    pdf.set_text_color(234, 244, 251)
    pdf.rect(10, 10, 190, 26, style="F")

    pdf.set_xy(15, 14)
    pdf.set_font(latin_font, "", 16)
    pdf.cell(120, 8, f"Kiryana & Wholesale Store - Invoice v{version}", ln=0)

    if is_urdu and has_noto_arabic:
        pdf.set_font(urdu_font, "", 14)
        pdf.cell(60, 8, _ur("کریانہ اسٹور بل / انوائس"), align="R", ln=1)
    else:
        pdf.ln(8)

    pdf.set_x(15)
    pdf.set_font(latin_font, "", 10)
    pdf.set_text_color(45, 212, 191)
    pdf.cell(
        0,
        6,
        f"Order ID: {order['order_id']}   |   Status: {order.get('order_status', '').upper()}",
        ln=1,
    )

    pdf.ln(8)
    pdf.set_text_color(20, 30, 40)

    # Customer & Order Metadata
    if is_urdu and has_noto_arabic:
        pdf.set_font(urdu_font, "", 11)
        pdf.cell(95, 7, f"{order.get('customer_name', '')}", ln=0)
        pdf.cell(95, 7, _ur("کسٹمر کا نام:"), align="R", ln=1)
        pdf.cell(95, 7, f"{order.get('customer_phone', '')}", ln=0)
        pdf.cell(95, 7, _ur("فون نمبر:"), align="R", ln=1)
        pdf.cell(95, 7, f"{order.get('payment_method', 'cash').upper()}", ln=0)
        pdf.cell(95, 7, _ur("ادائیگی کا طریقہ:"), align="R", ln=1)
    else:
        pdf.set_font(latin_font, "", 10)
        pdf.cell(95, 6, f"Customer: {order.get('customer_name', '')}", ln=0)
        pdf.cell(95, 6, f"Phone: {order.get('customer_phone', '')}", ln=1)
        pdf.cell(95, 6, f"Payment: {order.get('payment_method', 'cash').upper()} ({order.get('payment_status', 'unpaid')})", ln=0)
        pdf.cell(95, 6, f"Date: {str(order.get('created_at', ''))[:19].replace('T', ' ')} UTC", ln=1)

    if order.get("delivery_date"):
        pdf.set_font(latin_font, "", 10)
        pdf.cell(0, 6, f"Delivery Schedule: {order['delivery_date']}", ln=1)

    # Highlighted v2 Diff Block
    diffs = order.get("last_diff") or []
    if version > 1 and diffs:
        pdf.ln(3)
        pdf.set_fill_color(254, 243, 199)  # warm amber highlight
        pdf.set_draw_color(217, 119, 6)
        pdf.set_text_color(120, 53, 15)
        pdf.set_font(latin_font, "", 10)
        title_txt = (
            _ur("تبدیل شدہ تفصیلات (v" + str(version) + ")")
            if is_urdu and has_noto_arabic
            else f"HIGHLIGHTED CHANGES (Invoice v{version})"
        )
        if is_urdu and has_noto_arabic:
            pdf.set_font(urdu_font, "", 10)
            pdf.cell(190, 7, title_txt, border=1, fill=True, align="R", ln=1)
        else:
            pdf.cell(190, 7, title_txt, border=1, fill=True, ln=1)

        pdf.set_font(latin_font, "", 9)
        for d in diffs:
            pdf.cell(190, 6, f"  * [{d.get('type', 'EDIT')}] {d.get('detail', '')}", border="LRB", fill=True, ln=1)
        pdf.set_text_color(20, 30, 40)

    pdf.ln(5)

    # Table Header
    pdf.set_fill_color(22, 52, 79)
    pdf.set_text_color(255, 255, 255)
    if is_urdu and has_noto_arabic:
        pdf.set_font(urdu_font, "", 10)
        pdf.cell(35, 8, _ur("کل قیمت"), border=1, fill=True, align="R")
        pdf.cell(30, 8, _ur("ریٹ"), border=1, fill=True, align="R")
        pdf.cell(30, 8, _ur("مقدار"), border=1, fill=True, align="R")
        pdf.cell(65, 8, _ur("تفصیل"), border=1, fill=True, align="R")
        pdf.cell(30, 8, _ur("کوڈ"), border=1, fill=True, align="C", ln=1)
    else:
        pdf.set_font(latin_font, "", 10)
        pdf.cell(28, 8, "SKU", border=1, fill=True)
        pdf.cell(72, 8, "Item", border=1, fill=True)
        pdf.cell(28, 8, "Qty", border=1, fill=True, align="R")
        pdf.cell(30, 8, "Rate (Rs)", border=1, fill=True, align="R")
        pdf.cell(32, 8, "Total (Rs)", border=1, fill=True, align="R", ln=1)

    # Table Rows
    pdf.set_text_color(20, 30, 40)
    pdf.set_font(latin_font, "", 9)
    diff_skus = {d.get("sku"): d.get("type") for d in diffs if d.get("sku")}

    for item in order.get("items", []):
        sku = item["sku"]
        is_changed = version > 1 and sku in diff_skus
        if is_changed:
            pdf.set_fill_color(254, 249, 195)
        else:
            pdf.set_fill_color(248, 250, 252)

        qty_label = f"{_fmt_num(item['quantity'])} {item['unit']}"
        rate_label = _fmt_num(item["unit_price"]) + (" *" if item.get("bulk_applied") else "")
        total_label = _fmt_num(item["line_total"])
        name_label = item["name"][:34] + (" [UPDATED]" if is_changed else "")

        if is_urdu and has_noto_arabic:
            pdf.cell(35, 8, f"Rs {total_label}", border=1, fill=True, align="R")
            pdf.cell(30, 8, f"Rs {rate_label}", border=1, fill=True, align="R")
            pdf.cell(30, 8, qty_label, border=1, fill=True, align="R")
            pdf.cell(65, 8, name_label, border=1, fill=True, align="L")
            pdf.cell(30, 8, sku, border=1, fill=True, align="C", ln=1)
        else:
            pdf.cell(28, 8, sku, border=1, fill=True)
            pdf.cell(72, 8, name_label, border=1, fill=True)
            pdf.cell(28, 8, qty_label, border=1, fill=True, align="R")
            pdf.cell(30, 8, rate_label, border=1, fill=True, align="R")
            pdf.cell(32, 8, total_label, border=1, fill=True, align="R", ln=1)

    # Totals
    pdf.ln(5)
    subtotal = _fmt_num(order.get("subtotal", 0))
    discount = _fmt_num(order.get("discount", 0))
    total = _fmt_num(order.get("total_amount", 0))

    if is_urdu and has_noto_arabic:
        pdf.set_font(urdu_font, "", 11)
        pdf.cell(130, 7, f"Rs {subtotal}", align="R")
        pdf.cell(60, 7, _ur("ذیلی کل:"), align="R", ln=1)
        pdf.cell(130, 7, f"-Rs {discount}", align="R")
        pdf.cell(60, 7, _ur("تھوک رعایت:"), align="R", ln=1)
        pdf.set_font(urdu_font, "", 13)
        pdf.cell(130, 9, f"Rs {total}", border="T", align="R")
        pdf.cell(60, 9, _ur("واجب الادا کل رقم:"), border="T", align="R", ln=1)
    else:
        pdf.set_font(latin_font, "", 10)
        pdf.cell(158, 7, "Subtotal:", align="R")
        pdf.cell(32, 7, f"Rs {subtotal}", align="R", ln=1)
        pdf.cell(158, 7, "Bulk Discount:", align="R")
        pdf.cell(32, 7, f"-Rs {discount}", align="R", ln=1)
        pdf.set_font(latin_font, "", 12)
        pdf.cell(158, 9, "Total Payable:", border="T", align="R")
        pdf.cell(32, 9, f"Rs {total}", border="T", align="R", ln=1)

    pdf.ln(6)
    pdf.set_font(latin_font, "", 8)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(0, 5, "* Bulk pricing applied deterministically. Generated by Kiryana Store Operations System.", ln=1)

    output = pdf.output()
    return bytes(output)


def export_stock_csv(inventory: list[dict[str, Any]]) -> str:
    """Export current live inventory sheet as CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        ["SKU", "Name", "Category", "Brand", "Unit", "Price (Rs)", "Stock Quantity", "Low Stock Threshold", "Status"]
    )
    for item in inventory:
        status = "OUT OF STOCK" if item.get("is_out_of_stock") else ("LOW STOCK" if item.get("is_low_stock") else "IN STOCK")
        writer.writerow(
            [
                item.get("sku"),
                item.get("name"),
                item.get("category"),
                item.get("brand"),
                item.get("unit"),
                _fmt_num(item.get("price")),
                _fmt_num(item.get("stock_quantity")),
                _fmt_num(item.get("low_stock_threshold")),
                status,
            ]
        )
    return buf.getvalue()


def export_ledger_csv(
    orders: list[dict[str, Any]],
    transactions: list[dict[str, Any]],
    customers: list[dict[str, Any]],
) -> str:
    """Export daily sales & customer credit ledger as CSV."""
    buf = io.StringIO()
    writer = csv.writer(buf)

    writer.writerow(["SECTION", "ID", "Customer ID", "Name / Type", "Payment / Status", "Amount (Rs)", "Details / Balance", "Timestamp"])
    for o in orders:
        writer.writerow(
            [
                "ORDER",
                o.get("order_id"),
                o.get("customer_id"),
                o.get("customer_name"),
                f"{o.get('payment_method', '')}/{o.get('order_status', '')}",
                _fmt_num(o.get("total_amount")),
                f"v{o.get('order_version', 1)} ({len(o.get('items', []))} items)",
                o.get("created_at"),
            ]
        )
    for t in transactions:
        writer.writerow(
            [
                "TRANSACTION",
                t.get("transaction_id"),
                t.get("customer_id"),
                t.get("transaction_type"),
                t.get("payment_method"),
                _fmt_num(t.get("amount")),
                t.get("description"),
                t.get("created_at"),
            ]
        )
    for c in customers:
        writer.writerow(
            [
                "CREDIT_LEDGER",
                c.get("customer_id"),
                c.get("customer_id"),
                c.get("name"),
                c.get("customer_type"),
                _fmt_num(c.get("current_credit_balance")),
                f"Limit: Rs {_fmt_num(c.get('credit_limit'))} | Phone: {c.get('phone')}",
                c.get("updated_at"),
            ]
        )
    return buf.getvalue()
