import time
from typing import Any, Optional
import uuid

from app.database.mongodb import serialize_document, to_decimal, utc_now
from app.database.repositories import (
    ConflictError,
    InsufficientStockError,
    StoreRepository,
)
from app.models.schemas import (
    CustomerCreditUpdateRequest,
    OrderCreate,
    OrderItemInput,
    OwnerApprovalCreate,
    ProcessingLogCreate,
)
from app.services.export_service import format_whatsapp_confirmation
from app.services.extraction_service import extract_order_input
from app.services.notification_service import send_notification
from app.services.order_engine import (
    check_quantity_sanity,
    compute_line_price,
    compute_order_signature,
    find_substitute_with_diff,
    is_duplicate_within_window,
    match_product_candidates,
    normalize_local_quantity_and_unit,
)


def _format_qty(q: float) -> str:
    return str(int(q)) if float(q) == int(q) else f"{q:.2f}".rstrip("0").rstrip(".")


def _build_totals(items: list[dict[str, Any]]) -> tuple[float, float, float]:
    subtotal = 0.0
    discount = 0.0
    total = 0.0
    for item in items:
        subtotal += float(item.get("base_subtotal", item.get("line_total", 0)))
        discount += float(item.get("item_discount", 0))
        total += float(item.get("line_total", 0))
    return round(subtotal, 2), round(discount, 2), round(total, 2)


def _find_usual_item_from_history(
    query_item: str,
    products: list[dict[str, Any]],
    order_history: list[dict[str, Any]],
) -> Optional[tuple[dict[str, Any], float]]:
    """Find the most recent matching item SKU & quantity from customer order history."""
    q_l = query_item.strip().lower()
    for hist in order_history:
        for h_item in hist.get("items", []):
            sku = h_item.get("sku")
            prod = next((p for p in products if p["sku"] == sku), None)
            if not prod:
                continue
            aliases = [a.lower() for a in prod.get("aliases", [])]
            if (
                q_l in prod["name"].lower()
                or q_l in aliases
                or any(q_l in a or a in q_l for a in aliases)
            ):
                return prod, float(h_item.get("quantity", 1))
    return None


class KiryanaAgentOrchestrator:
    """Coordinates multimodal extraction, customer memory, deterministic pricing, guardrails, and order state."""

    def __init__(self, repo: StoreRepository):
        self.repo = repo
        self.db = repo.db

    def _get_session(self, session_id: str) -> dict[str, Any]:
        doc = self.db.conversations.find_one({"session_id": session_id}, {"_id": 0})
        if doc:
            return serialize_document(doc)
        return {
            "session_id": session_id,
            "pending_questions": [],
            "draft_items": [],
            "draft_payment_method": "cash",
            "draft_source": "text",
            "draft_risk_flags": [],
            "active_order_id": None,
            "messages": [],
        }

    def _save_session(self, session_data: dict[str, Any]) -> None:
        session_id = session_data["session_id"]
        payload = {k: v for k, v in session_data.items() if k != "_id"}
        payload["updated_at"] = utc_now()
        self.db.conversations.update_one(
            {"session_id": session_id},
            {"$set": payload},
            upsert=True,
        )

    def reset_session(self, session_id: str) -> None:
        self.db.conversations.delete_one({"session_id": session_id})

    def _finalize_or_gate_order(
        self,
        customer: dict[str, Any],
        is_new_customer: bool,
        draft_items: list[dict[str, Any]],
        payment_method: str,
        source: str,
        risk_flags: list[str],
        session_data: dict[str, Any],
        trace_steps: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Run credit/fraud gate and either confirm+deduct stock or queue for owner approval."""
        if not draft_items:
            return {
                "reply": "I couldn't find any confirmed items in your order yet. What would you like to order?",
                "order": None,
                "whatsapp_confirmation": None,
                "needs_clarification": True,
                "quick_replies": [],
                "risk_flags": risk_flags,
            }

        subtotal, discount, total_amount = _build_totals(draft_items)
        credit_limit = float(customer.get("credit_limit", 0))
        current_balance = float(customer.get("current_credit_balance", 0))

        # High-value credit from new number OR exceeding credit limit -> owner approval queue
        is_credit = payment_method == "credit"
        needs_credit_approval = False
        approval_reason = None
        approval_risk_type = "credit_limit_exceeded"

        if is_credit:
            if is_new_customer and total_amount >= 5000:
                needs_credit_approval = True
                approval_risk_type = "high_value_credit_new_number"
                approval_reason = (
                    f"New number ({customer['phone']}) requested Rs {total_amount:.0f} order on credit"
                )
            elif current_balance + total_amount > credit_limit:
                needs_credit_approval = True
                approval_risk_type = "credit_limit_exceeded"
                approval_reason = (
                    f"Credit order Rs {total_amount:.0f} exceeds limit Rs {credit_limit:.0f} "
                    f"(current balance Rs {current_balance:.0f})"
                )

        order_items_input = [
            OrderItemInput(
                sku=i["sku"],
                name=i["name"],
                quantity=i["quantity"],
                unit=i["unit"],
                unit_price=i["unit_price"],
                bulk_applied=i.get("bulk_applied", False),
                line_total=i["line_total"],
            )
            for i in draft_items
        ]

        if needs_credit_approval:
            if approval_risk_type not in risk_flags:
                risk_flags.append(approval_risk_type)

            store_id = session_data.get("store_id", "STORE-001")
            pending_order = self.repo.create_order(
                OrderCreate(
                    store_id=store_id,
                    customer_id=customer["customer_id"],
                    customer_name=customer["name"],
                    customer_phone=customer["phone"],
                    items=order_items_input,
                    subtotal=subtotal,
                    discount=discount,
                    total_amount=total_amount,
                    payment_method="credit",
                    payment_status="pending_approval",
                    order_status="pending_approval",
                    source=source if source in ("text", "voice", "image") else "text",
                    order_channel=session_data.get("order_channel", "app"),
                    risk_flags=risk_flags,
                )
            )
            approval = self.repo.create_owner_approval(
                OwnerApprovalCreate(
                    store_id=store_id,
                    order_id=pending_order["order_id"],
                    customer_id=customer["customer_id"],
                    reason=approval_reason or "Credit approval required",
                    risk_type=approval_risk_type,
                    requested_amount=total_amount,
                    metadata={"customer_phone": customer["phone"], "is_new_customer": is_new_customer},
                )
            )
            notif = send_notification(
                database=self.db,
                recipient_phone=customer["phone"],
                body=(
                    f"Your credit order {pending_order['order_id']} (Rs {total_amount:.0f}) "
                    "is pending store owner approval."
                ),
                message_type="order_pending_approval",
                order_id=pending_order["order_id"],
                store_id=store_id,
            )
            trace_steps.append(
                {
                    "step": "credit_fraud_gate",
                    "status": "pending_approval",
                    "approval_id": approval["approval_id"],
                    "reason": approval_reason,
                }
            )
            session_data["pending_questions"] = []
            session_data["draft_items"] = []
            session_data["active_order_id"] = pending_order["order_id"]
            self._save_session(session_data)

            return {
                "reply": (
                    f"Your credit order ({pending_order['order_id']}, total Rs {total_amount:.0f}) "
                    f"requires owner approval ({approval_reason}). "
                    f"It has been added to the Owner Decision Queue and stock will be reserved once approved."
                ),
                "order": pending_order,
                "whatsapp_confirmation": None,
                "notification_receipt": notif,
                "needs_clarification": False,
                "owner_approval": approval,
                "quick_replies": [],
                "risk_flags": risk_flags,
            }

        # Create order in awaiting_confirmation (stock NOT deducted until customer confirms!)
        store_id = session_data.get("store_id", "STORE-001")
        order_channel = session_data.get("order_channel", "app")
        created = self.repo.create_order(
            OrderCreate(
                store_id=store_id,
                customer_id=customer["customer_id"],
                customer_name=customer["name"],
                customer_phone=customer["phone"],
                items=order_items_input,
                subtotal=subtotal,
                discount=discount,
                total_amount=total_amount,
                payment_method=payment_method if payment_method in ("cash", "credit", "online", "cod") else "cash",
                payment_status="unpaid",
                order_status="awaiting_confirmation",
                source=source if source in ("text", "voice", "image") else "text",
                order_channel=order_channel if order_channel in ("app", "whatsapp") else "app",
                risk_flags=risk_flags,
            )
        )

        items_lines = "\n".join(
            f"- {i['name']}: {_format_qty(i['quantity'])} {i['unit']} @ Rs {_format_qty(i['unit_price'])} = Rs {_format_qty(i['line_total'])}"
            for i in draft_items
        )
        discount_note = f"\nBulk Savings: -Rs {_format_qty(discount)}" if discount > 0 else ""
        confirm_prompt = (
            f"Order Summary ({created['order_id']}):\n{items_lines}{discount_note}\n"
            f"Total Payable: Rs {_format_qty(total_amount)} ({payment_method.upper()}).\n"
            f"Reply YES to confirm this order (sent to your WhatsApp {customer['phone']})."
        )

        notif = send_notification(
            database=self.db,
            recipient_phone=customer["phone"],
            body=confirm_prompt,
            message_type="order_confirmation_request",
            order_id=created["order_id"],
            store_id=store_id,
        )

        trace_steps.append(
            {
                "step": "awaiting_customer_confirmation",
                "order_id": created["order_id"],
                "order_channel": order_channel,
                "total_amount": total_amount,
            }
        )

        session_data["pending_questions"] = [
            {
                "type": "final_order_confirmation",
                "order_id": created["order_id"],
                "payment_method": payment_method,
                "total_amount": total_amount,
                "question": confirm_prompt,
                "quick_replies": ["YES, Confirm Order", "Cancel Order"],
            }
        ]
        session_data["draft_items"] = []
        session_data["draft_risk_flags"] = []
        session_data["active_order_id"] = created["order_id"]
        self._save_session(session_data)

        return {
            "reply": confirm_prompt,
            "order": created,
            "whatsapp_confirmation": None,
            "notification_receipt": notif,
            "needs_clarification": True,
            "awaiting_confirmation": True,
            "quick_replies": ["YES, Confirm Order", "Cancel Order"],
            "risk_flags": risk_flags,
        }

    def _ask_next_question(
        self,
        session_data: dict[str, Any],
        prefix_notes: list[str],
    ) -> dict[str, Any]:
        """Ask strictly ONE clear question at a time from pending_questions."""
        questions = session_data.get("pending_questions", [])
        current_q = questions[0]
        self._save_session(session_data)

        prefix = (" ".join(prefix_notes) + "\n\n") if prefix_notes else ""
        return {
            "reply": f"{prefix}{current_q['question']}",
            "order": None,
            "whatsapp_confirmation": None,
            "needs_clarification": True,
            "pending_question": current_q,
            "quick_replies": current_q.get("quick_replies", []),
            "risk_flags": session_data.get("draft_risk_flags", []),
        }

    def _handle_pending_question_reply(
        self,
        raw_text: str,
        extracted: dict[str, Any],
        session_data: dict[str, Any],
        customer: dict[str, Any],
        is_new_customer: bool,
        products: list[dict[str, Any]],
        trace_steps: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Resolve the single active clarifying question and advance or finalize."""
        questions = list(session_data.get("pending_questions", []))
        active_q = questions.pop(0)
        q_type = active_q["type"]
        answer_l = (raw_text or extracted.get("transcript_or_ocr_text") or "").strip().lower()
        draft_items: list[dict[str, Any]] = list(session_data.get("draft_items", []))
        risk_flags: list[str] = list(session_data.get("draft_risk_flags", []))

        is_yes = any(
            w in answer_l
            for w in ("yes", "haan", "han", "ok", "okay", "sure", "confirm", "same", "theek", "ji", "add")
        )
        is_no = any(
            w in answer_l for w in ("no", "nahi", "na", "skip", "cancel", "ignore", "dont", "don't")
        )

        if q_type == "final_order_confirmation":
            order_id = active_q["order_id"]
            store_id = session_data.get("store_id", "STORE-001")
            if is_no and not is_yes:
                cancelled = self.repo.update_order_status(order_id, "cancelled")
                notif = send_notification(
                    database=self.db,
                    recipient_phone=customer["phone"],
                    body=f"Order {order_id} has been cancelled as requested.",
                    message_type="order_cancelled",
                    order_id=order_id,
                    store_id=store_id,
                )
                session_data["pending_questions"] = []
                session_data["draft_items"] = []
                self._save_session(session_data)
                return {
                    "reply": f"Order {order_id} has been cancelled.",
                    "order": cancelled,
                    "whatsapp_confirmation": None,
                    "notification_receipt": notif,
                    "needs_clarification": False,
                    "quick_replies": [],
                    "risk_flags": risk_flags,
                }

            if not is_yes:
                questions.insert(0, active_q)
                session_data["pending_questions"] = questions
                return self._ask_next_question(
                    session_data,
                    ["Please reply YES to confirm or Cancel to cancel your order."],
                )

            try:
                confirmed = self.repo.confirm_order_and_deduct_stock(order_id)
            except InsufficientStockError as exc:
                return {
                    "reply": f"Could not confirm order due to stock change: {exc}",
                    "order": self.repo.get_order_by_id(order_id),
                    "whatsapp_confirmation": None,
                    "needs_clarification": True,
                    "quick_replies": [],
                    "risk_flags": risk_flags + ["stock_conflict"],
                }

            pm = active_q.get("payment_method", "cash")
            total_amount = float(active_q.get("total_amount", confirmed["total_amount"]))
            if pm == "credit" and total_amount > 0:
                self.repo.update_customer_credit(
                    customer["customer_id"],
                    CustomerCreditUpdateRequest(
                        amount=total_amount,
                        transaction_type="credit",
                        payment_method="credit",
                        description=f"Order {confirmed['order_id']} on credit",
                        order_id=confirmed["order_id"],
                    ),
                )

            wa_text = format_whatsapp_confirmation(confirmed)
            notif = send_notification(
                database=self.db,
                recipient_phone=customer["phone"],
                body=wa_text,
                message_type="order_confirmation",
                order_id=confirmed["order_id"],
                store_id=store_id,
            )
            trace_steps.append(
                {
                    "step": "order_confirmed",
                    "order_id": confirmed["order_id"],
                    "total_amount": confirmed["total_amount"],
                }
            )
            session_data["pending_questions"] = []
            session_data["draft_items"] = []
            session_data["draft_risk_flags"] = []
            session_data["active_order_id"] = confirmed["order_id"]
            self._save_session(session_data)

            return {
                "reply": (
                    f"Order {confirmed['order_id']} confirmed! Stock reserved and invoice ready. "
                    f"Total: Rs {_format_qty(confirmed['total_amount'])}."
                ),
                "order": confirmed,
                "whatsapp_confirmation": wa_text,
                "notification_receipt": notif,
                "needs_clarification": False,
                "quick_replies": [],
                "risk_flags": risk_flags,
            }

        if q_type == "duplicate_confirmation":
            if is_no and not is_yes:
                session_data["pending_questions"] = []
                session_data["draft_items"] = []
                self._save_session(session_data)
                return {
                    "reply": "Got it — I cancelled the duplicate order so you won't be double-charged.",
                    "order": None,
                    "whatsapp_confirmation": None,
                    "needs_clarification": False,
                    "quick_replies": [],
                    "risk_flags": risk_flags,
                }
            # Proceed if confirmed
            trace_steps.append({"step": "duplicate_confirmed_by_customer"})

        elif q_type == "quantity_sanity":
            sku = active_q["sku"]
            prod = next((p for p in products if p["sku"] == sku), None)
            if prod:
                # Parse explicit number if user typed e.g. "5 kg" or "yes"
                chosen_qty = active_q["suggested_quantity"]
                if extracted.get("items"):
                    chosen_qty = float(extracted["items"][0].get("quantity") or chosen_qty)
                elif extracted.get("clarification_value"):
                    import re
                    m = re.search(r"(\d+(?:\.\d+)?)", str(extracted["clarification_value"]))
                    if m:
                        chosen_qty = float(m.group(1))
                elif not is_yes:
                    import re
                    m = re.search(r"(\d+(?:\.\d+)?)", answer_l)
                    if m:
                        chosen_qty = float(m.group(1))

                if float(prod.get("stock_quantity", 0)) < chosen_qty:
                    sub = find_substitute_with_diff(prod, chosen_qty, products)
                    if sub:
                        questions.insert(
                            0,
                            {
                                "type": "substitute_offer",
                                "original_sku": prod["sku"],
                                "substitute_sku": sub["substitute"]["sku"],
                                "quantity": chosen_qty,
                                "question": (
                                    f"{prod['name']} only has {_format_qty(prod['stock_quantity'])} {prod['unit']} left. "
                                    f"{sub['substitute']['name']} is available and is {sub['diff_label']}. OK?"
                                ),
                                "quick_replies": [
                                    f"Yes, use {sub['substitute']['name']}",
                                    "Skip this item",
                                ],
                            },
                        )
                else:
                    pricing = compute_line_price(prod, chosen_qty)
                    draft_items.append(
                        {
                            "sku": prod["sku"],
                            "name": prod["name"],
                            "quantity": chosen_qty,
                            "unit": prod["unit"],
                            "unit_price": pricing["unit_price"],
                            "base_subtotal": pricing["base_subtotal"],
                            "item_discount": pricing["discount"],
                            "bulk_applied": pricing["bulk_applied"],
                            "line_total": pricing["line_total"],
                        }
                    )

        elif q_type == "unit_conflict":
            sku = active_q["sku"]
            prod = next((p for p in products if p["sku"] == sku), None)
            if prod:
                import re
                m = re.search(r"(\d+(?:\.\d+)?)", answer_l)
                qty_val = float(m.group(1)) if m else float(active_q.get("raw_quantity", 1))
                if "dozen" in answer_l or "darjan" in answer_l:
                    final_qty = qty_val
                elif "egg" in answer_l or "piece" in answer_l or "anda" in answer_l:
                    # Convert pieces to dozen fraction accurately (12 pieces = 1 dozen)
                    final_qty = round(qty_val / 12.0, 3)
                else:
                    final_qty = qty_val

                pricing = compute_line_price(prod, final_qty)
                draft_items.append(
                    {
                        "sku": prod["sku"],
                        "name": prod["name"],
                        "quantity": final_qty,
                        "unit": prod["unit"],
                        "unit_price": pricing["unit_price"],
                        "base_subtotal": pricing["base_subtotal"],
                        "item_discount": pricing["discount"],
                        "bulk_applied": pricing["bulk_applied"],
                        "line_total": pricing["line_total"],
                    }
                )

        elif q_type == "substitute_offer":
            if is_yes or (active_q.get("substitute_name", "").lower() in answer_l):
                sub_prod = next(
                    (p for p in products if p["sku"] == active_q["substitute_sku"]), None
                )
                if sub_prod:
                    qty = float(active_q["quantity"])
                    pricing = compute_line_price(sub_prod, qty)
                    draft_items.append(
                        {
                            "sku": sub_prod["sku"],
                            "name": sub_prod["name"],
                            "quantity": qty,
                            "unit": sub_prod["unit"],
                            "unit_price": pricing["unit_price"],
                            "base_subtotal": pricing["base_subtotal"],
                            "item_discount": pricing["discount"],
                            "bulk_applied": pricing["bulk_applied"],
                            "line_total": pricing["line_total"],
                        }
                    )
            trace_steps.append(
                {"step": "substitute_decision", "accepted": not is_no}
            )

        elif q_type == "confirm_usual":
            prod = next((p for p in products if p["sku"] == active_q["sku"]), None)
            if prod and not is_no:
                qty = float(active_q["quantity"])
                pricing = compute_line_price(prod, qty)
                draft_items.append(
                    {
                        "sku": prod["sku"],
                        "name": prod["name"],
                        "quantity": qty,
                        "unit": prod["unit"],
                        "unit_price": pricing["unit_price"],
                        "base_subtotal": pricing["base_subtotal"],
                        "item_discount": pricing["discount"],
                        "bulk_applied": pricing["bulk_applied"],
                        "line_total": pricing["line_total"],
                    }
                )

        elif q_type == "same_as_last_time":
            if is_no and not is_yes:
                session_data["pending_questions"] = []
                session_data["draft_items"] = []
                self._save_session(session_data)
                return {
                    "reply": "Okay, no problem! Please tell me what items you would like today.",
                    "order": None,
                    "whatsapp_confirmation": None,
                    "needs_clarification": False,
                    "quick_replies": [],
                    "risk_flags": risk_flags,
                }
            # Validate stock for last-order items now
            for hist_item in active_q.get("last_items", []):
                prod = next((p for p in products if p["sku"] == hist_item["sku"]), None)
                if not prod:
                    continue
                qty = float(hist_item["quantity"])
                if float(prod.get("stock_quantity", 0)) < qty:
                    sub = find_substitute_with_diff(prod, qty, products)
                    if sub:
                        questions.append(
                            {
                                "type": "substitute_offer",
                                "original_sku": prod["sku"],
                                "substitute_sku": sub["substitute"]["sku"],
                                "substitute_name": sub["substitute"]["name"],
                                "quantity": qty,
                                "question": (
                                    f"{prod['name']} is out of stock. "
                                    f"{sub['substitute']['name']} is available and is {sub['diff_label']} "
                                    f"(Rs {_format_qty(sub['substitute_price'])} vs Rs {_format_qty(sub['original_price'])}). OK?"
                                ),
                                "quick_replies": [
                                    f"Yes, use {sub['substitute']['name']}",
                                    "Skip this item",
                                ],
                            }
                        )
                else:
                    pricing = compute_line_price(prod, qty)
                    draft_items.append(
                        {
                            "sku": prod["sku"],
                            "name": prod["name"],
                            "quantity": qty,
                            "unit": prod["unit"],
                            "unit_price": pricing["unit_price"],
                            "base_subtotal": pricing["base_subtotal"],
                            "item_discount": pricing["discount"],
                            "bulk_applied": pricing["bulk_applied"],
                            "line_total": pricing["line_total"],
                        }
                    )

        elif q_type == "ambiguous_item":
            chosen_prod = None
            for cand in active_q.get("candidates", []):
                if (
                    cand["sku"].lower() in answer_l
                    or cand["name"].lower() in answer_l
                    or cand.get("brand", "").lower() in answer_l
                ):
                    chosen_prod = next((p for p in products if p["sku"] == cand["sku"]), None)
                    break
            if not chosen_prod:
                # Re-ask cleanly if answer didn't match any option
                questions.insert(0, active_q)
                session_data["pending_questions"] = questions
                return self._ask_next_question(session_data, ["Please select one of the options:"])

            qty = float(active_q["quantity"])
            if float(chosen_prod.get("stock_quantity", 0)) < qty:
                sub = find_substitute_with_diff(chosen_prod, qty, products)
                if sub:
                    questions.insert(
                        0,
                        {
                            "type": "substitute_offer",
                            "original_sku": chosen_prod["sku"],
                            "substitute_sku": sub["substitute"]["sku"],
                            "substitute_name": sub["substitute"]["name"],
                            "quantity": qty,
                            "question": (
                                f"{chosen_prod['name']} is out of stock. "
                                f"{sub['substitute']['name']} is {sub['diff_label']}. OK?"
                            ),
                            "quick_replies": [
                                f"Yes, use {sub['substitute']['name']}",
                                "Skip this item",
                            ],
                        },
                    )
            else:
                pricing = compute_line_price(chosen_prod, qty)
                draft_items.append(
                    {
                        "sku": chosen_prod["sku"],
                        "name": chosen_prod["name"],
                        "quantity": qty,
                        "unit": chosen_prod["unit"],
                        "unit_price": pricing["unit_price"],
                        "base_subtotal": pricing["base_subtotal"],
                        "item_discount": pricing["discount"],
                        "bulk_applied": pricing["bulk_applied"],
                        "line_total": pricing["line_total"],
                    }
                )

        session_data["draft_items"] = draft_items
        session_data["pending_questions"] = questions
        session_data["draft_risk_flags"] = risk_flags

        if questions:
            return self._ask_next_question(session_data, [])

        return self._finalize_or_gate_order(
            customer=customer,
            is_new_customer=is_new_customer,
            draft_items=draft_items,
            payment_method=session_data.get("draft_payment_method", "cash"),
            source=session_data.get("draft_source", "text"),
            risk_flags=risk_flags,
            session_data=session_data,
            trace_steps=trace_steps,
        )

    def _handle_post_confirmation_edit(
        self,
        customer: dict[str, Any],
        extracted: dict[str, Any],
        products: list[dict[str, Any]],
        session_data: dict[str, Any],
        trace_steps: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """Apply partial line edits (or block & alert owner if already packed)."""
        customer_orders = self.repo.list_orders(
            customer_id=customer["customer_id"],
            store_id=session_data.get("store_id"),
            limit=10,
        )
        target_order = next(
            (o for o in customer_orders if o.get("order_status") != "cancelled"), None
        )
        if not target_order:
            return {
                "reply": "I couldn't find an active order to edit. Would you like to place a new order?",
                "order": None,
                "whatsapp_confirmation": None,
                "needs_clarification": False,
                "quick_replies": [],
                "risk_flags": [],
            }

        status = target_order.get("order_status")
        transcript = extracted.get("transcript_or_ocr_text", "")
        if status in ("packed", "delivered"):
            approval = self.repo.create_owner_approval(
                OwnerApprovalCreate(
                    store_id=target_order.get("store_id", "STORE-001"),
                    order_id=target_order["order_id"],
                    customer_id=customer["customer_id"],
                    reason=f"Edit attempted after order marked '{status}': \"{transcript}\"",
                    risk_type="packed_order_edit",
                    requested_amount=float(target_order.get("total_amount", 0)),
                    metadata={"requested_edit": transcript, "order_status": status},
                )
            )
            trace_steps.append(
                {
                    "step": "packed_order_guard",
                    "blocked": True,
                    "order_id": target_order["order_id"],
                    "approval_id": approval["approval_id"],
                }
            )
            return {
                "reply": (
                    f"Order {target_order['order_id']} is already marked '{status}', so it cannot be edited silently. "
                    f"I have alerted the store owner for review (Request {approval['approval_id']})."
                ),
                "order": target_order,
                "whatsapp_confirmation": None,
                "needs_clarification": False,
                "owner_approval": approval,
                "quick_replies": [],
                "risk_flags": ["packed_edit_blocked"],
            }

        # Apply edits ONLY to affected lines
        current_items = [dict(i) for i in target_order.get("items", [])]
        new_delivery_date = target_order.get("delivery_date")
        line_diffs: list[dict[str, Any]] = []

        for action_obj in extracted.get("edit_actions", []):
            act = action_obj.get("action")
            target_text = (action_obj.get("target_item") or "").strip()

            if act == "change_delivery_date":
                new_del = action_obj.get("new_delivery_date") or "tomorrow"
                line_diffs.append(
                    {
                        "type": "DELIVERY_CHANGED",
                        "sku": None,
                        "detail": f"Delivery updated to: {new_del}",
                    }
                )
                new_delivery_date = new_del
                continue

            # Find target line in current_items via product match
            matched_idx = None
            if target_text:
                m_res = match_product_candidates(
                    target_text, None, products, customer=customer
                )
                target_sku = m_res["product"]["sku"] if m_res["product"] else None
                for idx, line in enumerate(current_items):
                    if (target_sku and line["sku"] == target_sku) or (
                        target_text.lower() in line["name"].lower()
                    ):
                        matched_idx = idx
                        break

            if act == "remove" and matched_idx is not None:
                removed = current_items.pop(matched_idx)
                line_diffs.append(
                    {
                        "type": "REMOVED",
                        "sku": removed["sku"],
                        "detail": f"Removed {removed['name']} ({_format_qty(removed['quantity'])} {removed['unit']})",
                    }
                )

            elif act == "update_quantity" and matched_idx is not None:
                line = current_items[matched_idx]
                prod = next((p for p in products if p["sku"] == line["sku"]), None)
                if prod:
                    norm = normalize_local_quantity_and_unit(
                        action_obj.get("new_quantity"),
                        str(action_obj.get("new_quantity") or ""),
                        action_obj.get("new_unit"),
                        catalog_unit=prod["unit"],
                    )
                    new_qty = norm["quantity"]
                    old_qty = float(line["quantity"])
                    pricing = compute_line_price(prod, new_qty)
                    line["quantity"] = new_qty
                    line["unit_price"] = pricing["unit_price"]
                    line["bulk_applied"] = pricing["bulk_applied"]
                    line["line_total"] = pricing["line_total"]
                    line["base_subtotal"] = pricing["base_subtotal"]
                    line["item_discount"] = pricing["discount"]
                    line_diffs.append(
                        {
                            "type": "UPDATED",
                            "sku": prod["sku"],
                            "detail": (
                                f"Updated {prod['name']}: {_format_qty(old_qty)} -> "
                                f"{_format_qty(new_qty)} {prod['unit']} (Rs {_format_qty(pricing['line_total'])})"
                            ),
                        }
                    )

            elif act == "add" and target_text:
                m_res = match_product_candidates(target_text, None, products, customer=customer)
                if m_res["product"]:
                    prod = m_res["product"]
                    norm = normalize_local_quantity_and_unit(
                        action_obj.get("new_quantity") or 1,
                        str(action_obj.get("new_quantity") or "1"),
                        action_obj.get("new_unit"),
                        catalog_unit=prod["unit"],
                    )
                    qty = norm["quantity"]
                    pricing = compute_line_price(prod, qty)
                    current_items.append(
                        {
                            "sku": prod["sku"],
                            "name": prod["name"],
                            "quantity": qty,
                            "unit": prod["unit"],
                            "unit_price": pricing["unit_price"],
                            "bulk_applied": pricing["bulk_applied"],
                            "line_total": pricing["line_total"],
                            "base_subtotal": pricing["base_subtotal"],
                            "item_discount": pricing["discount"],
                        }
                    )
                    line_diffs.append(
                        {
                            "type": "ADDED",
                            "sku": prod["sku"],
                            "detail": f"Added {prod['name']} ({_format_qty(qty)} {prod['unit']})",
                        }
                    )

        # Recompute base_subtotal & item_discount for untouched lines accurately
        for line in current_items:
            if "base_subtotal" not in line:
                prod = next((p for p in products if p["sku"] == line["sku"]), None)
                if prod:
                    p_info = compute_line_price(prod, float(line["quantity"]))
                    line["base_subtotal"] = p_info["base_subtotal"]
                    line["item_discount"] = p_info["discount"]

        subtotal, discount, total_amount = _build_totals(current_items)
        try:
            updated_order = self.repo.apply_order_edit(
                order_id=target_order["order_id"],
                updated_items=current_items,
                subtotal=subtotal,
                discount=discount,
                total_amount=total_amount,
                line_diffs=line_diffs,
                delivery_date=new_delivery_date,
            )
        except ConflictError as exc:
            return {
                "reply": str(exc),
                "order": target_order,
                "whatsapp_confirmation": None,
                "needs_clarification": False,
                "quick_replies": [],
                "risk_flags": ["packed_edit_blocked"],
            }

        wa_text = format_whatsapp_confirmation(updated_order)
        notif = send_notification(
            database=self.db,
            recipient_phone=customer["phone"],
            body=wa_text,
            message_type="order_v2_update",
            order_id=updated_order["order_id"],
            store_id=updated_order.get("store_id", "STORE-001"),
        )
        diff_summary = "; ".join(d["detail"] for d in line_diffs) if line_diffs else "Order updated"
        trace_steps.append(
            {
                "step": "post_confirm_edit_applied",
                "order_id": updated_order["order_id"],
                "version": updated_order["order_version"],
                "diffs": line_diffs,
            }
        )
        return {
            "reply": (
                f"Invoice v{updated_order['order_version']} issued for {updated_order['order_id']}! "
                f"Changes: {diff_summary}. New Total: Rs {_format_qty(updated_order['total_amount'])}."
            ),
            "order": updated_order,
            "whatsapp_confirmation": wa_text,
            "notification_receipt": notif,
            "needs_clarification": False,
            "quick_replies": [],
            "risk_flags": [],
        }

    def process_turn(
        self,
        customer_phone: str,
        customer_name: Optional[str] = None,
        customer_type: str = "household",
        payment_method: str = "cash",
        input_type: str = "text",
        text: Optional[str] = None,
        media_bytes: Optional[bytes] = None,
        media_mime_type: Optional[str] = None,
        session_id: Optional[str] = None,
        store_id: str = "STORE-001",
        order_channel: str = "app",
    ) -> dict[str, Any]:
        """Process one customer turn (text, voice note, or handwritten photo) end-to-end."""
        started = time.perf_counter()
        target_store_id = (store_id or "STORE-001").strip().upper()

        customer, is_new_customer = self.repo.get_or_create_customer_by_phone(
            phone=customer_phone,
            name=customer_name or "Walk-in Customer",
            customer_type=customer_type,
        )

        # Resume active awaiting_confirmation/clarification session for this phone if session_id not supplied
        if session_id:
            sid = session_id
        else:
            existing_pending = self.db.conversations.find_one(
                {
                    "customer_phone": customer["phone"],
                    "pending_questions.0": {"$exists": True},
                },
                sort=[("updated_at", -1)],
            )
            sid = (
                existing_pending["session_id"]
                if existing_pending
                else f"wa-{customer['phone']}-{target_store_id}"
            )

        session_data = self._get_session(sid)
        if not session_data.get("pending_questions"):
            session_data["store_id"] = target_store_id
            session_data["order_channel"] = (
                order_channel if order_channel in ("app", "whatsapp") else "app"
            )
        else:
            target_store_id = session_data.get("store_id", target_store_id)
        session_data["customer_phone"] = customer["phone"]
        history_bundle = self.repo.get_customer_history(customer["customer_id"])
        order_history = history_bundle["order_history"]
        products = self.repo.list_products(active_only=True, store_id=target_store_id)
        learned_corrections = self.repo.list_matching_corrections()
        trace_steps: list[dict[str, Any]] = [
            {
                "step": "customer_memory_lookup",
                "customer_id": customer["customer_id"],
                "customer_type": customer["customer_type"],
                "is_new_customer": is_new_customer,
                "past_orders_count": len(order_history),
                "credit_limit": customer.get("credit_limit", 0),
                "current_credit_balance": customer.get("current_credit_balance", 0),
                "preferred_brands": customer.get("preferred_brands", []),
            }
        ]

        # Provide active pending question context to Gemini if waiting for clarification
        pending_qs = session_data.get("pending_questions", [])
        context_str = pending_qs[0]["question"] if pending_qs else None

        llm_started = time.perf_counter()
        extracted, token_usage = extract_order_input(
            input_type=input_type,
            text=text,
            media_bytes=media_bytes,
            media_mime_type=media_mime_type,
            catalog_hints=products,
            conversation_context=context_str,
        )
        llm_ms = round((time.perf_counter() - llm_started) * 1000, 2)
        transcript = extracted.get("transcript_or_ocr_text") or text or ""
        trace_steps.insert(
            0,
            {
                "step": "gemini_extraction",
                "model": extracted.pop("_model", "gemini"),
                "input_type": input_type,
                "detected_language": extracted.get("detected_language"),
                "intent": extracted.get("intent"),
                "is_order_related": extracted.get("is_order_related", True),
                "gemini_latency_ms": llm_ms,
                "token_usage": token_usage,
                "transcript": transcript,
            },
        )

        # Effective payment method
        pref = extracted.get("payment_preference", "unspecified")
        effective_payment = (
            "credit"
            if (payment_method == "credit" or pref == "credit")
            else (payment_method or "cash")
        )
        session_data["draft_payment_method"] = effective_payment
        session_data["draft_source"] = input_type

        intent = extracted.get("intent", "new_order")
        risk_flags: list[str] = []
        result_payload: dict[str, Any] = {}
        pending_answer = ""
        if text or transcript:
            pending_answer = (text or transcript).strip().lower()
        pending_option_terms: list[str] = []
        if pending_qs:
            active_question = pending_qs[0]
            pending_option_terms.extend(
                str(option).strip().lower()
                for option in active_question.get("quick_replies", [])
                if option
            )
            if active_question.get("type") == "ambiguous_item":
                for candidate in active_question.get("candidates", []):
                    pending_option_terms.extend(
                        str(candidate.get(field) or "").strip().lower()
                        for field in ("sku", "name", "brand")
                    )
            if active_question.get("type") == "substitute_offer":
                pending_option_terms.append(
                    str(active_question.get("substitute_name") or "").strip().lower()
                )
        pending_option_selected = any(
            term and term in pending_answer for term in pending_option_terms
        )
        appendable_question_types = {
            "ambiguous_item",
            "unit_conflict",
            "quantity_sanity",
            "substitute_offer",
            "confirm_usual",
        }
        append_to_pending_draft = bool(
            pending_qs
            and pending_qs[0].get("type") in appendable_question_types
            and intent == "new_order"
            and extracted.get("items")
            and not pending_option_selected
            and extracted.get("confirmation_reply") not in (
                "clarification_answer",
                "substitute_accept",
            )
            and not extracted.get("clarification_value")
        )
        if append_to_pending_draft:
            risk_flags.extend(session_data.get("draft_risk_flags", []))
            trace_steps.append(
                {"step": "new_items_added_to_pending_draft", "item_count": len(extracted["items"])}
            )

        try:
            # 0. Non-order personal chat filter (for WhatsApp inbox filtering)
            is_order_rel = extracted.get("is_order_related", True)
            if (
                not pending_qs
                and (intent == "non_order_chat" or is_order_rel is False)
                and not extracted.get("items")
                and not extracted.get("edit_actions")
                and not extracted.get("is_same_as_last_time")
            ):
                risk_flags.append("non_order_filtered")
                trace_steps.append(
                    {"step": "order_only_filter", "filtered": True, "intent": intent}
                )
                result_payload = {
                    "reply": (
                        None
                        if session_data.get("order_channel") == "whatsapp"
                        else "This message doesn't look like a store order. Send your grocery list to place an order."
                    ),
                    "filtered_non_order": True,
                    "order": None,
                    "whatsapp_confirmation": None,
                    "needs_clarification": False,
                    "quick_replies": [],
                    "risk_flags": risk_flags,
                }

            # 1. Out-of-scope / complaints
            elif intent in ("complaint", "question"):
                risk_flags.append("out_of_scope_routed")
                summary = extracted.get("complaint_or_question_summary") or transcript
                approval = self.repo.create_owner_approval(
                    OwnerApprovalCreate(
                        store_id=target_store_id,
                        order_id=session_data.get("active_order_id"),
                        customer_id=customer["customer_id"],
                        reason=f"Customer {intent}: \"{summary}\"",
                        risk_type="customer_complaint" if intent == "complaint" else "out_of_scope",
                        requested_amount=0,
                        metadata={"transcript": transcript, "phone": customer["phone"]},
                    )
                )
                trace_steps.append(
                    {"step": "out_of_scope_router", "approval_id": approval["approval_id"]}
                )
                result_payload = {
                    "reply": (
                        "I have logged your message and escalated it directly to the store owner "
                        f"so they can assist you personally (Ticket {approval['approval_id']})."
                    ),
                    "order": None,
                    "whatsapp_confirmation": None,
                    "needs_clarification": False,
                    "owner_approval": approval,
                    "quick_replies": [],
                    "risk_flags": risk_flags,
                }

            # 2. Answering an active single question
            elif pending_qs and intent != "edit_order" and not append_to_pending_draft:
                result_payload = self._handle_pending_question_reply(
                    raw_text=text or transcript,
                    extracted=extracted,
                    session_data=session_data,
                    customer=customer,
                    is_new_customer=is_new_customer,
                    products=products,
                    trace_steps=trace_steps,
                )
                risk_flags = result_payload.get("risk_flags", [])

            # 3. Post-confirmation order edit
            elif intent == "edit_order":
                result_payload = self._handle_post_confirmation_edit(
                    customer=customer,
                    extracted=extracted,
                    products=products,
                    session_data=session_data,
                    trace_steps=trace_steps,
                )
                risk_flags = result_payload.get("risk_flags", [])

            # 4. Greeting without items
            elif intent == "greeting" and not extracted.get("items") and not extracted.get("is_same_as_last_time"):
                result_payload = {
                    "reply": (
                        f"Assalam-o-Alaikum {customer['name']}! Send your grocery list by text, "
                        "voice note, or handwritten photo."
                    ),
                    "order": None,
                    "whatsapp_confirmation": None,
                    "needs_clarification": False,
                    "quick_replies": [],
                    "risk_flags": [],
                }

            # 5. New order flow
            else:
                # 5a. Whole-order "same as last time" / "the usual"
                if extracted.get("is_same_as_last_time") and not extracted.get("items"):
                    if not order_history:
                        result_payload = {
                            "reply": "I couldn't find a previous order in your history yet. Please list the items you want!",
                            "order": None,
                            "whatsapp_confirmation": None,
                            "needs_clarification": True,
                            "quick_replies": [],
                            "risk_flags": [],
                        }
                    else:
                        last_order = order_history[0]
                        last_items = last_order.get("items", [])
                        summary_parts = [
                            f"{_format_qty(i['quantity'])} {i['unit']} {i['name']}"
                            for i in last_items
                        ]
                        session_data["draft_items"] = []
                        session_data["pending_questions"] = [
                            {
                                "type": "same_as_last_time",
                                "last_items": last_items,
                                "question": f"Last time you ordered: {', '.join(summary_parts)}. Same order?",
                                "quick_replies": ["Yes, same order", "No, let me change"],
                            }
                        ]
                        result_payload = self._ask_next_question(session_data, [])
                else:
                    # 5b. Process extracted items deterministically
                    draft_items: list[dict[str, Any]] = (
                        list(session_data.get("draft_items", []))
                        if append_to_pending_draft
                        else []
                    )
                    new_questions: list[dict[str, Any]] = (
                        list(pending_qs) if append_to_pending_draft else []
                    )
                    resolved_notes: list[str] = []
                    matching_trace: list[dict[str, Any]] = []
                    pricing_trace: list[dict[str, Any]] = []

                    # Duplicate check (within 120 seconds)
                    recent_logs = self.repo.list_processing_logs(
                        customer_id=customer["customer_id"], limit=20
                    )
                    signature = compute_order_signature(
                        customer["phone"], transcript, extracted.get("items", [])
                    )
                    dup_log = is_duplicate_within_window(recent_logs, signature, window_seconds=120)
                    extracted["order_signature"] = signature
                    if dup_log:
                        risk_flags.append("duplicate_order")
                        new_questions.append(
                            {
                                "type": "duplicate_confirmation",
                                "question": (
                                    "Duplicate alert: An identical order was received from your number "
                                    "within the last 2 minutes. Should I still place this as a new order?"
                                ),
                                "quick_replies": ["Yes, place second order", "No, cancel duplicate"],
                            }
                        )

                    for raw_item in extracted.get("items", []):
                        item_name = raw_item.get("item") or ""
                        brand = raw_item.get("brand")
                        is_usual = bool(raw_item.get("is_usual_reference"))

                        # Resolve "wohi doodh jo pichli baar liya tha" from history
                        matched_prod = None
                        match_reason = None
                        if is_usual:
                            usual = _find_usual_item_from_history(item_name, products, order_history)
                            if usual:
                                matched_prod, usual_qty = usual
                                if not raw_item.get("quantity"):
                                    raw_item["quantity"] = usual_qty
                                match_reason = "resolved_from_last_order"

                        if not matched_prod:
                            match_res = match_product_candidates(
                                query_item=item_name,
                                brand=brand,
                                products=products,
                                customer=customer,
                                order_history=order_history,
                                learned_corrections=learned_corrections,
                            )
                            match_reason = match_res["match_reason"]
                            if match_res["status"] == "not_found":
                                risk_flags.append("unknown_item")
                                new_questions.append(
                                    {
                                        "type": "unknown_item",
                                        "raw_item": raw_item,
                                        "question": (
                                            f"I couldn't find '{item_name}' in our catalog. "
                                            "Could you clarify the exact product name?"
                                        ),
                                        "quick_replies": [],
                                    }
                                )
                                continue
                            if match_res["status"] == "ambiguous":
                                cands = match_res["candidates"]
                                opts = " or ".join(
                                    f"{c['name']} (Rs {_format_qty(c['price'])}/{c['unit']})"
                                    for c in cands[:3]
                                )
                                norm_tmp = normalize_local_quantity_and_unit(
                                    raw_item.get("quantity"),
                                    raw_item.get("quantity_text"),
                                    raw_item.get("unit"),
                                )
                                new_questions.append(
                                    {
                                        "type": "ambiguous_item",
                                        "quantity": norm_tmp["quantity"],
                                        "candidates": [
                                            {"sku": c["sku"], "name": c["name"], "brand": c.get("brand", "")}
                                            for c in cands[:3]
                                        ],
                                        "question": f"For '{item_name}', which option would you like: {opts}?",
                                        "quick_replies": [c["name"] for c in cands[:3]],
                                    }
                                )
                                continue
                            matched_prod = match_res["product"]

                        # Normalize local units deterministically against catalog unit
                        norm = normalize_local_quantity_and_unit(
                            raw_qty=raw_item.get("quantity"),
                            raw_qty_text=raw_item.get("quantity_text"),
                            raw_unit=raw_item.get("unit"),
                            catalog_unit=matched_prod["unit"],
                        )
                        if norm["unit_conflict"]:
                            risk_flags.append("unit_conflict")
                            new_questions.append(
                                {
                                    "type": "unit_conflict",
                                    "sku": matched_prod["sku"],
                                    "raw_quantity": raw_item.get("quantity") or 1,
                                    "question": (
                                        f"{matched_prod['name']} is sold by the {matched_prod['unit']} "
                                        f"(Rs {_format_qty(matched_prod['price'])}/{matched_prod['unit']}). "
                                        f"Did you mean {_format_qty(raw_item.get('quantity') or 1)} {matched_prod['unit']} "
                                        f"or {_format_qty(raw_item.get('quantity') or 1)} pieces?"
                                    ),
                                    "quick_replies": [
                                        f"{_format_qty(raw_item.get('quantity') or 1)} {matched_prod['unit']}",
                                        f"{_format_qty(raw_item.get('quantity') or 1)} pieces",
                                    ],
                                }
                            )
                            continue

                        qty = norm["quantity"]
                        # Quantity sanity check (e.g. 500 kg sugar for household)
                        sanity = check_quantity_sanity(customer["customer_type"], matched_prod, qty)
                        if sanity:
                            risk_flags.append("quantity_sanity")
                            new_questions.append(
                                {
                                    "type": "quantity_sanity",
                                    "sku": matched_prod["sku"],
                                    "suggested_quantity": sanity["suggested_quantity"],
                                    "question": sanity["question"],
                                    "quick_replies": [
                                        f"Yes, {_format_qty(sanity['suggested_quantity'])} {matched_prod['unit']}",
                                        f"Keep {_format_qty(qty)} {matched_prod['unit']}",
                                    ],
                                }
                            )
                            continue

                        # Live stock check + substitute offer
                        avail_stock = float(matched_prod.get("stock_quantity", 0))
                        if avail_stock < qty:
                            sub = find_substitute_with_diff(matched_prod, qty, products)
                            if sub:
                                risk_flags.append("out_of_stock_substitute")
                                usual_note = " (your usual from last time)" if is_usual else ""
                                new_questions.append(
                                    {
                                        "type": "substitute_offer",
                                        "original_sku": matched_prod["sku"],
                                        "substitute_sku": sub["substitute"]["sku"],
                                        "substitute_name": sub["substitute"]["name"],
                                        "quantity": qty,
                                        "question": (
                                            f"{matched_prod['name']}{usual_note} is out of stock. "
                                            f"{sub['substitute']['name']} is available and is {sub['diff_label']} "
                                            f"(Rs {_format_qty(sub['substitute_price'])} vs Rs {_format_qty(sub['original_price'])}). OK?"
                                        ),
                                        "quick_replies": [
                                            f"Yes, use {sub['substitute']['name']} ({sub['diff_label']})",
                                            "Skip this item",
                                        ],
                                    }
                                )
                            else:
                                risk_flags.append("out_of_stock")
                                new_questions.append(
                                    {
                                        "type": "out_of_stock_no_sub",
                                        "question": f"{matched_prod['name']} is currently out of stock (available: {_format_qty(avail_stock)}). Should I proceed without it?",
                                        "quick_replies": ["Yes, proceed without it"],
                                    }
                                )
                            continue

                        # Confirm last-time usual item if in stock and explicitly referenced via "wohi ..."
                        if is_usual:
                            new_questions.append(
                                {
                                    "type": "confirm_usual",
                                    "sku": matched_prod["sku"],
                                    "quantity": qty,
                                    "question": (
                                        f"Confirming your usual from last order: {_format_qty(qty)} {matched_prod['unit']} "
                                        f"{matched_prod['name']} (Rs {_format_qty(matched_prod['price'])}). Include this?"
                                    ),
                                    "quick_replies": ["Yes, include it", "No, skip it"],
                                }
                            )
                            continue

                        pricing = compute_line_price(matched_prod, qty)
                        matching_trace.append(
                            {
                                "raw_item": item_name,
                                "matched_sku": matched_prod["sku"],
                                "match_reason": match_reason,
                                "normalized_qty": qty,
                                "normalized_unit": norm["unit"],
                                "unit_notes": norm.get("notes", []),
                                "confidence": raw_item.get("confidence", 0.9),
                            }
                        )
                        pricing_trace.append(
                            {
                                "sku": matched_prod["sku"],
                                "stock_available": avail_stock,
                                "qty_requested": qty,
                                "unit_price": pricing["unit_price"],
                                "bulk_applied": pricing["bulk_applied"],
                                "discount": pricing["discount"],
                                "line_total": pricing["line_total"],
                            }
                        )
                        draft_items.append(
                            {
                                "sku": matched_prod["sku"],
                                "name": matched_prod["name"],
                                "quantity": qty,
                                "unit": matched_prod["unit"],
                                "unit_price": pricing["unit_price"],
                                "base_subtotal": pricing["base_subtotal"],
                                "item_discount": pricing["discount"],
                                "bulk_applied": pricing["bulk_applied"],
                                "line_total": pricing["line_total"],
                            }
                        )
                        history_tag = " (matched from history)" if match_reason == "customer_history_ranked" else ""
                        resolved_notes.append(
                            f"• {_format_qty(qty)} {matched_prod['unit']} {matched_prod['name']}{history_tag} = Rs {_format_qty(pricing['line_total'])}"
                        )

                    trace_steps.append(
                        {
                            "step": "unit_normalization_and_matching",
                            "items": matching_trace,
                        }
                    )
                    trace_steps.append(
                        {
                            "step": "stock_and_pricing_engine",
                            "lines": pricing_trace,
                        }
                    )
                    trace_steps.append(
                        {
                            "step": "risk_guardrails",
                            "checks_run": [
                                "quantity_sanity",
                                "unit_conflict",
                                "duplicate_2min_window",
                                "live_stock_check",
                                "credit_fraud_gate",
                            ],
                            "order_signature": signature,
                            "triggered_flags": list(dict.fromkeys(risk_flags)),
                        }
                    )

                    session_data["draft_items"] = draft_items
                    session_data["pending_questions"] = new_questions
                    session_data["draft_risk_flags"] = list(dict.fromkeys(risk_flags))

                    if new_questions:
                        if append_to_pending_draft:
                            ready_lines = [
                                f"• {_format_qty(item['quantity'])} {item['unit']} {item['name']} "
                                f"= Rs {_format_qty(item['line_total'])}"
                                for item in draft_items
                            ]
                        else:
                            ready_lines = resolved_notes
                        note_header = (
                            ["Items ready so far:\n" + "\n".join(ready_lines)]
                            if ready_lines
                            else []
                        )
                        result_payload = self._ask_next_question(session_data, note_header)
                    else:
                        result_payload = self._finalize_or_gate_order(
                            customer=customer,
                            is_new_customer=is_new_customer,
                            draft_items=draft_items,
                            payment_method=effective_payment,
                            source=input_type,
                            risk_flags=session_data["draft_risk_flags"],
                            session_data=session_data,
                            trace_steps=trace_steps,
                        )

            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            items_extracted = extracted.get("items") or []
            avg_conf = (
                sum(float(i.get("confidence", 0.9)) for i in items_extracted) / len(items_extracted)
                if items_extracted
                else 0.95
            )
            order_ref = (result_payload.get("order") or {}).get("order_id")
            log_record = self.repo.create_processing_log(
                ProcessingLogCreate(
                    store_id=target_store_id,
                    order_id=order_ref,
                    customer_id=customer["customer_id"],
                    input_type=input_type if input_type in ("text", "voice", "image") else "text",
                    processing_stage="agent_pipeline",
                    extracted_data={
                        "transcript": transcript,
                        "detected_language": extracted.get("detected_language"),
                        "intent": intent,
                        "items": items_extracted,
                        "edit_actions": extracted.get("edit_actions", []),
                        "order_signature": extracted.get("order_signature"),
                        "pipeline_steps": trace_steps,
                    },
                    confidence=round(min(max(avg_conf, 0.0), 1.0), 3),
                    risk_flags=list(dict.fromkeys(risk_flags)),
                    token_usage=token_usage,
                    processing_time=elapsed_ms,
                    status="warning" if risk_flags else "success",
                )
            )

            return {
                "status": "success",
                "session_id": sid,
                "customer": customer,
                "transcript": transcript,
                "detected_language": extracted.get("detected_language"),
                "intent": intent,
                "extracted": extracted,
                "token_usage": token_usage,
                "processing_time_ms": elapsed_ms,
                "trace_log": log_record,
                **result_payload,
            }

        except Exception as exc:
            elapsed_ms = round((time.perf_counter() - started) * 1000, 2)
            self.repo.create_processing_log(
                ProcessingLogCreate(
                    store_id=target_store_id,
                    customer_id=customer["customer_id"],
                    input_type=input_type if input_type in ("text", "voice", "image") else "text",
                    processing_stage="agent_pipeline_error",
                    extracted_data={"transcript": transcript, "pipeline_steps": trace_steps},
                    confidence=0.0,
                    risk_flags=risk_flags + ["pipeline_error"],
                    token_usage=token_usage,
                    processing_time=elapsed_ms,
                    status="error",
                    error_message=str(exc),
                )
            )
            raise
